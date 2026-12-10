[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/872647869/btc-ledger-bot/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/872647869/btc-ledger-bot/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

# BTC Ledger bot

A trend-following bot with drawdown control for the make.fun bounty
**BTC Ledger: Trade 3 Assets, Keep the Most BTC** — see the
[bounty page](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
(harness `btc-ledger/v1`).

- `main.py` — the bot. Standard library only, integer math only, fully
  deterministic. Run: `python3 -P -s main.py` (one JSON candle per line in,
  one JSON decision per line out).
- `STRATEGY.md` — the full strategy, the simulated-judge results, and what
  was deliberately not done (no fitted schedule, no overfitting).

## Quick test

The kit's practice window is replayed locally with a faithful port of the
grader. On the practice window the bot scores **1.0342** (final 1.0530 BTC,
drawdown 1.78%, 7 trades) versus 0.6209 for the kit's momentum baseline and
1.0000 for holding (0 trades — ineligible). Across synthetic up/down/flat/
crash regimes (20 seeds each) its mean regime-median score is **1.0296**,
worst regime median 0.9718.

## License

MIT — see `LICENSE`.
