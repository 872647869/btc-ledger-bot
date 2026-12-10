#!/usr/bin/env python3
"""BTC Ledger bot (make.fun, harness btc-ledger/v1): principled trend following
with drawdown control. Standard library only, integer math only, fully
deterministic (no randomness, no clock, no floats): two runs give the same
decision on every line.

Idea (see STRATEGY.md for the full reasoning and the judge's numbers):
  * Trade the trend, not the noise. A 15-minute candle moves ~0.3-0.5% while a
    trade costs 0.3%, so single-candle signals are worthless. An asset is
    bought only when three things agree: its 3h average sits above its 12h
    average, its 3h return exceeds +1%, and its 12h return exceeds +1%.
    That keeps the trade count low (~10 in a 3-day window) and the fee drag
    small.
  * One position per asset, 30% of total holdings each (at most 90% invested).
  * Exits are the trend breaking: the 3h average crossing below the 12h one,
    or a 4% stop-loss off the 12h high. A portfolio equity guard sells
    everything if tracked equity falls 4% below its peak.
  * No new position in the last 6h (it cannot pay for its fee before the
    closing sale), and no re-entry on an asset for 3h after an exit fills.
  * The bot mirrors the grader's ledger exactly (fills at the next candle's
    open, exact integer arithmetic), so its view of balances, positions and
    equity is the grader's view. No decision is ever made on a stale or
    guessed balance.

Protocol (agent-fun/btc-ledger/v1): read one JSON candle per line from stdin,
answer exactly one JSON decision per line on stdout, flushed, until stdin
closes, then exit. The grader runs `python3 -P -s main.py`.
"""
import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
BPS = 10_000
FEE_BPS = 30

# --- strategy parameters: round numbers, chosen for robustness across
# regimes (dev window + synthetic up/down/flat/crash, 20 seeds each), not
# for the best score on any one window. See STRATEGY.md. ---
FAST_N = 12          # fast SMA length, candles (3h)
SLOW_N = 48          # slow SMA length, candles (12h)
CONFIRM_N = 12       # confirmation-return window, candles
ENTER_RET_BPS = 100  # enter only if CONFIRM_N-candle return > +1.00%
EXIT_RET_BPS = None  # no return-based exit: exits are SMA cross-down and
# stop-loss only (a return exit fired on noise and cost more than it saved)
STOP_BPS = 400       # stop-loss: close < (1 - 4%) * max close of last SLOW_N
BUY_PCT = 30         # buy this % of total holdings on entry
EQUITY_GUARD_BPS = 400  # exit all if equity < (1 - 4%) * peak equity
ENTRY_MODE = "level"  # enter whenever fast SMA sits above slow SMA by a
# margin and momentum confirms (catches trends already running at window
# start; waiting for a fresh cross missed them)
LEVEL_MARGIN_BPS = 20  # fast must exceed slow by this margin to enter
SLOW_RET_BPS = 100   # enter only if the SLOW_N-candle return > +1.00%:
# the 12h trend must be up, not just the 3h average above the 12h one.
# This is the main defence against buying a falling market.
EXIT_BELOW_SLOW = False  # no exit on price < slow SMA (too twitchy)
LAST_ENTRY_STEP = 264  # no new buys at step >= this (288-step window: the
# last 6h cannot pay for a new position's fee before the closing sale)
COOLDOWN_MS = 12 * 15 * 60_000  # after an exit fills, no re-entry on that
# asset for 12 steps (3h): the trend just broke; re-entering at once chases
# the same bounce that just lost money.

HOLD = {"action": "hold"}
UNIVERSE = ("ETH", "SOL", "RAY")


def after_fee(x):
    return (x * (BPS - FEE_BPS)) // BPS


def value(qty, price):
    return (qty * price) // PBTC


