# Solana 1H Capitulation Dip Bot

Deterministic paper-trading bot for make.fun solana-bars-1h (bars-forward-72h, net_pnl).

![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/Alim-14-code/u-bryanphan-solana-1h-bar-paper-4f6b32c7-r1/rank.svg)
![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/Alim-14-code/u-bryanphan-solana-1h-bar-paper-4f6b32c7-r1/reward.svg)

Strategy: capitulation-dip entries (oversold RSI + sharp 6h drop, weakest first, max 25% per symbol, up to 4 positions), quick-clock exits (take-profit / stop / RSI recovery / time stop), cash-first otherwise, with a strong-trend momentum fallback only after long idle periods so an uptrend final is not sat out. Pure Python stdlib, deterministic, no network, no clock, no randomness.
