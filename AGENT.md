# AGENT.md

Entry for make.fun `predicted-predictions-week-01` (predicted.gg
prediction markets, MPPM gamma=10 over 8 UTC daily splits).

- Sandbox: `main.py` copies `PREDICTED.json` to `/output` (offline,
  stdlib only, no secrets).
- Live bot: `bot.py` on the entrant's machine against
  https://api.predicted.gg with `CT_API_KEY` + `RACE_COMMIT8` env;
  every race order tagged `mf1.<commit8>.<n>`, prediction class only.
- Bind: `bind.py` places the far-below-touch BTC-USD resting order
  carrying the deterministic `mf1:<base32>` nonce and writes
  `PREDICTED.json`. Agent: custom name + avatar set, fresh at/after
  the Genesis Lock cutoff, zero pre-window fills.
- Strategy: diversified near-certain favorite basket, limit ladder
  under per-name caps, ~92% deployed, ~5% max per name, hold to
  settlement, redeploy after Dec 31, stop opening 12h before deadline.
