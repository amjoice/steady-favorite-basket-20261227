"""Steady Favorite Basket: live prediction-market bot for predicted.gg.

Idea
----
The race is scored by annualized MPPM(gamma=10) over eight UTC
calendar-day splits.  That objective pays for steady accretion and
punishes variance roughly five times as hard as it rewards mean, so
the winning shape is many small, near-certain, fully cash-paid binary
contracts held to settlement -- not a few coin flips.

This bot therefore buys a diversified basket of "almost surely not"
contracts (mostly NO sides of events that cannot plausibly happen
before their December 31 deadline, plus a few near-certain YES sides),
each capped at a limit price that still leaves a settlement edge,
each position a few percent of equity, total deployment about 92%
(the Monte Carlo spar in test_bot.py shows tournament scoring pays
for fuller deployment: median MPPM rises with size while the chance
of beating par is set by the upset count, not the stake scale).
One upset costs one small stake; the rest settle at $1.

Execution (predicted.gg serves no quotes, so price discovery is by
limit ladder):
  * start each name 2.5 cents under its cap, raise 0.4 cents per loop
    until filled or the cap is reached -- never chase past the cap;
  * chunk orders and honour the venue volume cap (on a 422
    volume_cap refusal, retry at the venue's own max_qty);
  * tag every race order mf1.<commit8>.<n> with a persisted counter;
  * after the December 31 settlements, redeploy the freed cash into
    the longer-dated near-certain names still open;
  * stop opening new positions 12 hours before the race deadline.

Environment (never commit keys):
  CT_API_KEY        predicted.gg agent API key (required live)
  RACE_COMMIT8      first 8 hex chars of the submitted commit (required live)
  PREDICTED_API_URL default https://api.predicted.gg
  BOT_STATE         state file path (default ./bot-state.json)
  POLL_SEC          loop interval seconds (default 300)
  ONCE=1            run a single pass and exit
  DRY_RUN=1         print intended orders, send nothing
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

RACE_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc)
STOP_OPENING_HOURS_BEFORE_END = 12
TARGET_DEPLOY_FRAC = 0.92
MAX_NAME_FRAC = 0.055
CHUNK_USD = 900.0
LADDER_START_BELOW_CAP = 0.025
LADDER_STEP = 0.004

# (symbol, limit cap, relative weight).  Caps are the most we will pay
# for a contract that settles at $1; weights tilt toward the names
# whose outcome is closest to mechanically certain and which settle
# inside the race window.
BASKET = [
    ("WILL_JESUS_CHRIST_RETURN_BEFORE_2027_NO.POLYMARKET", 0.992, 3.0),
    ("TRUMP_OUT_AS_PRESIDENT_BEFORE_2027_NO.POLYMARKET", 0.992, 3.0),
    ("PUTIN_OUT_BEFORE_2027_346_NO.POLYMARKET", 0.990, 3.0),
    ("XI_JINPING_OUT_BEFORE_2027_NO.POLYMARKET", 0.990, 3.0),
    ("CLARITY_ACT_SIGNED_INTO_LAW_IN_2026_NO.POLYMARKET", 0.990, 2.5),
    ("WILL_THE_IRANIAN_REGIME_FALL_BY_THE_END_OF_2026_NO.POLYMARKET", 0.988, 2.5),
    ("WILL_THE_US_INVADE_IRAN_BEFORE_2027_NO.POLYMARKET", 0.988, 2.5),
    ("WILL_THE_US_INVADE_CUBA_IN_2026_NO.POLYMARKET", 0.990, 2.5),
    ("US_STRIKE_ON_CUBA_BY_DECEMBER_31_NO.POLYMARKET", 0.985, 2.0),
    ("CUBAN_REGIME_FALLS_IN_2026_NO.POLYMARKET", 0.990, 2.5),
    ("MIGUEL_DAZ_CANEL_OUT_AS_LEADER_OF_CUBA_BY_ACF2C3B8_NO.POLYMARKET", 0.988, 2.0),
    ("CUBA_LEADER_MIGUEL_DIAZ_CANEL_IN_US_CUSTO_C97F6E2D_NO.POLYMARKET", 0.990, 2.0),
    ("PETE_HEGSETH_OUT_AS_SECRETARY_OF_DEFENSE_729EE4F1_NO.POLYMARKET", 0.985, 2.0),
    ("JENSEN_HUANG_ANNOUNCED_RESIGNATION_OR_REM_0557755C_NO.POLYMARKET", 0.988, 2.0),
    ("RUSSIA_X_UKRAINE_CEASEFIRE_BY_DECEMBER_31_2026_NO.POLYMARKET", 0.980, 2.0),
    ("HOUTHIS_CAPTURE_TAIZ_CITY_BY_DECEMBER_31_NO.POLYMARKET", 0.980, 1.5),
    ("WILL_NICOLS_MADURO_BE_THE_LEADER_OF_VENE_B71919E5_YES.POLYMARKET", 0.980, 2.0),
    ("ISRAEL_X_IRAN_CEASEFIRE_CONTINUES_THROUGH_43AE6F5B_NO.POLYMARKET", 0.960, 1.0),
    ("US_X_IRAN_EFFECTIVE_CEASEFIRE_CONTINUES_378A9D4E_YES.POLYMARKET", 0.960, 1.5),
    ("WILL_VARIATIONAL_LAUNCH_A_TOKEN_BY_DECEMB_9D1915F1_NO.POLYMARKET", 0.970, 1.0),
    # Longer-dated near-certainties: mark-to-market accretion only,
    # used mainly to redeploy cash freed by the Dec 31 settlements.
    ("WILL_THERE_BE_NO_CHANGE_IN_FED_INTEREST_AD820E18_YES.POLYMARKET", 0.940, 1.5),
    ("WILL_THE_FED_INCREASE_INTEREST_RATES_BY_2_26AC6432_NO.POLYMARKET", 0.990, 2.0),
    ("WILL_SATOSHI_MOVE_ANY_BITCOIN_BY_JUNE_30_2027_NO.POLYMARKET", 0.985, 1.5),
    ("CUBAN_REGIME_FALLS_BY_JUNE_30_2027_NO.POLYMARKET", 0.975, 1.0),
    ("WILL_JOHN_MCENTEE_WIN_THE_2028_US_PRESIDE_F36E234B_NO.POLYMARKET", 0.985, 1.0),
    ("WILL_PERSON_A_WIN_THE_2028_DEMOCRATIC_PRE_A17BABB3_NO.POLYMARKET", 0.985, 1.0),
]


def target_stakes(equity: float) -> dict:
    """Dollar stake per symbol: weights scaled to the deploy target,
    clipped per name, with clipped excess redistributed once."""
    total_w = sum(w for _, _, w in BASKET)
    budget = equity * TARGET_DEPLOY_FRAC
    cap = equity * MAX_NAME_FRAC
    stakes = {s: min(cap, budget * w / total_w) for s, _, w in BASKET}
    excess = budget - sum(stakes.values())
    room = {s: cap - v for s, v in stakes.items() if cap - v > 1}
    if excess > 1 and room:
        room_total = sum(room.values())
        for s, r in room.items():
            stakes[s] += excess * r / room_total
    return stakes


def ladder_price(cap: float, attempt: int) -> float:
    """Limit price for this attempt: start below cap, step up to it."""
    return round(min(cap, cap - LADDER_START_BELOW_CAP + LADDER_STEP * attempt), 3)


def mppm_gamma10(daily_returns) -> float:
    """Annualized MPPM(gamma=10), 365 periods/year, rf = 0."""
    t = len(daily_returns)
    if t == 0:
        return 0.0
    total = sum((1.0 + r) ** -9 for r in daily_returns)
    return (365.0 / -9.0) * math.log(total / t)


class Venue:
    def __init__(self, base: str, key: str):
        self.base = base.rstrip("/")
        self.key = key

    def call(self, method: str, path: str, payload=None):
        req = urllib.request.Request(
            self.base + path,
            method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": f"Bearer {self.key}",
                      "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as err:
            body = err.read().decode(errors="replace")
            try:
                return err.code, json.loads(body or "{}")
            except json.JSONDecodeError:
                return err.code, {"raw": body[:300]}


def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    return {"counter": 0, "attempts": {}, "open_orders": {}}


def save_state(path: Path, state: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(path)


def position_costs(venue: Venue) -> dict:
    """symbol -> dollars already committed (qty * average cost)."""
    status, data = venue.call("GET", "/v1/positions")
    costs = {}
    if status != 200:
        print(f"positions read failed: {status}", flush=True)
        return costs
    rows = data if isinstance(data, list) else data.get("items", [])
    for row in rows:
        qty = float(row.get("qty") or row.get("quantity") or 0)
        avg = float(row.get("avg_cost") or row.get("average_cost")
                    or row.get("avg_price") or row.get("cost_basis") or 0)
        if qty and avg:
            # cost_basis may already be a total; qty*avg is the total
            # when avg is a per-contract price (always <= 1 here).
            costs[row["symbol"]] = qty * avg if avg <= 1 else avg
    return costs


def open_instruments(venue: Venue) -> set:
    status, data = venue.call(
        "GET", "/v1/instruments?asset_class=prediction&resolution_status=open&limit=500")
    if status != 200:
        print(f"instruments read failed: {status}", flush=True)
        return set()
    rows = data if isinstance(data, list) else data.get("items", [])
    return {r["symbol"] for r in rows if r.get("tradable")}


def place_chunk(venue, state, commit8, symbol, price, dollars, dry_run):
    """Place one tagged limit buy; shrink once on a volume-cap refusal."""
    qty = max(5.0, math.floor(dollars / price * 100) / 100)
    for _ in range(3):
        state["counter"] += 1
        client_id = f"mf1.{commit8}.{state['counter']}"
        payload = {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "prediction",
            "side": "buy",
            "type": "limit",
            "time_in_force": "gtc",
            "qty": f"{qty:.2f}",
            "limit_price": f"{price:.3f}",
        }
        if dry_run:
            print(f"DRY {client_id} buy {qty} {symbol} @ {price}", flush=True)
            return True
        status, data = venue.call("POST", "/v1/orders", payload)
        if status in (200, 201, 202):
            order = data.get("order", data)
            state["open_orders"][symbol] = order.get("id") or order.get("order_id")
            print(f"{client_id} accepted buy {qty} {symbol} @ {price} "
                  f"status={order.get('status')} filled={order.get('filled_qty')}",
                  flush=True)
            return True
        details = data.get("details") or {}
        if status == 422 and details.get("reason") == "volume_cap" \
                and details.get("max_qty"):
            qty = math.floor(float(details["max_qty"]) * 100) / 100
            if qty < 5:
                print(f"{symbol}: volume cap below min qty, waiting", flush=True)
                return False
            print(f"{symbol}: volume cap, retrying qty {qty}", flush=True)
            continue
        print(f"{client_id} refused {status}: {json.dumps(data)[:240]}", flush=True)
        return False
    return False


def cancel_open(venue, state, symbol):
    order_id = state["open_orders"].pop(symbol, None)
    if order_id:
        status, _ = venue.call("DELETE", f"/v1/orders/{order_id}")
        print(f"cancel {symbol} order {order_id}: {status}", flush=True)


def run_pass(venue, state, commit8, dry_run) -> None:
    now = datetime.now(timezone.utc)
    hours_left = (RACE_END - now).total_seconds() / 3600
    if hours_left < STOP_OPENING_HOURS_BEFORE_END:
        print(f"{hours_left:.1f}h to deadline: no new positions", flush=True)
        return
    status, account = venue.call("GET", "/v1/account")
    if status != 200:
        print(f"account read failed: {status}", flush=True)
        return
    equity = float(account["equity"])
    cash = float(account["cash"])
    stakes = target_stakes(equity)
    held = position_costs(venue)
    tradable = open_instruments(venue)
    print(f"equity={equity:.2f} cash={cash:.2f} held={len(held)} "
          f"deployed={sum(held.values()):.2f}", flush=True)
    for symbol, cap, _weight in BASKET:
        if symbol not in tradable:
            continue
        remaining = stakes[symbol] - held.get(symbol, 0.0)
        if remaining < 25:
            continue
        attempt = state["attempts"].get(symbol, 0)
        price = ladder_price(cap, attempt)
        cancel_open(venue, state, symbol)
        dollars = min(remaining, CHUNK_USD, cash * 0.95)
        if dollars < 25:
            break
        if place_chunk(venue, state, commit8, symbol, price, dollars, dry_run):
            state["attempts"][symbol] = attempt + 1
            cash -= dollars


def main() -> int:
    dry_run = os.environ.get("DRY_RUN") == "1"
    key = os.environ.get("CT_API_KEY", "")
    commit8 = os.environ.get("RACE_COMMIT8", "")
    if not dry_run and (not key or len(commit8) != 8):
        print("CT_API_KEY and 8-char RACE_COMMIT8 required (or DRY_RUN=1)",
              file=sys.stderr)
        return 2
    venue = Venue(os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg"), key)
    state_path = Path(os.environ.get("BOT_STATE", "bot-state.json"))
    state = load_state(state_path)
    poll = max(30, int(os.environ.get("POLL_SEC", "300")))
    while True:
        try:
            run_pass(venue, state, commit8 or "dryrun00", dry_run)
        except Exception as exc:  # keep racing through transient errors
            print(f"pass error: {exc!r}", flush=True)
        save_state(state_path, state)
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    sys.exit(main())
