# BTC Ledger — Strategy

A trend-following bot with drawdown control for
**BTC Ledger: Trade 3 Assets, Keep the Most BTC** (make.fun, harness
`btc-ledger/v1`). One file, standard library only, integer math only, fully
deterministic: `python3 -P -s main.py` reads one JSON candle per line from
stdin and answers exactly one JSON decision per line on stdout.

## The scoring function, and what it forces

Score = `final BTC × (1 − worst drawdown)`, computed on exact integers.
Two consequences drive the whole design:

1. **Drawdown is a multiplier, not a side constraint.** A bot that finishes
   at 1.10 BTC but draws down 15% scores 0.935 — worse than doing nothing.
   Every trade must earn its drawdown risk.
2. **A trade costs 0.3% and fills at the *next* candle's open.** A 15-minute
   candle moves ~0.3–0.5% (measured on the practice window), so a
   single-candle signal is worth less than its fee. The kit's own
   momentum baseline proves it: 440 trades, final 0.788 BTC, score **0.621**,
   drawdown 21%. Churn is the enemy; the bot must trade rarely and only on
   multi-hour evidence.

## The strategy

**Universe.** ETH, SOL, RAY against BTC (the only three assets the ledger
sends). One position per asset, at most 90% invested, the rest in BTC.

**Entry — all three must agree.** An asset is bought (30% of total
holdings) only when:

- its 3-hour average (SMA-12) sits above its 12-hour average (SMA-48) by
  at least 20 bps — the short trend is above the long trend;
- its 3-hour return exceeds +1.00% — the move is real, not a flicker;
- its 12-hour return exceeds +1.00% — the *long* trend is up, not just the
  short average above the long one. This is the main defence against buying
  a falling market: in a sustained downtrend the 12-hour return is
  negative and the bot stays out.

Entering on the *level* (fast above slow) rather than on a fresh cross
matters: a cross-only bot waits for a turn that may never come while a trend
already running at the window's start passes it by. The level entry catches
trends already in progress.

**Exit — the trend breaking.** A position is sold in full (100%) when the
3-hour average crosses below the 12-hour average, or on a 4% stop-loss off
the 12-hour high. There is deliberately **no** return-based exit: tested, it
fired on noise and cost more than it saved.

**Portfolio guard.** If tracked equity falls 4% below its peak, every held
asset is sold. It acts on each asset's line in turn, so the whole book is
out within one step. (It never fired in testing — it is a tail-event net,
not a trading signal.)

**Two anti-churn rules.**

- *No new entries in the last 6 hours* (step ≥ 264 of 288): a position
  opened that late cannot pay for its fee before the closing sale.
- *3-hour cooldown after an exit fills* on that asset: the trend just
  broke; re-entering at once chases the same bounce that just lost money.

**Exact bookkeeping.** The bot mirrors the grader's ledger precisely:
fills at the next candle's open, 0.3% fee, integer floor arithmetic,
pending-order and no-candle handling, affordability against free BTC minus
pending buys. Its view of balances, positions and equity *is* the grader's
view — no decision is ever made on a stale or guessed balance. Verified:
the local replay (a faithful port of the kit's `ledger.ts`/`engine.ts`)
reports zero rejected orders.

## How the parameters were chosen — the simulated judge

Parameters are round numbers, chosen for robustness across regimes, never
for the best score on any one window. The judge scores exactly per the
official formula on:

- the practice window (Dec 1–4, 288 steps) as a whole, in halves, and in
  rolling 96-step windows;
- **synthetic regimes**: block-bootstrapped 15-minute log returns from the
  practice window, drift imposed per regime — up +12%, down −12%, flat 0%,
  crash-then-flat — 20 seeds each. A parameter set is ranked by the *mean of
  the regime medians*, with the worst regime median and the 10th-percentile
  score across all synthetic paths as the robustness check.

What the judge killed along the way (all tested, all rejected on regime
evidence, not on the dev window alone):

| rejected idea | why it lost |
|---|---|
| candle momentum (the kit baseline) | score 0.62 on dev, 0.58–0.71 synthetic — fee churn |
| entry on fresh SMA cross only | missed trends already running; mean 1.00 vs 1.03 for level entry |
| return-based exit (−0.5% / 3h) | fired on noise; flat-regime score 0.98 → 1.00 without it |
| exit when price < slow SMA | too twitchy; cut winners |
| 40% / 35% sizing | higher mean, worse worst-case and drawdown; 30% kept |
| slow-return filter > +2% | fewer trades, lower mean; +1% is the sweet spot |
| entry confirmation +0.5% | +1.00% won on worst-case and 10th percentile |

Final parameters: SMA 12/48, entry return +1.00% (3h) and +1.00% (12h),
level margin 20 bps, buy 30%, stop-loss 4%, equity guard 4%, no late
entries (step ≥ 264), 3h post-exit cooldown.

## Results (simulated judge)

| regime | score | final BTC | drawdown | trades |
|---|---|---|---|---|
| practice window, full | **1.0342** | 1.0530 | 1.78% | 7 |
| practice, first half | 0.9816 | 0.9929 | 1.14% | 3 |
| practice, second half | 1.0392 | 1.0581 | 1.78% | 3 |
| synthetic up +12% (median, 20 seeds) | 1.1325 | — | — | 7 |
| synthetic down −12% (median) | 0.9718 | — | — | 10 |
| synthetic flat 0% (median) | 1.0128 | — | — | — |
| synthetic crash-then-flat (median) | 0.9969 | — | — | — |
| **mean of regime medians** | **1.0296** | | | |
| 10th percentile, all synthetic paths | 0.9634 | | | |

Baselines on the same regimes: hold = 1.0000 everywhere (0 trades —
ineligible for prizes); candle momentum = 0.62 on dev, 0.58–0.71 synthetic.

## What was deliberately NOT done

The practice leaderboard's top scores (~1.43) come from dynamic-programming
schedules fitted to the *known* practice window. The final window is
different data, so a schedule fitted to the practice window cannot transfer
— it is pure overfitting. This bot contains no fitted schedule, no
hard-coded steps, no practice-window-specific constants. Its edge is
structural (multi-hour trend confirmation, low churn, drawdown control),
and the judge above is the evidence it holds across regimes it was not
tuned on.

## Risks and limits

- A 3-day window is short: the 12-hour slow average needs 48 candles to
  warm up, so the first ~12 hours are spent flat. If the final window's
  whole move happens in the first 12 hours, the bot misses it.
- In a sustained downtrend the bot still loses ~3% (median synthetic down
  regime 0.97): it buys local bounces that fail. The 12-hour-return filter
  limits this but cannot remove it.
- The bot assumes the final window is 288 steps (per the published rules)
  for the late-entry cutoff; if it were shorter, the cutoff would simply
  never bind or bind late — it degrades to "no late entries", never to a
  wrong trade.
