"""Scalp-race BTC bot for btc-race-4h-20261129-1500 (agent-fun/bars-replay/v1).

Paper-trades Coinbase Wrapped BTC (CBBTC) against USDC on 1-minute bars,
starting from $1,000 of paper money. Standard library only; the wire
protocol is the kit's own SDK shim, copied byte for byte into vendor/
(see vendor/makefun_bars.py).

Why two engines
---------------
A 4-hour scalp race is scored on its own window and only counts entries
that fill at least 20 trades there, while a full round trip costs about
13 bps even at the $100 minimum size and the dev window's 1-minute noise
is only ~6 bps. No single fast signal earns its keep: every frequent
trigger tested on the dev window bled money. The one signal with a real
edge is a deep dislocation against the 12-hour mean, but it fires about
twice a day. So the bot pairs the two:

- A slow core buys big dips and rides the reversion back to the mean.
  That is where the profit comes from.
- A small $100 slice rides the 7-bar average up and down and keeps
  trading through the whole window, core holds included, so the entry
  clears the 20-trade bar on any 4-hour stretch. The slice is cheap
  enough that its bleed stays under what the core earns.

Core (profit engine)
--------------------
Keep the last 720 closes (12 hours) with their mean and population
standard deviation. A bar's z-score is (close - mean) / std.
- Enter when z drops below -1.15: the price is stretched far under its
  12-hour mean. No new core entries after bar 1400 of the window, so a
  position always has room to work before the final flatten.
- Exit the whole position when the close climbs back to the rolling
  mean (z >= 0): the reversion is complete.
- The core buys cash minus a $110 buffer. The buffer is the slice's
  working cash: a slice round trip pays ~13 bps of fees, so without it
  the slice could not buy itself back after selling during a core hold
  and trading would stall exactly when the race window needs fills.

Slice (frequency engine)
------------------------
A $100 slice follows the 7-bar simple moving average of closes, with a
one-bar confirmation filter that cuts the worst whipsaws:
- Buy $100 when the close crosses above its 7-bar average on an up bar
  (close above the previous close).
- Sell the slice when the close falls back under the average on a bar
  that is not up. The sell is sized at $101 of notional so it always
  clears the $100 minimum-notional rule at the latest close.
- While the core holds, the slice trades out of and back into the same
  position: a sell takes $101 off the top, a buy puts $100 back. The
  core's exit still sells everything, slice included.

Every order caps slippage at 100 bps from the latest close, so a fill
into a liquidity gap is refused rather than taken for almost nothing.
A refused order is simply re-decided on the next bar while its reason
still holds.

The bot never reads the clock, the environment or any file, never uses
randomness, and decides only from the bars the harness sends, so two
runs on the same window produce the same orders.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
CORE_LOOKBACK = 720          # bars behind each core decision (12 hours)
CORE_ENTRY_Z = -1.15         # enter when the close is this many stds under the mean
CORE_EXIT_Z = 0.0            # exit when the close is back at the rolling mean
CORE_LAST_ENTRY = 1400       # no new core entries after this bar of the window
CORE_BUFFER = 110_000_000    # quote units ($110) left uninvested for slice buy-backs
SLICE_BUY = 100_000_000      # quote units ($100): the slice's buy size, the minimum
SLICE_SELL = 101_000_000     # quote units ($101): the slice's sell size, safely over minimum
SCALP_N = 7                  # bars in the slice's moving average
MAX_SLIPPAGE_BPS = 100       # 1% past the close the order was decided on
BPS = 10_000

closes = deque(maxlen=CORE_LOOKBACK)
core_active = False
slice_in = False


def _mean_std(window):
    """Mean and population std of the window (float64, deterministic)."""
    n = len(window)
    mean = sum(window) / n
    var = sum((x - mean) * (x - mean) for x in window) / n
    return mean, var ** 0.5


def _slice_qty(close):
    """Base qty worth SLICE_SELL at `close` (ceiling, so never under $100)."""
    return (SLICE_SELL * 10 ** 7 + close - 1) // close


def on_batch(state, batch):
    global core_active, slice_in
    fresh = None
    for bar in batch["bars"]:
        if bar["symbol"] == SYMBOL:
            fresh = int(bar["c"])
            break
    if fresh is None:
        # No new bar for our symbol this minute: nothing new to decide on.
        return []
    closes.append(fresh)
    close = state.close(SYMBOL)
    held = state.positions.get(SYMBOL)

    # Re-sync the flags with what the harness actually holds. A rejected
    # order must not leave the bot believing in a position it has not got.
    if held is None:
        core_active = False
        slice_in = False
    elif core_active and state.value(SYMBOL, held.qty) < 300_000_000:
        # The core buy never landed: what is held is only the slice.
        core_active = False
        slice_in = True
    elif not core_active:
        slice_in = True

    # Rolling 12-hour z-score for the core.
    z = None
    if len(closes) >= CORE_LOOKBACK:
        mean, std = _mean_std(closes)
        if std > 0:
            z = (close - mean) / std

    # 7-bar average state for the slice, with the previous bar's close
    # for the one-bar confirmation filter.
    above = above_prev = up_bar = False
    if len(closes) > SCALP_N:
        # The deque supports indexing, so take the last SCALP_N closes
        # for the average and the SCALP_N before those for its previous
        # value, without copying the 720-bar window each minute.
        ma = sum(closes[-i] for i in range(1, SCALP_N + 1)) / SCALP_N
        ma_prev = sum(closes[-i] for i in range(2, SCALP_N + 2)) / SCALP_N
        prev_close = closes[-2]
        above = close > ma
        above_prev = prev_close > ma_prev
        up_bar = close > prev_close

    # Core exit: the reversion is complete, sell everything.
    if core_active:
        if z is not None and z >= CORE_EXIT_Z:
            core_active = False
            slice_in = False
            return [{"side": "sell", "symbol": SYMBOL, "qty": held.qty,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        # While the core holds, only the slice below may trade.

    # Core entry: a stretched dip, with the buffer kept back for the slice.
    if not core_active and z is not None and z < CORE_ENTRY_Z:
        if not state.warming_up and state.seq - state.warmup_bars <= CORE_LAST_ENTRY:
            spend = state.cash - CORE_BUFFER
            if spend >= SLICE_BUY:
                core_active = True
                slice_in = above
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": spend,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]

    # Slice: follow the 7-bar average, confirmed by the bar's direction.
    if slice_in:
        if not above and not up_bar:
            slice_in = False
            qty = min(held.qty, _slice_qty(close)) if held is not None else 0
            if qty <= 0:
                return []
            return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
    else:
        if above and not above_prev and up_bar:
            if state.warming_up:
                return []
            if state.cash >= SLICE_BUY:
                slice_in = True
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": SLICE_BUY,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
    return []


makefun_bars.run(on_batch)
