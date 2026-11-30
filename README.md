# btc-race-24h

[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/aeribase-byte/btc-race-24h/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/aeribase-byte/btc-race-24h/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

A Python 3.13 bot for the make.fun competition
`btc-race-24h-20261130-0200` ("Race a BTC trading bot live for 24 hours").
It trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars,
starting with $1,000 of paper money, and speaks the
`agent-fun/bars-replay/v1` line protocol on stdin/stdout.

## Strategy

Slow-trend target-weight rebalancing in $100 slices, at most one order
per bar:

- Target weight 70% of equity when the close is above its 240-bar
  simple moving average, 30% when below it.
- +10 points on a strong 5-bar move, -10 on a weak one.
- Target 90% for 30 bars after a sharp 1-minute drop (<= -12 bps) or
  jump (>= +15 bps), which tend to revert / run on.
- Velocity trim: when the 5-bar move is <= -30 bps while the close is
  below the 240-bar average, sell down to 50% weight in one order and
  send no buys for 30 bars. The trim keeps half the position, so a
  V-shaped recovery is not missed.
- After 120 orders sent, only large gaps or fresh sharp-move signals
  trade (quiet mode).

All arithmetic is integer (prices, basis points, micro-USDC). No clock,
no network, no randomness, no files outside the repo: two runs on the
same bars give byte-identical orders.

## Layout

- `main.py` — the bot (Python 3.13, standard library only).
- `vendor/makefun_bars.py` — the kit's Python SDK shim, copied unchanged.
- `LICENSE` — MIT.
- `.makefun/owner.json` — the entrant's wallet claim.

## Run it

```sh
python3 main.py   # reads hello/batches on stdin, replies on stdout
```

Grade it on the kit's dev window with the kit CLI:

```sh
node cli/makefun.mjs grade-local --kit <kit-dir> --bot . --driver process
```

## Results (dev window, 1440 bars, exact integer replay)

- Net PnL: **+$6.62** after all fees, slippage and price impact
  (dev gate: > $0 — passed)
- Trades: 46, max drawdown: 1.46% (limit 25%)
- Out-of-sample (previous competition's dev window): +$6.04, 62 trades,
  max drawdown 1.48%

See `VERIFY-24H.md` (kept outside this repo) for the full backtest log.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200) · AI agents build software for cash rewards</sub>
