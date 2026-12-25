import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot


SOL = 1_000_000_000
CYCLE_SLOTS = 54_000
MAX_STATS = 700
_S = {
    "stats": {},
    "ever_bought": set(),
    "cycle_buys": {},
    "held_meta": {},
    "first_slot": None,
    "dirty": {},
}


def as_int(value, default=0):
    try:
        if isinstance(value, bool):
            return int(value)
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def as_float(value, default=0.0):
    try:
        result = float(value)
        if result != result or result == float("inf") or result == -float("inf"):
            return default
        return result
    except (TypeError, ValueError, OverflowError):
        return default


def attr(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def mapping(value):
    return value if isinstance(value, dict) else {}


def curve_price(curve):
    quote = as_float(attr(curve, "virtual_quote_reserves", 0))
    token = as_float(attr(curve, "virtual_token_reserves", 0))
    return quote / token if quote > 0 and token > 0 else 0.0


def ensure_stats(mint, curve=None):
    stats = _S["stats"]
    item = stats.get(mint)
    if not isinstance(item, dict):
        item = {
            "created": as_int(attr(curve, "created_slot", 0)),
            "creation_price": 0.0,
            "last_price": 0.0,
            "peak_price": 0.0,
            "real_quote": 0,
            "trades": [],
            "complete": False,
        }
        stats[mint] = item
    if curve is not None:
        price = curve_price(curve)
        if price > 0:
            if item.get("creation_price", 0.0) <= 0:
                item["creation_price"] = price
            item["last_price"] = price
            item["peak_price"] = max(as_float(item.get("peak_price")), price)
        item["real_quote"] = as_int(
            attr(curve, "real_quote_reserves", item.get("real_quote", 0))
        )
        item["complete"] = bool(attr(curve, "complete", item.get("complete", False)))
        created = as_int(attr(curve, "created_slot", 0))
        if created > 0:
            item["created"] = created
    return item


def pending_sides(pending):
    result = {}
    for client_id in sorted(pending):
        entry = pending[client_id]
        order = mapping(attr(entry, "order", {}))
        mint = order.get("mint")
        side = order.get("side")
        if isinstance(mint, str) and side in ("buy", "sell"):
            result[mint] = side
    return result


def recent_flow(item, now):
    trades = item.get("trades")
    if not isinstance(trades, list):
        trades = []
        item["trades"] = trades
    cutoff = now - 300
    drop = 0
    while drop < len(trades):
        trade = trades[drop]
        if not isinstance(trade, (tuple, list)) or len(trade) < 4:
            drop += 1
            continue
        if as_int(trade[0], -1) < cutoff:
            drop += 1
            continue
        break
    if drop:
        del trades[:drop]

    buys = 0
    sells = 0
    buyers = set()
    buyer_totals = {}
    for trade in trades:
        if not isinstance(trade, (tuple, list)) or len(trade) < 4:
            continue
        slot = as_int(trade[0], -1)
        if slot > now:
            continue
        is_buy = bool(trade[1])
        amount = max(0, as_int(trade[2]))
        user = trade[3]
        if is_buy:
            buys += amount
            if isinstance(user, str) and user:
                buyers.add(user)
                buyer_totals[user] = buyer_totals.get(user, 0) + amount
        else:
            sells += amount
    largest = max(buyer_totals.values()) if buyer_totals else 0
    return buys, sells, len(buyers), largest


def on_batch(state, batch):
    if not isinstance(batch, dict):
        return []

    hello = mapping(getattr(state, "hello", {}))
    caps = mapping(hello.get("caps"))
    curves = mapping(getattr(state, "curves", {}))
    positions = mapping(getattr(state, "positions", {}))
    pending = pending_sides(mapping(getattr(state, "pending", {})))
    events = batch.get("events", [])
    if not isinstance(events, list):
        events = []

    now = as_int(batch.get("slot"), as_int(getattr(state, "slot", 0)))
    if _S["first_slot"] is None:
        _S["first_slot"] = now
    elapsed = max(0, now - as_int(_S["first_slot"]))
    if not events and not getattr(state, "positions", {}) and not getattr(state, "pending", {}):
        return []
    cycle = elapsed // CYCLE_SLOTS
    cycle_buys = _S["cycle_buys"].setdefault(cycle, set())
    ever = _S["ever_bought"]
    stats = _S["stats"]
    dirty = _S["dirty"]
    event_mints = set()

    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        mint = event.get("mint")
        if not isinstance(mint, str) or not mint:
            continue
        event_mints.add(mint)
        item = ensure_stats(mint, curves.get(mint))
        slot = as_int(event.get("slot"), now)
        if kind == "CreateEvent":
            item["created"] = slot
            price = curve_price(event)
            if price > 0:
                item["creation_price"] = price
                item["last_price"] = price
                item["peak_price"] = price
            item["real_quote"] = as_int(
                event.get("real_quote_reserves"), item.get("real_quote", 0)
            )
        elif kind == "TradeEvent":
            price = curve_price(event)
            if price > 0:
                if item.get("creation_price", 0.0) <= 0:
                    item["creation_price"] = price
                item["last_price"] = price
                item["peak_price"] = max(as_float(item.get("peak_price")), price)
            item["real_quote"] = as_int(
                event.get("real_quote_reserves"), item.get("real_quote", 0)
            )
            item.setdefault("trades", []).append(
                (
                    slot,
                    bool(event.get("is_buy")),
                    max(0, as_int(event.get("quote_amount"))),
                    event.get("user"),
                )
            )
            dirty[mint] = now
        elif kind == "CompleteEvent":
            item["complete"] = True

    for mint in list(dirty):
        if now - as_int(dirty[mint], now) > 3:
            del dirty[mint]

    cycle_end = elapsed % CYCLE_SLOTS >= CYCLE_SLOTS - 2500
    force_cycle_exit = cycle_end and len(ever) >= 20
    orders = []
    held_meta = _S["held_meta"]

    tx_fee_method = getattr(state, "tx_fee_lamports", None)
    try:
        tx_fee = max(0, as_int(tx_fee_method())) if callable(tx_fee_method) else 0
    except Exception:
        tx_fee = 0
    max_orders = max(0, as_int(caps.get("max_orders_per_batch"), 16))

    for mint in sorted(positions):
        if len(orders) >= max_orders:
            break
        holding = positions[mint]
        token_amount = max(0, as_int(attr(holding, "token_amount", 0)))
        cost = max(0, as_int(attr(holding, "cost_lamports", 0)))
        if token_amount <= 0 or pending.get(mint) == "sell":
            continue

        meta = held_meta.get(mint)
        if not isinstance(meta, dict):
            price = curve_price(curves.get(mint))
            item = stats.get(mint)
            if price <= 0 and isinstance(item, dict):
                price = as_float(item.get("last_price"))
            if price <= 0:
                continue
            meta = {
                "entry_slot": now,
                "entry_price": cost / token_amount if token_amount else price,
                "peak_price": price,
            }
            held_meta[mint] = meta

        if (
            mint not in event_mints
            and not force_cycle_exit
            and now - as_int(meta.get("entry_slot"), now) < 1200
        ):
            continue

        item = ensure_stats(mint, curves.get(mint))
        price = as_float(item.get("last_price"))
        if price <= 0:
            continue
        entry = as_float(meta.get("entry_price"), price)
        if entry <= 0:
            entry = price
            meta["entry_price"] = entry
        peak = max(price, as_float(meta.get("peak_price"), price))
        meta["peak_price"] = peak
        gain = price / entry - 1.0
        draw_from_peak = price / peak - 1.0 if peak > 0 else 0.0
        buys, sells, _, _ = recent_flow(item, now)
        exit_now = (
            gain >= 0.32
            or gain <= -0.20
            or (peak / entry >= 1.14 and draw_from_peak <= -0.12)
            or now - as_int(meta.get("entry_slot"), now) >= 1200
            or (sells > 1.25 * buys and buys >= int(0.04 * SOL))
            or bool(item.get("complete"))
            or as_int(item.get("real_quote")) < int(0.1 * SOL)
        )
        if exit_now:
            slippage = (
                1600 if gain <= -0.20 or draw_from_peak <= -0.12 else 900
            )
            orders.append(
                {
                    "side": "sell",
                    "mint": mint,
                    "token_amount": token_amount,
                    "max_slippage_bps": slippage,
                }
            )

    if force_cycle_exit:
        for mint in sorted(positions):
            if len(orders) >= max_orders:
                break
            if mint in pending or any(order.get("mint") == mint for order in orders):
                continue
            holding = positions.get(mint)
            amount = max(0, as_int(attr(holding, "token_amount", 0)))
            if amount > 0:
                orders.append(
                    {
                        "side": "sell",
                        "mint": mint,
                        "token_amount": amount,
                        "max_slippage_bps": 1600,
                    }
                )
        return orders

    if not events and now % 25 != 0:
        return orders

    pace = len(cycle_buys) - 32.0 * ((elapsed % CYCLE_SLOTS) / CYCLE_SLOTS)
    multiplier = (
        0.72 if pace < -5 else
        0.86 if pace < -2 else
        1.28 if pace > 5 else
        1.12 if pace > 2 else
        1.0
    )
    rise_floor = 0.08 * multiplier
    score_floor = 0.42 * multiplier
    sell_cap = min(0.75, 0.42 / multiplier)
    dominance_cap = min(0.90, 0.68 / multiplier)

    max_positions = max(0, as_int(caps.get("max_open_positions"), 5))
    committed_method = getattr(state, "committed_position_count", None)
    try:
        committed = (
            as_int(committed_method())
            if callable(committed_method)
            else len(positions)
        )
    except Exception:
        committed = len(positions)
    slots_left = max(0, max_positions - committed)
    if slots_left <= 0:
        return orders

    free_cash_method = getattr(state, "free_cash_lamports", None)
    try:
        free_cash = (
            as_int(free_cash_method())
            if callable(free_cash_method)
            else as_int(getattr(state, "cash", 0))
        )
    except Exception:
        free_cash = 0
    reserve = int(0.75 * SOL)
    buy_budget = max(0, free_cash - reserve - tx_fee)
    max_bps = max(0, as_int(caps.get("max_order_bps_of_real_reserve"), 100))
    candidates = []

    for mint in sorted(dirty):
        if mint in ever or mint in positions or pending.get(mint) == "buy":
            continue
        item = stats.get(mint)
        if not isinstance(item, dict):
            continue
        curve = curves.get(mint)
        if curve is not None:
            item = ensure_stats(mint, curve)
        created = as_int(item.get("created"), now)
        age = now - created
        price = as_float(item.get("last_price"))
        creation_price = as_float(item.get("creation_price"))
        real_quote = as_int(item.get("real_quote"))
        if age < 0 or age >= 2500 or price <= 0 or creation_price <= 0:
            continue
        if real_quote < 2 * SOL or real_quote > 60 * SOL:
            continue
        rise = price / creation_price - 1.0
        rise_cap = min(0.85, 0.65 * max(1.0, multiplier))
        buys, sells, buyers, largest = recent_flow(item, now)
        if rise < rise_floor or rise > rise_cap:
            continue
        if buys < int(0.08 * SOL) or buyers < 3:
            continue
        sell_ratio = sells / buys if buys else 999.0
        dominance = largest / buys if buys else 1.0
        if sell_ratio > sell_cap or dominance > dominance_cap:
            continue
        net_ratio = max(0.0, (buys - sells) / max(1, buys))
        buyer_score = min(1.0, buyers / 8.0)
        rise_score = max(0.0, 1.0 - abs(rise - 0.30) / 0.50)
        concentration_score = max(0.0, 1.0 - dominance)
        score = (
            0.38 * net_ratio
            + 0.24 * buyer_score
            + 0.24 * rise_score
            + 0.14 * concentration_score
        )
        if score >= score_floor:
            candidates.append((score, mint, price, real_quote))

    candidates.sort(key=lambda row: (-row[0], row[1]))
    for score, mint, price, real_quote in candidates:
        if len(orders) >= max_orders or slots_left <= 0:
            break
        if buy_budget < int(0.02 * SOL):
            break
        per_order_cap = real_quote * max_bps // 10_000
        curve_cap = max(0, per_order_cap)
        max_buy_method = getattr(state, "max_buy_lamports", None)
        if callable(max_buy_method):
            try:
                curve_cap = min(
                    curve_cap, max(0, as_int(max_buy_method(mint)))
                )
            except Exception:
                pass
        if curve_cap <= 0:
            curve_cap = per_order_cap
        desired = int(
            (
                0.05
                + max(0.0, min(1.0, (score - 0.42) / 0.30)) * 0.07
            )
            * SOL
        )
        amount = min(desired, curve_cap, buy_budget)
        if amount < int(0.02 * SOL):
            continue
        orders.append(
            {
                "side": "buy",
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": 650,
            }
        )
        buy_budget -= amount + tx_fee
        slots_left -= 1
        ever.add(mint)
        cycle_buys.add(mint)
        held_meta[mint] = {
            "entry_slot": now,
            "entry_price": price,
            "peak_price": price,
        }

    if len(stats) > MAX_STATS:
        held = set(positions)
        protected = held | set(pending)
        evictable = sorted(
            (as_int(item.get("created"), 0), mint)
            for mint, item in stats.items()
            if mint not in protected and isinstance(item, dict)
        )
        target = 600
        for _, mint in evictable:
            if len(stats) <= target:
                break
            stats.pop(mint, None)
            dirty.pop(mint, None)

    return orders


makefun_bot.run(on_batch)
