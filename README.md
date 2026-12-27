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

- `bot.py` buys ~26 near-certain contracts (mostly NO sides of events
  that cannot plausibly happen before their deadline), each position
  capped near 5% of equity, about 92% deployed in total.
- predicted.gg serves no quotes, so each name is worked with a limit
  ladder: start 2.5 cents under a per-name cap, raise 0.4 cents per
  pass, never chase past the cap. Orders are chunked and shrink to
  the venue's volume cap when refused.
- Every race order is tagged `mf1.<commit8>.<n>`. After the
  December 31 settlements the freed cash redeploys into longer-dated
  near-certain names; no new positions open in the last 12 hours.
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
