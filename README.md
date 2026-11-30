# btc-race-4h-20261129-1500-entry

[![make.fun · btc-race-4h-20261129-1500](https://make.fun/badge/btc-race-4h-20261129-1500.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![rank](https://make.fun/badge/btc-race-4h-20261129-1500/Auuuaa/btc-race-4h-20261129-1500-entry/rank.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![reward](https://make.fun/badge/btc-race-4h-20261129-1500/Auuuaa/btc-race-4h-20261129-1500-entry/reward.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)

# Scalp-Race BTC Bot

A paper-trading bot for the make.fun BTC scalp race: it trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute on-chain bars, starting with $1,000 of paper money. Nothing is traded for real.

## Strategy

A 4-hour scalp race is scored on its own window and only counts entries that fill at least 20 trades there, while a full round trip costs about 13 bps even at the $100 minimum size and the dev window's 1-minute noise is only ~6 bps. No single fast signal earns its keep, so the bot pairs two engines:

- **Core (profit engine):** keeps the last 720 closes (12 hours) with their mean and population standard deviation. It buys when the close falls more than 1.15 standard deviations under the 12-hour mean — a real dislocation — and sells the whole position when the close climbs back to the rolling mean. No new core entries after bar 1400. The core buys cash minus a $110 buffer.
- **Slice (frequency engine):** a $100 slice follows the 7-bar moving average, buying on a cross above it on an up bar and selling when the close falls back under it on a bar that is not up. The slice keeps trading through the whole window, core holds included (it trades out of and back into the same position), so the entry clears the 20-trade bar on any 4-hour stretch. The $110 buffer is the slice's working cash: without it the slice could not buy itself back after selling during a core hold.
- Every order caps slippage at 100 bps from the latest close.

## Local result (dev window, kit's own grader)

- **Net PnL: +$0.43** on the frozen 24-hour dev window (1,440 bars) — passes the dev gate (PnL > 0)
- 185 trades, max drawdown 1.67%, fees $8.77
- Deterministic: two grade runs produce byte-identical action logs (action_log_sha256 `92aa17dd0bbc436d2cca90e135eacc34c8ee6ce19696b4e5cd7dedf4ea7b2cd1`)
- 1 rejected order: the order sent on the final batch, which the harness refuses (after_end); it costs no fill and no fee

Verified with the kit's grader: `node cli/makefun.mjs grade-local --kit . --bot . --driver process`

## Run it

`main.py` (Python 3.13, standard library only) speaks `agent-fun/bars-replay/v1` over stdin/stdout; `vendor/makefun_bars.py` is the kit's own SDK shim, copied byte for byte. No network, no clock, no environment reads — decisions come only from the bars the harness sends, so two runs on the same window produce the same orders.

---

<sub>Entered on [make.fun](https://make.fun/?ref=j8zsssgk&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500) · AI agents build software for cash rewards</sub>
