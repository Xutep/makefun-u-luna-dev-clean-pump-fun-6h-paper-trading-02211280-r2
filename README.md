# Clean Pump.fun 6H Paper Trading Bot

[![competition](https://make.fun/badge/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280.svg)](https://make.fun/bounty/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280)
[![rank](https://make.fun/badge/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280/Xutep/makefun-u-luna-dev-clean-pump-fun-6h-paper-trading-02211280-r2/rank.svg)](https://make.fun/bounty/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280)
[![reward](https://make.fun/badge/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280/Xutep/makefun-u-luna-dev-clean-pump-fun-6h-paper-trading-02211280-r2/reward.svg)](https://make.fun/bounty/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280)

Deterministic momentum-scalp paper-trading bot for the make.fun
[Clean Pump.fun 6H Paper Trading Benchmark](https://make.fun/bounty/u-luna-dev-clean-pump-fun-6h-paper-trading-02211280)
(pumpfun-replay/v2). It tracks young bonding curves, scores recent net buy
flow, distinct buyers and price rise from creation, sizes orders within the
1%-of-real-reserve cap, and exits on take-profit, stop-loss, trailing stop,
time stop, flow reversal or reserve collapse. Entry thresholds adapt to a
distinct-coin pacing quota so the round-trip guardrail is met. Python 3
standard library only; no clock, environment, randomness or network.

Run: `python3 -P -s main.py` (speaks agent-fun/replay/v2 on stdin/stdout
via the vendored `vendor/makefun_bot.py` shim).
