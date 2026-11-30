"""cbBTC 24h race bot: slow-trend target weight with a sharp-drop trim.

What the backtests on the kit's dev window showed: 1-minute cbBTC is
mostly noise (about 7 bps of 1-minute return volatility) and a full-size
round trip costs about 26 bps, so frequent scalping and hard stops both
lose money. What pays is (a) riding the slow drift with a weight set by
a 4-hour moving average, (b) buying sharp 1-minute drops and jumps, which
tend to revert / run on for about half an hour, and (c) trimming the
position in half when the price falls fast while already below its
4-hour average -- the signature of the start of a sustained slide, not
a dip. The trim keeps half the position, so a V-shaped recovery is not
missed, and buys are paused for 30 bars afterwards.

Behaviour, per bar, in $100 slices and at most one order a bar:
  * target weight 70% of equity when the close is above its 240-bar
    simple moving average, 30% when below it;
  * +10 points on a strong 5-bar move, -10 on a weak one;
  * target 90% for 30 bars after a sharp 1-minute drop (<= -12 bps)
    or jump (>= +15 bps);
  * velocity trim: when the 5-bar move is <= -30 bps and the close is
    below the 240-bar average, sell down to 50% weight in one order
    and send no buys for 30 bars;
  * after 120 orders sent, only large gaps or fresh sharp-move signals
    trade (quiet mode); with the parameters above the budget is rarely
    reached in 1440 bars.

All arithmetic is integer (prices, basis points, micro-USDC). No clock,
no network, no randomness, no files: two runs on the same bars give the
same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- tuned parameters (see VERIFY-24H.md for the backtests) ---
TREND_BARS = 240          # moving-average window for the slow trend
WEIGHT_UP = 7000          # target weight (bps) when close is above the average
WEIGHT_DOWN = 3000        # target weight (bps) when close is below the average
WEIGHT_SPIKE = 9000       # target weight while a sharp-move timer runs
FAST_BARS = 5             # window for the fast nudge
FAST_MOVE_BPS = 10        # 5-bar move that triggers the nudge
FAST_NUDGE_BPS = 1000     # size of the nudge, in weight bps
DROP_BPS = -12            # 1-bar drop that starts the dip timer
JUMP_BPS = 15             # 1-bar jump that starts the jump timer
SPIKE_BARS = 30           # how long a sharp-move timer lasts
SLICE = 100_000_000       # $100 per trade, the minimum notional
ACT_GAP_BPS = 2000        # trade when the weight gap exceeds this
QUIET_GAP_BPS = 3000      # in quiet mode, only trade on a gap this big
ORDER_BUDGET = 120        # orders sent before quiet mode starts
VEL_BARS = 5              # window for the velocity trim
VEL_EXIT_BPS = -30        # 5-bar move that triggers the trim
VEL_KEEP_BPS = 5000       # weight the trim sells down to
VEL_COOLDOWN = 30         # bars with no buys after a trim
MAX_SLIPPAGE_BPS = 100    # 1% past the latest close; fills move ~6 bps


def _trunc_div(a, b):
    """Integer division truncated toward zero (deterministic for negatives)."""
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def _qty_for_value(state, close, value_units):
    """Smallest whole qty worth at least value_units at the given close."""
    spec = state.symbols[SYMBOL]
    scale = 10 ** (spec["qty_scale"] + spec["price_scale"])
    quote = 10 ** state.hello["capital"]["quote_scale"]
    return (value_units * scale + close * quote - 1) // (close * quote)


class Bot:
    def __init__(self):
        self.closes = []        # closes seen so far, oldest first (price ints)
        self.orders_sent = 0    # orders returned so far (drives quiet mode)
        self.dip_timer = 0      # bars left on the post-drop target raise
        self.jump_timer = 0     # bars left on the post-jump target raise
        self.cooldown = 0       # bars left with no buys after a trim

    def _target_weight(self, close):
        """Target weight in bps for this bar's close."""
        n = min(len(self.closes), TREND_BARS)
        avg = sum(self.closes[-n:]) // n
        target = WEIGHT_UP if close > avg else WEIGHT_DOWN
        if self.orders_sent < ORDER_BUDGET and len(self.closes) > FAST_BARS:
            prev = self.closes[-1 - FAST_BARS]
            move = _trunc_div((close - prev) * 10000, prev)
            if move > FAST_MOVE_BPS:
                target += FAST_NUDGE_BPS
            elif move < -FAST_MOVE_BPS:
                target -= FAST_NUDGE_BPS
        if self.dip_timer > 0 or self.jump_timer > 0:
            target = max(target, WEIGHT_SPIKE)
        return max(0, min(10000, target)), avg

    def on_batch(self, state, batch):
        bar = None
        for b in batch["bars"]:
            if b["symbol"] == SYMBOL:
                bar = b
        if bar is None or state.warming_up:
            return []
        close = int(bar["c"])
        if self.closes:
            prev = self.closes[-1]
            move1 = _trunc_div((close - prev) * 10000, prev)
            if move1 <= DROP_BPS:
                self.dip_timer = SPIKE_BARS
            if move1 >= JUMP_BPS:
                self.jump_timer = SPIKE_BARS
        self.closes.append(close)
        if self.dip_timer > 0:
            self.dip_timer -= 1
        if self.jump_timer > 0:
            self.jump_timer -= 1
        if self.cooldown > 0:
            self.cooldown -= 1

        held = state.positions.get(SYMBOL)
        held_qty = held.qty if held is not None else 0
        held_value = state.value(SYMBOL, held_qty) if held_qty else 0
        equity = state.equity if state.equity > 0 else 1

        # --- velocity trim: fast fall while below the slow average ---
        if held_qty > 0 and len(self.closes) > VEL_BARS:
            prev_v = self.closes[-1 - VEL_BARS]
            vel = _trunc_div((close - prev_v) * 10000, prev_v)
            n_avg = min(len(self.closes), TREND_BARS)
            avg = sum(self.closes[-n_avg:]) // n_avg
            if vel <= VEL_EXIT_BPS and close <= avg:
                keep = equity * VEL_KEEP_BPS // 10000
                if held_value - keep >= SLICE:
                    qty = min(_qty_for_value(state, close, held_value - keep), held_qty)
                    if state.value(SYMBOL, qty) >= SLICE:
                        self.orders_sent += 1
                        self.cooldown = VEL_COOLDOWN
                        return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]
                # Position already at/below the keep weight: nothing to trim.
                self.cooldown = VEL_COOLDOWN

        target, _avg = self._target_weight(close)
        current_bps = held_value * 10000 // equity
        gap = target - current_bps

        quiet = self.orders_sent >= ORDER_BUDGET
        spike_active = self.dip_timer > 0 or self.jump_timer > 0
        if quiet:
            if spike_active and current_bps < WEIGHT_SPIKE and self.cooldown == 0:
                return self._buy_slice(state, held_value, equity)
            if gap > QUIET_GAP_BPS and self.cooldown == 0:
                return self._buy_slice(state, held_value, equity)
            if -gap > QUIET_GAP_BPS:
                return self._sell_slice(state, held_qty, held_value)
            return []
        if gap > ACT_GAP_BPS and self.cooldown == 0:
            return self._buy_slice(state, held_value, equity)
        if -gap > ACT_GAP_BPS:
            return self._sell_slice(state, held_qty, held_value)
        return []

    def _buy_slice(self, state, held_value, equity):
        """One $100 buy, or nothing when the caps forbid it."""
        if state.cash < SLICE:
            return []
        if equity - held_value < SLICE:
            return []
        self.orders_sent += 1
        return [{"side": "buy", "symbol": SYMBOL,
                 "notional_quote_units": SLICE,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]

    def _sell_slice(self, state, held_qty, held_value):
        """Sell $100 worth, or the whole position when that is smaller."""
        if held_qty <= 0:
            return []
        if held_value <= SLICE:
            qty = held_qty  # emptying the position: no minimum applies
        else:
            qty = min(_qty_for_value(state, int(state.close(SYMBOL)), SLICE), held_qty)
            if state.value(SYMBOL, qty) < SLICE:
                qty = held_qty
        if qty <= 0:
            return []
        self.orders_sent += 1
        return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
