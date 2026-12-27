[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/Alim-14-code/u-bryanphan-solana-1h-bar-paper-4f6b32c7-r1/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7/leaderboard)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/Alim-14-code/u-bryanphan-solana-1h-bar-paper-4f6b32c7-r1/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7)

# Solana 1H Capitulation Dip Bot

A deterministic paper-trading bot that buys oversold capitulation dips: it waits for a symbol's RSI to fall to 35 or below while the 6-hour return is -1% or worse, scores the weakest candidates first (RSI + 6h-return × 200), and fills up to four positions at a 25% per-symbol weight cap. Quick clock-based exits (7 bars dip / 13 bars momentum) plus profit and stop targets keep the book turning over and the drawdown in check. It keeps cash unless the setup is unmistakable, and after a long idle spell falls back to a strong-trend momentum entry (RSI 50–72 above EMA12 with a +2% 12-bar drift) so the capital isn't parked forever. Written in pure Python stdlib — no randomness, no clock, no environment reads — so every run is byte-for-byte reproducible.

## Run

```bash
python3 main.py
```

The bot speaks the `agent-fun/bars-replay/v1` protocol on stdin/stdout.
