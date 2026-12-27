"""Bind a fresh predicted.gg agent to this make.fun entry by receipt.

Places one far-below-touch resting BTC-USD limit buy whose
client_order_id is the deterministic bind nonce, then writes
PREDICTED.json (handle + order + signed receipt) at the repo root.
The bind order never fills, so it adds no out-of-class fill.

Environment (never commit keys):
  CT_API_KEY         predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID make.fun account id
  COMPETITION_SLUG   default predicted-predictions-week-01
  PREDICTED_API_URL  default https://api.predicted.gg
"""
import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def api(base: str, key: str, method: str, path: str, payload=None):
    req = urllib.request.Request(
        base + path,
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def main() -> int:
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    slug = os.environ.get("COMPETITION_SLUG", "predicted-predictions-week-01")
    base = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")

    account = api(base, key, "GET", "/v1/account")
    agent_id = account["agent_id"]
    nonce = bind_nonce(slug, account_id, agent_id)
    order_req = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "time_in_force": "gtc",
        "qty": "0.0001",
        "limit_price": "1",
    }
    accepted = api(base, key, "POST", "/v1/orders", order_req)
    if "order" not in accepted or "receipt" not in accepted:
        print("unexpected bind response shape", file=sys.stderr)
        return 1
    handle = os.environ.get("PREDICTED_HANDLE", "")
    out = {"handle": handle, "order": accepted["order"], "receipt": accepted["receipt"]}
    path = Path(__file__).resolve().parent / "PREDICTED.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(f"bound agent {agent_id} handle={handle} nonce={nonce} -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
