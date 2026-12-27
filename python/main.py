"""Steady Perp Trend: low-gross trend bot for predicted-perps-week-01.

Runs outside the make.fun sandbox, on the entrant's own machine, against
predicted.gg paper perpetuals. One cycle per invocation (ONCE=1) or a loop.

Sizing is built for MPPM at gamma 10, which taxes variance hard: gross
exposure is capped near a quarter of equity, each coin is held only while
its hourly trend points up, entries are tranched, and a 4% peak drawdown
flattens the book for a day. Every race order is tagged mf1.<commit8>.<n>.

Env: CT_API_KEY, RACE_COMMIT8 required. Optional: BOT_STATE_PATH,
POLL_INTERVAL_SEC, DRY_RUN=1 (print orders, send nothing), ONCE=1.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "steady-perp-trend/1.0"
# Coin -> share of equity when its trend is up. Sum is the gross cap.
WEIGHTS = {"BTC": 0.12, "ETH": 0.09, "SOL": 0.06}
assert sum(WEIGHTS.values()) <= 0.27  # gross cap, well under the 5x venue limit
TRANCHE = 0.05          # most equity one order may add in one cycle
DEADBAND = 0.015        # ignore target gaps below this share of equity
DRAWDOWN_STOP = 0.04    # flatten and pause a day past this peak drawdown
NO_NEW_BUYS_AFTER = "2027-01-02T12:00:00Z"
FLATTEN_AFTER = "2027-01-02T21:30:00Z"
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")


def http_json(url, payload=None, key=""):
    headers = {"Accept": "application/json", "User-Agent": UA}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = Request(url, data=data, headers=headers,
                  method="POST" if payload is not None else "GET")
    last = None
    for attempt in range(3):
        try:
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except (HTTPError, URLError, ConnectionError, TimeoutError) as exc:
            last = exc
            if isinstance(exc, HTTPError) and exc.code < 500:
                body = exc.read().decode(errors="replace")[:300]
                raise RuntimeError(f"HTTP {exc.code} {url}: {body}") from exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed {url}: {last}")


def ema(values, span):
    if not values:
        return 0.0
    k = 2.0 / (span + 1.0)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1.0 - k)
    return out


def hourly_closes(coin, hours=72):
    """Recent hourly closes from Hyperliquid's public candle endpoint."""
    now_ms = int(time.time() * 1000)
    body = {"type": "candleSnapshot",
            "req": {"coin": coin, "interval": "1h",
                    "startTime": now_ms - hours * 3600_000, "endTime": now_ms}}
    rows = http_json("https://api.hyperliquid.xyz/info", payload=body)
    closes = []
    for row in rows or []:
        try:
            closes.append(float(row["c"]))
        except (KeyError, TypeError, ValueError):
            continue
    return closes


def trend_up(closes):
    """Up only when fast EMA, slow EMA and price agree; else flat."""
    if len(closes) < 30:
        return False
    fast, slow = ema(closes, 12), ema(closes, 48)
    return fast > slow and closes[-1] > slow


def realised_vol(closes):
    """Per-hour return stdev over the last day, as a rough risk gauge."""
    tail = closes[-25:]
    rets = [math.log(b / a) for a, b in zip(tail, tail[1:]) if a > 0 and b > 0]
    if len(rets) < 8:
        return 0.0
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))


def vol_scale(closes):
    """Halve size when hourly vol runs hot; never lever up when calm."""
    vol = realised_vol(closes)
    if vol <= 0.004:
        return 1.0
    return max(0.35, 0.004 / vol)


class Bot:
    def __init__(self):
        self.key = os.environ.get("CT_API_KEY", "").strip()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
        self.dry = os.environ.get("DRY_RUN", "") == "1"
        if not self.key and not self.dry:
            raise RuntimeError("CT_API_KEY is required")
        if not COMMIT8_RE.match(self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex chars of the submitted commit")
        self.state_path = Path(os.environ.get(
            "BOT_STATE_PATH", str(Path.home() / ".steady-perp-state.json")))
        self.state = self._load()

    def _load(self):
        try:
            return json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return {"seq": int(time.time()), "peak_equity": 0.0, "paused_until": 0}

    def _save(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.state_path)

    def send(self, order):
        self.state["seq"] += 1
        order["client_order_id"] = f"mf1.{self.commit8}.{self.state['seq']}"
        order.setdefault("asset_class", "crypto")
        order.setdefault("type", "market")
        order.setdefault("time_in_force", "gtc")
        if self.dry:
            print("DRY", json.dumps(order))
            return {"order": {"status": "dry-run"}}
        result = http_json(API + "/v1/orders", payload=order, key=self.key)
        status = (result.get("order") or {}).get("status", "?")
        print(f"order {order['client_order_id']} {order['side']} "
              f"{order['symbol']} -> {status}", flush=True)
        return result

    def cycle(self):
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        account = http_json(API + "/v1/account", key=self.key) if not self.dry \
            else {"equity": "100000"}
        equity = float(account.get("equity") or 0)
        if equity <= 0:
            raise RuntimeError("equity unavailable")
        positions = {}
        if not self.dry:
            for item in http_json(API + "/v1/positions", key=self.key).get("items", []):
                positions[item["symbol"]] = item
        peak = max(self.state.get("peak_equity", 0.0), equity)
        self.state["peak_equity"] = peak
        paused = time.time() < self.state.get("paused_until", 0)
        if peak and equity < peak * (1 - DRAWDOWN_STOP) and not paused:
            print(f"drawdown stop: equity {equity:.0f} vs peak {peak:.0f}")
            self.state["paused_until"] = time.time() + 24 * 3600
            paused = True
        flatten = now >= FLATTEN_AFTER or paused
        for coin, weight in WEIGHTS.items():
            symbol = f"{coin}-PERP.HYPERLIQUID"
            held = positions.get(symbol, {})
            held_qty = float(held.get("qty") or 0)
            closes = hourly_closes(coin)
            if not closes:
                print(f"{symbol}: no prices, skipped")
                continue
            price = closes[-1]
            target = 0.0
            if not flatten and now < NO_NEW_BUYS_AFTER and trend_up(closes):
                target = equity * weight * vol_scale(closes)
            current = held_qty * price
            gap = target - current
            print(f"{symbol} px={price:.2f} trend={'up' if trend_up(closes) else 'flat'} "
                  f"held=${current:.0f} target=${target:.0f}")
            if abs(gap) < equity * DEADBAND:
                continue
            if gap > 0:
                notional = min(gap, equity * TRANCHE)
                self.send({"symbol": symbol, "side": "buy",
                           "notional": f"{notional:.2f}"})
            elif held_qty > 0:
                if target == 0.0:
                    qty = str(held.get("qty"))
                else:
                    qty = f"{min(held_qty, abs(gap) / price):.6f}"
                if float(qty) > 0:
                    self.send({"symbol": symbol, "side": "sell", "qty": qty})
        self._save()


def main():
    bot = Bot()
    poll = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "1200")))
    while True:
        try:
            bot.cycle()
        except Exception as exc:  # keep the loop alive across API hiccups
            print(f"cycle error: {exc}", file=sys.stderr, flush=True)
        if os.environ.get("ONCE", "") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    raise SystemExit(main())
