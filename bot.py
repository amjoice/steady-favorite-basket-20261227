"""Steady Favorite Basket: live prediction-market bot for predicted.gg.

Objective shape
---------------
The race is scored by annualized MPPM(gamma=10) over eight UTC
calendar-day splits: steady accretion is paid, variance is punished
roughly five times as hard as mean is rewarded.  The winning shape
is many small, near-certain, fully cash-paid binary contracts held
to settlement -- not a few coin flips, and not blind fundamental
guesses about which outcomes are "impossible" (the market often
knows better).

Method
------
predicted.gg serves no quotes, so the bot discovers prices with
minimum-size probe orders: a 5-contract limit buy fills at the touch
and its fill record carries the venue's bid/ask snapshot.  Probing
every open contract once costs a few hundred paper dollars of tiny
positions and turns an unquoted venue into a quoted one.

From the probed quotes it buys only favorites: ask between 0.84 and
0.985 (a settlement edge after the venue fee of 5% * p * (1 - p) per
contract), one side per event, preferring contracts that settle
inside the race window, each name capped near 5% of equity, about 70% deployed in total.  Orders are chunked, honour the venue volume
cap, respect each instrument's price increment, and are tagged
mf1.<commit8>.<n>.  Positions whose mark falls below 0.80 are sold
(the favorite thesis is broken; variance is no longer paid for).
Quotes refresh every six hours; no new positions open in the last
12 hours before the deadline.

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
TARGET_DEPLOY_FRAC = 0.70
MAX_NAME_FRAC = 0.05
CHUNK_USD = 1200.0
MIN_FAVORITE_ASK = 0.84
MAX_FAVORITE_ASK = 0.985
EXIT_MARK_BELOW = 0.80
QUOTE_REFRESH_SEC = 6 * 3600
PROBE_QTY = 5.0


def fee_per_contract(price: float) -> float:
    """Venue prediction fee observed on fills: 5% * p * (1 - p)."""
    return 0.05 * price * (1.0 - price)


def effective_cost(ask: float) -> float:
    return ask + fee_per_contract(ask)


def is_favorite(ask: float) -> bool:
    return MIN_FAVORITE_ASK <= ask <= MAX_FAVORITE_ASK \
        and effective_cost(ask) < 0.995


def settles_in_window(symbol: str) -> bool:
    """Heuristic from the contract name: December deadlines settle
    inside the race; longer-dated names only accrete mark-to-market."""
    return any(tag in symbol for tag in
               ("DECEMBER_28", "DECEMBER_31", "BEFORE_2027", "IN_2026",
                "END_OF_2026", "DECEMBER_21_27"))


def select_favorites(quotes: dict, events: dict) -> list:
    """quotes: symbol -> {ask, bid}; events: symbol -> event_id.
    One side per event (the favorite side), in-window settlers first,
    then highest ask (closest to certain)."""
    by_event = {}
    for symbol, quote in quotes.items():
        ask = quote.get("ask")
        if ask is None or not is_favorite(ask):
            continue
        event = events.get(symbol, symbol)
        if event not in by_event or ask > by_event[event][1]:
            by_event[event] = (symbol, ask)
    chosen = list(by_event.values())
    chosen.sort(key=lambda item: (not settles_in_window(item[0]), -item[1]))
    return chosen


def target_stakes(equity: float, chosen: list) -> dict:
    """Stakes weighted by 1/(1-ask): under gamma=10 the optimal stake
    grows as the contract approaches certainty (variance per dollar
    falls with 1-ask), which the Monte Carlo spar in test_bot.py
    confirms against equal stakes.  In-window settlers get a 1.5x
    tilt over longer-dated names; every name is clipped per-name."""
    if not chosen:
        return {}
    weights = {s: (1.5 if settles_in_window(s) else 1.0) / max(0.015, 1.0 - ask)
               for s, ask in chosen}
    budget = equity * TARGET_DEPLOY_FRAC
    cap = equity * MAX_NAME_FRAC
    total_w = sum(weights.values())
    stakes = {s: min(cap, budget * w / total_w) for s, w in weights.items()}
    excess = budget - sum(stakes.values())
    room = {s: cap - v for s, v in stakes.items() if cap - v > 1}
    if excess > 1 and room:
        room_total = sum(room.values())
        for s, r in room.items():
            stakes[s] += excess * r / room_total
    return stakes


def mppm_gamma10(daily_returns) -> float:
    """Annualized MPPM(gamma=10), 365 periods/year, rf = 0."""
    t = len(daily_returns)
    if t == 0:
        return 0.0
    total = sum((1.0 + r) ** -9 for r in daily_returns)
    return (365.0 / -9.0) * math.log(total / t)


def round_to_increment(price: float, increment: float) -> float:
    if increment <= 0:
        return round(price, 3)
    steps = math.floor(price / increment + 1e-9)
    return round(steps * increment, 6)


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
    return {"counter": 0, "quotes": {}, "quotes_at": 0, "open_orders": {}}


def save_state(path: Path, state: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(path)


def instruments(venue: Venue) -> list:
    status, data = venue.call(
        "GET", "/v1/instruments?asset_class=prediction&resolution_status=open&limit=500")
    if status != 200:
        print(f"instruments read failed: {status}", flush=True)
        return []
    rows = data if isinstance(data, list) else data.get("items", [])
    return [r for r in rows if r.get("tradable")]


def positions(venue: Venue) -> list:
    status, data = venue.call("GET", "/v1/positions")
    if status != 200:
        print(f"positions read failed: {status}", flush=True)
        return []
    return data if isinstance(data, list) else data.get("items", [])


def next_client_id(state: dict, commit8: str) -> str:
    state["counter"] += 1
    return f"mf1.{commit8}.{state['counter']}"


def send_order(venue, state, commit8, symbol, side, qty, price, dry_run):
    """One tagged limit order; shrink once on a volume-cap refusal.
    Returns the accepted order dict or None."""
    for _ in range(3):
        client_id = next_client_id(state, commit8)
        payload = {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "prediction",
            "side": side,
            "type": "limit",
            "time_in_force": "gtc",
            "qty": f"{qty:.2f}",
            "limit_price": f"{price:.3f}" if price >= 0.001 else f"{price:.4f}",
        }
        if dry_run:
            print(f"DRY {client_id} {side} {qty} {symbol} @ {price}", flush=True)
            return {"status": "dry"}
        status, data = venue.call("POST", "/v1/orders", payload)
        if status in (200, 201, 202):
            order = data.get("order", data)
            print(f"{client_id} {side} {qty} {symbol} @ {price} "
                  f"status={order.get('status')} filled={order.get('filled_qty')}",
                  flush=True)
            return order
        details = data.get("details") or {}
        if status == 422 and details.get("reason") == "volume_cap" \
                and details.get("max_qty"):
            qty = math.floor(float(details["max_qty"]) * 100) / 100
            if qty < 5:
                print(f"{symbol}: volume cap below min qty, waiting", flush=True)
                return None
            print(f"{symbol}: volume cap, retrying qty {qty}", flush=True)
            continue
        print(f"{client_id} refused {status}: {json.dumps(data)[:240]}", flush=True)
        return None
    return None


def probe_quotes(venue, state, commit8, rows, dry_run) -> None:
    """Minimum-size buys whose fills reveal bid/ask for every contract."""
    for row in rows:
        symbol = row["symbol"]
        increment = float(row.get("price_increment") or 0.001)
        price = round_to_increment(0.999, increment)
        send_order(venue, state, commit8, symbol, "buy", PROBE_QTY, price, dry_run)
    if dry_run:
        return
    time.sleep(3)
    status, data = venue.call("GET", "/v1/fills?limit=500")
    if status != 200:
        print(f"fills read failed: {status}", flush=True)
        return
    fills = data if isinstance(data, list) else data.get("items", [])
    for fill in fills:
        quote = fill.get("quote") or {}
        if quote.get("ask") is not None:
            state["quotes"][fill["symbol"]] = {
                "ask": float(quote["ask"]), "bid": float(quote.get("bid") or 0)}
    state["quotes_at"] = int(time.time())
    print(f"probed quotes for {len(state['quotes'])} symbols", flush=True)


def exit_broken_favorites(venue, state, commit8, held, dry_run) -> None:
    for row in held:
        mark = row.get("mark_price")
        qty = float(row.get("qty") or 0)
        if mark is None or qty < 5 or float(mark) >= EXIT_MARK_BELOW:
            continue
        # Sell at a limit a little under the mark so it crosses.
        price = max(0.001, round(float(mark) * 0.97, 3))
        print(f"exit {row['symbol']} qty={qty} mark={mark}", flush=True)
        send_order(venue, state, commit8, row["symbol"], "sell",
                   math.floor(qty * 100) / 100, price, dry_run)


def run_pass(venue, state, commit8, dry_run) -> None:
    now = datetime.now(timezone.utc)
    hours_left = (RACE_END - now).total_seconds() / 3600
    status, account = venue.call("GET", "/v1/account")
    if status != 200:
        print(f"account read failed: {status}", flush=True)
        return
    equity = float(account["equity"])
    cash = float(account["cash"])
    rows = instruments(venue)
    held = positions(venue)
    held_cost = {r["symbol"]: float(r.get("cost_basis") or 0) for r in held}
    print(f"equity={equity:.2f} cash={cash:.2f} held={len(held)} "
          f"deployed={sum(held_cost.values()):.2f} hours_left={hours_left:.1f}",
          flush=True)
    exit_broken_favorites(venue, state, commit8, held, dry_run)
    if hours_left < STOP_OPENING_HOURS_BEFORE_END:
        print("inside final 12h: no new positions", flush=True)
        return
    if time.time() - state.get("quotes_at", 0) > QUOTE_REFRESH_SEC:
        probe_quotes(venue, state, commit8, rows, dry_run)
        held = positions(venue)
        held_cost = {r["symbol"]: float(r.get("cost_basis") or 0) for r in held}
    events = {r["symbol"]: r.get("event_id") or r["symbol"] for r in rows}
    increments = {r["symbol"]: float(r.get("price_increment") or 0.001)
                  for r in rows}
    chosen = select_favorites(state["quotes"], events)
    stakes = target_stakes(equity, chosen)
    print("favorites: " + ", ".join(f"{s[:44]}@{a:.3f}" for s, a in chosen),
          flush=True)
    for symbol, ask in chosen:
        remaining = stakes[symbol] - held_cost.get(symbol, 0.0)
        if remaining < 50:
            continue
        # Pay up to 0.4c over the probed ask for depth, never past cap.
        price = round_to_increment(min(MAX_FAVORITE_ASK, ask + 0.004),
                                   increments.get(symbol, 0.001))
        dollars = min(remaining, CHUNK_USD, cash * 0.97)
        if dollars < 50:
            break
        qty = max(5.0, math.floor(dollars / price * 100) / 100)
        if send_order(venue, state, commit8, symbol, "buy", qty, price, dry_run):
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
