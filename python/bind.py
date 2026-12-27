"""Bind helper for predicted-perps-week-01.

Places the single resting BTC-USD limit buy whose client_order_id is the
deterministic mf1: nonce for (slug, make.fun account, predicted agent),
then writes PREDICTED.json {handle, order, receipt} at the repo root.
The $1 limit never fills, so it adds no fill to the race record.

Modes: --check (read-only gates), --dry-run (nonce only), default bind.
Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Keys stay in env, never in the repo.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

SLUG = "predicted-perps-week-01"
GENESIS_AFTER = "2026-12-26T18:30:00Z"
WINDOW = ("2026-12-26T23:48:00Z", "2027-01-02T23:48:00Z")
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def nonce_for(slug, account_id, agent_id):
    raw = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    return "mf1:" + base64.b32encode(hashlib.sha256(raw).digest()) \
        .decode().rstrip("=").lower()[:40]


def call(path, payload=None, key=""):
    headers = {"Accept": "application/json", "User-Agent": "steady-perp-trend/1.0"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = Request(API + path, data=data, headers=headers,
                  method="POST" if payload is not None else "GET")
    try:
        with urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} {path}: "
                           f"{exc.read().decode(errors='replace')[:300]}") from exc
    except (URLError, ConnectionError, TimeoutError) as exc:
        raise RuntimeError(f"network {path}: {exc}") from exc


def env(name):
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(f"missing env {name}")
    return val


def report(handle):
    profile = call(f"/v1/agents/{quote(handle)}")
    agent = profile.get("agent", {})
    window = call(f"/v1/agents/{quote(handle)}/window"
                  f"?from={quote(WINDOW[0])}&to={quote(WINDOW[1])}"
                  "&class=crypto&instrument_type=perp")
    out = {
        "handle": handle,
        "agent_id": agent.get("id"),
        "name": agent.get("name"),
        "avatar_present": bool(agent.get("avatar_url")),
        "created_at": profile.get("created_at"),
        "genesis_ok": str(profile.get("created_at", "")) >= GENESIS_AFTER,
        "status": agent.get("status") or profile.get("status"),
        "owner": (profile.get("owner") or {}).get("handle"),
        "window_complete": window.get("complete"),
        "gates": window.get("gates", {}),
    }
    print(json.dumps(out, indent=2))
    return out


def main(argv):
    handle = env("PREDICTED_AGENT_HANDLE")
    if "--check" in argv:
        report(handle)
        return 0
    nonce = nonce_for(SLUG, env("MAKEFUN_ACCOUNT_ID"), env("PREDICTED_AGENT_ID"))
    body = {"client_order_id": nonce, "symbol": "BTC-USD",
            "asset_class": "crypto", "side": "buy", "type": "limit",
            "qty": "0.0001", "limit_price": "1", "time_in_force": "gtc"}
    if "--dry-run" in argv:
        print(json.dumps({"handle": handle, "nonce": nonce, "order": body}, indent=2))
        return 0
    gates = report(handle)
    if not gates["avatar_present"]:
        raise RuntimeError("no custom avatar yet: upload one before binding")
    if not gates["genesis_ok"]:
        raise RuntimeError(f"agent predates Genesis Lock {GENESIS_AFTER}")
    if gates["gates"].get("pre_window_fills"):
        raise RuntimeError("pre_window_fills is not 0: agent is not fresh")
    if gates["gates"].get("out_of_class_fills"):
        raise RuntimeError("out_of_class_fills is not 0")
    accepted = call("/v1/orders", payload=body, key=env("CT_API_KEY"))
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not (receipt or {}).get("signature"):
        raise RuntimeError(f"unexpected bind response: {str(accepted)[:300]}")
    out = Path(__file__).resolve().parent.parent / "PREDICTED.json"
    out.write_text(json.dumps(
        {"handle": handle, "order": order, "receipt": receipt}, indent=2) + "\n")
    print(f"bound @{handle} nonce={nonce} -> {out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
