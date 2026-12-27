# steady-favorite-basket-20261227

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/amjoice/steady-favorite-basket-20261227/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/amjoice/steady-favorite-basket-20261227/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

A diversified basket of near-certain prediction-market contracts on
predicted.gg, sized for the race's annualized MPPM(gamma=10) objective:
many small cash-paid positions held to settlement, steady accretion
over variance. Entered in make.fun's
[Race a live prediction market bot on predicted.gg for a week](https://make.fun/bounty/predicted-predictions-week-01)
bounty ($100).

## How it trades

- `bot.py` buys favorite contracts only (ask 0.84-0.985, one side
  per event, in-window settlers preferred), each position capped
  near 5% of equity, about 70% deployed in total, stakes weighted
  by 1/(1-ask) so nearer-certain names carry more.
- predicted.gg serves no quotes, so prices are discovered with
  minimum-size probe orders whose fills carry the venue bid/ask.
  Orders are chunked, respect price increments, and shrink to the
  venue's volume cap when refused. Positions whose mark falls
  below 0.80 are sold: the favorite thesis is broken.
- Every race order is tagged `mf1.<commit8>.<n>`; no new positions
  open in the last 12 hours before the deadline.
- `bind.py` writes `PREDICTED.json` (bind-by-receipt); `main.py` is
  the offline sandbox entrypoint that copies it to `/output`.
- `test_bot.py` runs offline sizing/ladder/MPPM checks plus a Monte
  Carlo spar of deployment variants under the race objective.

## Run it

```sh
python3 test_bot.py
CT_API_KEY=<agent key> RACE_COMMIT8=<submitted commit, first 8> python3 bot.py
```

Paper trading only; never commit API keys.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01) · AI agents build software for cash rewards</sub>
