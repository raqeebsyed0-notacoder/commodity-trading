"""Fake MT5 bridge — same contract as the Windows service, no MetaTrader attached.

Lets the plugin's HTTP path, policy gate and ledger be exercised on Linux. The real
bridge implements these endpoints against the MetaTrader5 Python package.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TOKEN = "dev-token"

SPECS: dict[str, dict[str, Any]] = {
    "XAUUSD": {
        "name": "XAUUSD", "currency_base": "XAU", "currency_profit": "USD",
        "contract_size": 100.0, "tick_size": 0.01, "tick_value": 1.0,
        "min_lot": 0.01, "lot_step": 0.01, "max_lot": 50.0, "digits": 2,
    },
    "XBRUSD": {
        "name": "XBRUSD", "currency_base": "XBR", "currency_profit": "USD",
        "contract_size": 1000.0, "tick_size": 0.01, "tick_value": 0.1,
        "min_lot": 0.01, "lot_step": 0.01, "max_lot": 50.0, "digits": 2,
    },
}
QUOTES = {"XAUUSD": (3999.80, 4000.20), "XBRUSD": (78.10, 78.16)}


class State:
    def __init__(self) -> None:
        self.equity = 10_000.0
        self.balance = 10_000.0
        self.day_start_equity = 10_000.0
        self.peak_equity = 10_000.0
        self.positions: list[dict[str, Any]] = []
        self.next_ticket = 5001
        self.lock = threading.Lock()


def make_handler(state: State, token: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):  # keep test output clean
            pass

        def _send(self, code: int, body: Any) -> None:
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _auth(self) -> bool:
            if self.headers.get("Authorization") != f"Bearer {token}":
                self._send(401, {"error": "unauthorized"})
                return False
            return True

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self) -> None:
            if not self._auth():
                return
            path = self.path.split("?")[0]
            if path == "/health":
                return self._send(200, {"ok": True, "terminal_connected": True, "trade_allowed": True})
            if path == "/account":
                with state.lock:
                    return self._send(200, {
                        "equity": state.equity, "balance": state.balance,
                        "currency": "USD", "day_start_equity": state.day_start_equity,
                        "peak_equity": state.peak_equity, "leverage": 100,
                    })
            if path == "/positions":
                with state.lock:
                    return self._send(200, state.positions)
            if path.startswith("/symbol/"):
                name = path.rsplit("/", 1)[-1]
                if name not in SPECS:
                    return self._send(404, {"error": f"unknown symbol {name}"})
                return self._send(200, SPECS[name])
            if path.startswith("/quote/"):
                name = path.rsplit("/", 1)[-1]
                if name not in QUOTES:
                    return self._send(404, {"error": f"unknown symbol {name}"})
                bid, ask = QUOTES[name]
                return self._send(200, {"symbol": name, "bid": bid, "ask": ask,
                                        "spread": round(ask - bid, 5)})
            return self._send(404, {"error": "no route"})

        def do_POST(self) -> None:
            if not self._auth():
                return
            body = self._body()
            path = self.path.split("?")[0]
            if path == "/order":
                symbol = body.get("symbol")
                if symbol not in SPECS:
                    return self._send(400, {"retcode": 10013, "error": "invalid symbol"})
                volume = float(body.get("volume") or 0)
                spec = SPECS[symbol]
                if volume < spec["min_lot"] or volume > spec["max_lot"]:
                    return self._send(400, {"retcode": 10014, "error": "invalid volume"})
                if not body.get("sl"):
                    return self._send(400, {"retcode": 10016, "error": "no stop loss"})
                with state.lock:
                    ticket = state.next_ticket
                    state.next_ticket += 1
                    bid, ask = QUOTES[symbol]
                    fill = ask if body.get("side") == "buy" else bid
                    state.positions.append({
                        "ticket": ticket, "symbol": symbol, "type": body.get("side"),
                        "volume": volume, "price_open": fill, "sl": body.get("sl"),
                        "tp": body.get("tp"),
                    })
                return self._send(200, {"ticket": ticket, "price": fill,
                                        "retcode": 10009, "comment": "done"})
            if path == "/close":
                ticket = int(body.get("ticket") or 0)
                with state.lock:
                    for p in list(state.positions):
                        if p["ticket"] == ticket:
                            state.positions.remove(p)
                            _, bid = QUOTES[p["symbol"]]
                            return self._send(200, {"ticket": ticket, "price": bid,
                                                    "retcode": 10009, "comment": "closed"})
                return self._send(404, {"retcode": 10013, "error": "no position"})
            return self._send(404, {"error": "no route"})

    return Handler


def serve(port: int = 0, token: str = TOKEN):
    """Start the fake bridge in a background thread; returns (server, thread, state)."""
    state = State()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state, token))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, state


if __name__ == "__main__":
    srv, _, _ = serve(8787)
    print(f"fake bridge on http://127.0.0.1:{srv.server_address[1]} token={TOKEN}")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
