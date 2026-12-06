"""MT5 bridge — runs on the Windows host next to the MetaTrader 5 terminal.

Exposes the small HTTP contract the Hermes plugin expects. The plugin never sees broker
credentials: it holds one bearer token, everything else stays here.

    # install the MetaTrader5 package from PyPI on the Windows host
    set CT_BRIDGE_TOKEN=<long random string>
    set CT_MT5_LOGIN=<demo account number>
    set CT_MT5_PASSWORD=<demo password>
    set CT_MT5_SERVER=<broker server string>
    set CT_SYMBOLS=XAUUSD
    python mt5_bridge.py

Binds to 127.0.0.1 by default. Put it on the tailnet interface (CT_BRIDGE_HOST=100.x.y.z)
and never expose a public port.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

TOKEN = os.environ.get("CT_BRIDGE_TOKEN", "")
HOST = os.environ.get("CT_BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("CT_BRIDGE_PORT", "8787"))
SYMBOLS = [s.strip().upper() for s in os.environ.get("CT_SYMBOLS", "XAUUSD").split(",") if s.strip()]
STATE_FILE = Path(os.environ.get("CT_STATE_FILE", "ct_state.json"))
DEVIATION = int(os.environ.get("CT_DEVIATION", "20"))


def _mt5():
    try:
        import MetaTrader5 as m
    except ImportError as exc:  # pragma: no cover - Windows only
        raise RuntimeError(
            "MetaTrader5 package missing. Install it from PyPI on the Windows host: https://pypi.org/project/MetaTrader5/"
        ) from exc
    return m


class DayState:
    """Day-start equity and peak equity, persisted so a restart cannot reset the loss counter."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.day = date.today()
        self.start_equity: float | None = None
        self.peak_equity: float | None = None
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return
        if raw.get("day") != self.day.isoformat():
            return
        self.start_equity = raw.get("start_equity")
        self.peak_equity = raw.get("peak_equity")

    def _save(self) -> None:
        self.path.write_text(
            json.dumps(
                {
                    "day": self.day.isoformat(),
                    "start_equity": self.start_equity,
                    "peak_equity": self.peak_equity,
                }
            )
        )

    def update(self, equity: float) -> tuple[float, float]:
        with self.lock:
            today = date.today()
            if today != self.day:
                self.day, self.start_equity, self.peak_equity = today, equity, equity
            if self.start_equity is None:
                self.start_equity = equity
            self.peak_equity = max(self.peak_equity or equity, equity)
            self._save()
            return self.start_equity, self.peak_equity


STATE = DayState(STATE_FILE)


def connect() -> None:
    m = _mt5()
    kwargs: dict[str, Any] = {"timeout": 60_000}
    for env, key in (("CT_MT5_LOGIN", "login"), ("CT_MT5_PASSWORD", "password"),
                     ("CT_MT5_SERVER", "server")):
        if os.environ.get(env):
            kwargs[key] = int(os.environ[env]) if key == "login" else os.environ[env]
    if not m.initialize(**kwargs):
        raise RuntimeError(f"mt5.initialize failed: {m.last_error()}")
    for sym in SYMBOLS:
        if not m.symbol_select(sym, True):
            raise RuntimeError(f"symbol_select({sym}) failed: {m.last_error()}")