class Bot:
    def __init__(self, fast_n=FAST_N, slow_n=SLOW_N, confirm_n=CONFIRM_N,
                 enter_ret_bps=ENTER_RET_BPS, exit_ret_bps=EXIT_RET_BPS,
                 stop_bps=STOP_BPS, buy_pct=BUY_PCT,
                 guard_bps=EQUITY_GUARD_BPS, entry_mode=ENTRY_MODE,
                 level_margin_bps=LEVEL_MARGIN_BPS, slow_ret_bps=SLOW_RET_BPS,
                 exit_below_slow=EXIT_BELOW_SLOW,
                 last_entry_step=LAST_ENTRY_STEP,
                 cooldown_ms=COOLDOWN_MS):
        self.fast_n, self.slow_n = fast_n, slow_n
        self.confirm_n = confirm_n
        self.enter_ret_bps = enter_ret_bps
        self.exit_ret_bps = exit_ret_bps
        self.stop_bps = stop_bps
        self.buy_pct = buy_pct
        self.guard_bps = guard_bps
        self.entry_mode = entry_mode
        self.level_margin_bps = level_margin_bps
        self.slow_ret_bps = slow_ret_bps
        self.exit_below_slow = exit_below_slow
        self.last_entry_step = last_entry_step
        self.cooldown_ms = cooldown_ms
        self.t0 = None           # t of the first line: anchors step numbers
        self.cool_until = {}     # asset -> t before which no re-entry
        self.btc = PBTC
        self.qty = {a: 0 for a in UNIVERSE}
        self.latest = {}
        # asset -> pending order: (side, t_decided, amount); amount is spend
        # (buy) or quantity (sell).
        self.pending = {}
        self.closes = {a: [] for a in UNIVERSE}
        self.prev_sign = {}      # asset -> sign of (fast SMA - slow SMA)
        self.peak_equity = PBTC

    # -- bookkeeping: mirror the grader's ledger ---------------------------
    def _settle(self, asset, t, open_):
        """A pending order decided at t0 fills at the open of the candle
        closing at t0 + 15min, i.e. on the line whose t is t0 + STEP_MS.
        A later line means the asset had no candle then: rejected."""
        p = self.pending.get(asset)
        if p is None:
            return
        side, t0, amount = p
        del self.pending[asset]
        if t != t0 + STEP_MS:
            return  # no_candle: rejected, nothing changes
        if side == "buy":
            q = (after_fee(amount) * PBTC) // open_
            if q == 0:
                return  # zero_qty: rejected, takes no BTC
            self.btc -= amount
            self.qty[asset] += q
        else:
            gross = value(amount, open_)
            self.btc += after_fee(gross)
            self.qty[asset] -= amount
            if self.cooldown_ms:
                self.cool_until[asset] = t + self.cooldown_ms

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    # -- signals ------------------------------------------------------------
    def _sma(self, closes, n):
        return sum(closes[-n:]) // n

    def _signals(self, asset):
        """(fast, slow, cross, ret_bps) or None while warming up."""
        cs = self.closes[asset]
        if len(cs) < self.slow_n:
            return None
        fast = self._sma(cs, self.fast_n)
        slow = self._sma(cs, self.slow_n)
        sign = 1 if fast > slow else (-1 if fast < slow else 0)
        prev = self.prev_sign.get(asset)
        cross = 0
        if prev is not None and sign != prev and sign != 0:
            cross = sign  # +1 cross-up, -1 cross-down
        self.prev_sign[asset] = sign
        ret_bps = (cs[-1] * BPS) // cs[-1 - self.confirm_n] - BPS
        return fast, slow, cross, ret_bps

    # -- one line -----------------------------------------------------------
    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t = c.get("asset"), c.get("t")
        open_, close = c.get("open"), c.get("close")
        if (not isinstance(asset, str) or asset not in UNIVERSE
                or type(t) is not int
                or not (isinstance(open_, str) and open_.isdigit())
                or not (isinstance(close, str) and close.isdigit())):
            return HOLD
        open_, close = int(open_), int(close)
        if open_ <= 0 or close <= 0:
            return HOLD

        if self.t0 is None:
            self.t0 = t
        self._settle(asset, t, open_)
        self.latest[asset] = close
        self.closes[asset].append(close)
        eq = self.equity()
        if eq > self.peak_equity:
            self.peak_equity = eq

        held = self.qty[asset] > 0

        # Portfolio equity guard: a drawdown of guard_bps sells everything.
        # It acts on this asset's line; the other assets' lines in the same
        # step do the same, so the whole book is out within the step.
        if (self.guard_bps is not None and held
                and eq * BPS < self.peak_equity * (BPS - self.guard_bps)):
            self.pending[asset] = ("sell", t, self.qty[asset])
            return {"action": "sell", "pct": 100}

        sig = self._signals(asset)
        if sig is None:
            return HOLD  # warming up: no history, no trade
        fast, slow, cross, ret_bps = sig

        if held:
            # Exits: trend cross-down, price under the slow average, momentum
            # reversal, stop-loss off the slow-window high.
            hi = max(self.closes[asset][-self.slow_n:])
            stop = (self.stop_bps is not None
                    and close * BPS < hi * (BPS - self.stop_bps))
            below_slow = self.exit_below_slow and close < slow
            if (cross == -1
                    or below_slow
                    or (self.exit_ret_bps is not None
                        and ret_bps < self.exit_ret_bps)
                    or stop):
                self.pending[asset] = ("sell", t, self.qty[asset])
                return {"action": "sell", "pct": 100}
            return HOLD

        # Flat: enter on a fresh cross-up confirmed by momentum, or (level
        # mode) whenever the fast average sits above the slow one by a margin
        # and momentum confirms. Level mode catches trends already running
        # when the window starts; cross mode waits for a fresh turn. An
        # optional slow-return filter blocks entries while the 12h trend is
        # down (the main defence against buying a falling market).
        enter = False
        if self.entry_mode == "cross":
            enter = cross == 1 and ret_bps > self.enter_ret_bps
        else:
            enter = (fast * BPS > slow * (BPS + self.level_margin_bps)
                     and ret_bps > self.enter_ret_bps)
        if enter and self.slow_ret_bps is not None:
            cs = self.closes[asset]
            if len(cs) <= self.slow_n:
                enter = False
            else:
                slow_ret = (cs[-1] * BPS) // cs[-1 - self.slow_n] - BPS
                enter = slow_ret > self.slow_ret_bps
        if enter and self.last_entry_step is not None:
            step = (t - self.t0) // STEP_MS
            if step >= self.last_entry_step:
                enter = False
        if enter and self.cooldown_ms:
            if t < self.cool_until.get(asset, 0):
                enter = False
        if enter:
            waiting = sum(a for (s, _, a) in self.pending.values() if s == "buy")
            spend = (eq * self.buy_pct) // 100
            if spend > self.btc - waiting:
                # Not enough free BTC for the full size: shrink if a legal
                # trade (>= 20% of holdings) still fits, else stay out.
                pct = ((self.btc - waiting) * 100) // eq
                if pct < 20:
                    return HOLD
                spend = (eq * pct) // 100
                self.pending[asset] = ("buy", t, spend)
                return {"action": "buy", "pct": pct}
            self.pending[asset] = ("buy", t, spend)
            return {"action": "buy", "pct": self.buy_pct}
        return HOLD


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