def account_payload() -> dict:
    m = _mt5()
    info = m.account_info()
    if info is None:
        raise RuntimeError(f"account_info failed: {m.last_error()}")
    start, peak = STATE.update(float(info.equity))
    return {
        "equity": float(info.equity),
        "balance": float(info.balance),
        "currency": info.currency,
        "day_start_equity": start,
        "peak_equity": peak,
        "leverage": int(info.leverage),
        "trade_allowed": bool(getattr(info, "trade_allowed", True)),
        "server_time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def positions_payload() -> list[dict]:
    m = _mt5()
    raw = m.positions_get() or []
    return [
        {
            "ticket": int(p.ticket),
            "symbol": p.symbol,
            "type": "buy" if p.type == 0 else "sell",
            "volume": float(p.volume),
            "price_open": float(p.price_open),
            "sl": float(p.sl),
            "tp": float(p.tp),
        }
        for p in raw
    ]


def symbol_payload(name: str) -> dict:
    m = _mt5()
    si = m.symbol_info(name)
    if si is None:
        raise KeyError(f"unknown symbol {name}")
    tick = m.symbol_info_tick(name)
    return {
        "name": si.name,
        "currency_base": getattr(si, "currency_base", ""),
        "currency_profit": getattr(si, "currency_profit", ""),
        "contract_size": float(si.trade_contract_size),
        "tick_size": float(si.trade_tick_size),
        "tick_value": float(si.trade_tick_value),
        "min_lot": float(si.volume_min),
        "lot_step": float(si.volume_step),
        "max_lot": float(si.volume_max),
        "digits": int(si.digits),
        "bid": float(tick.bid) if tick else None,
        "ask": float(tick.ask) if tick else None,
    }


def quote_payload(name: str) -> dict:
    m = _mt5()
    tick = m.symbol_info_tick(name)
    if tick is None:
        raise KeyError(f"no tick for {name}")
    return {
        "symbol": name,
        "bid": float(tick.bid),
        "ask": float(tick.ask),
        "spread": round(float(tick.ask) - float(tick.bid), 6),
    }


def order_payload(body: dict) -> tuple[int, dict]:
    m = _mt5()
    symbol = str(body.get("symbol", "")).upper()
    side = str(body.get("side", "")).lower()
    if symbol not in SYMBOLS:
        return 400, {"retcode": 10013, "error": f"symbol {symbol!r} not in allowlist"}
    if side not in ("buy", "sell"):
        return 400, {"retcode": 10013, "error": "side must be buy or sell"}
    if body.get("sl") in (None, 0, "0"):
        return 400, {"retcode": 10016, "error": "stop loss required"}

    si = m.symbol_info(symbol)
    tick = m.symbol_info_tick(symbol)
    if si is None or tick is None:
        return 400, {"retcode": 10013, "error": "symbol not available"}

    volume = float(body.get("volume") or 0)
    if volume < si.volume_min or volume > si.volume_max:
        return 400, {"retcode": 10014, "error": f"volume {volume} outside broker range"}
    step = float(si.volume_step or 0.01)
    if abs(round(volume / step) * step - volume) > 1e-9:
        return 400, {"retcode": 10014, "error": f"volume not on step {step}"}

    price = float(tick.ask if side == "buy" else tick.bid)
    request = {
        "action": m.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": volume,
        "type": m.ORDER_TYPE_BUY if side == "buy" else m.ORDER_TYPE_SELL,
        "price": price,
        "sl": float(body["sl"]),
        "tp": float(body["tp"]) if body.get("tp") not in (None, 0, "0") else 0.0,
        "deviation": int(body.get("deviation") or DEVIATION),
        "magic": int(body.get("magic") or 770001),
        "comment": str(body.get("comment") or "hermes-ct")[:31],
        "type_time": m.ORDER_TIME_GTC,
        "type_filling": m.ORDER_FILLING_IOC,
    }
    result = m.order_send(request)
    if result is None:
        return 502, {"retcode": -1, "error": str(m.last_error())}
    payload = {
        "ticket": int(getattr(result, "order", 0)),
        "price": float(getattr(result, "price", 0.0)),
        "retcode": int(result.retcode),
        "comment": str(getattr(result, "comment", "")),
    }
    return (200 if result.retcode == m.TRADE_RETCODE_DONE else 400), payload


def close_payload(body: dict) -> tuple[int, dict]:
    m = _mt5()
    ticket = int(body.get("ticket") or 0)
    found = [p for p in (m.positions_get() or []) if int(p.ticket) == ticket]
    if not found:
        return 404, {"retcode": 10013, "error": f"no position {ticket}"}
    pos = found[0]
    tick = m.symbol_info_tick(pos.symbol)
    closing_buy = pos.type == 1  # close a short by buying
    request = {
        "action": m.TRADE_ACTION_DEAL,
        "symbol": pos.symbol,
        "volume": float(body.get("volume") or pos.volume),
        "type": m.ORDER_TYPE_BUY if closing_buy else m.ORDER_TYPE_SELL,
        "position": ticket,
        "price": float(tick.ask if closing_buy else tick.bid),
        "deviation": DEVIATION,
        "magic": int(getattr(pos, "magic", 770001)),
        "comment": "hermes-ct close",
        "type_time": m.ORDER_TIME_GTC,
        "type_filling": m.ORDER_FILLING_IOC,
    }
    result = m.order_send(request)
    if result is None:
        return 502, {"retcode": -1, "error": str(m.last_error())}
    return (
        200 if result.retcode == m.TRADE_RETCODE_DONE else 400,
        {
            "ticket": ticket,
            "price": float(getattr(result, "price", 0.0)),
            "retcode": int(result.retcode),
            "comment": str(getattr(result, "comment", "")),
        },
    )


def make_handler(token: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            sys.stderr.write("[bridge] " + (fmt % args) + "\n")

        def _send(self, code: int, body: Any) -> None:
            raw = json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _auth(self) -> bool:
            header = self.headers.get("Authorization", "")
            if not token or not secrets.compare_digest(header, f"Bearer {token}"):
                self._send(401, {"error": "unauthorized"})
                return False
            return True

        def do_GET(self) -> None:
            if not self._auth():
                return
            path = self.path.split("?")[0]
            try:
                if path == "/health":
                    m = _mt5()
                    info = m.account_info()
                    return self._send(200, {
                        "ok": True,
                        "terminal_connected": info is not None,
                        "trade_allowed": bool(getattr(info, "trade_allowed", True)),
                        "symbols": SYMBOLS,
                    })
                if path == "/account":
                    return self._send(200, account_payload())
                if path == "/positions":
                    return self._send(200, positions_payload())
                if path.startswith("/symbol/"):
                    return self._send(200, symbol_payload(path.rsplit("/", 1)[-1]))
                if path.startswith("/quote/"):
                    return self._send(200, quote_payload(path.rsplit("/", 1)[-1]))
            except KeyError as exc:
                return self._send(404, {"error": str(exc)})
            except Exception as exc:  # surface, never swallow
                return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
            return self._send(404, {"error": "no route"})

        def do_POST(self) -> None:
            if not self._auth():
                return
            size = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except ValueError:
                return self._send(400, {"error": "bad json"})
            path = self.path.split("?")[0]
            try:
                if path == "/order":
                    code, payload = order_payload(body)
                    return self._send(code, payload)
                if path == "/close":
                    code, payload = close_payload(body)
                    return self._send(code, payload)
            except Exception as exc:
                return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
            return self._send(404, {"error": "no route"})

    return Handler


def make_server(host: str = HOST, port: int = PORT, token: str = TOKEN) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(token))


def main() -> int:
    if not TOKEN:
        print("CT_BRIDGE_TOKEN is required", file=sys.stderr)
        return 2
    connect()
    srv = make_server()
    print(f"bridge listening on {HOST}:{srv.server_address[1]} symbols={SYMBOLS}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            _mt5().shutdown()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
