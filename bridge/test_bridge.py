"""Contract test for the Windows bridge, run on Linux against the MetaTrader5 shim.

Proves the HTTP routes, auth, request shaping and rejection paths. It does not prove
anything about real MT5 fills, slippage or broker-side rejections.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPIKE = HERE.parent / "spike"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "shim"))
sys.path.insert(0, str(SPIKE))

_tmp = tempfile.TemporaryDirectory()
os.environ["CT_BRIDGE_TOKEN"] = "test-token"
os.environ["CT_STATE_FILE"] = str(Path(_tmp.name) / "ct_state.json")
os.environ["CT_SYMBOLS"] = "XAUUSD"

import mt5_bridge  # noqa: E402  (env must be set first)
from bridge_client import BridgeClient, BridgeError  # noqa: E402


class BridgeContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = mt5_bridge.make_server("127.0.0.1", 0, "test-token")
        import threading

        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.client = BridgeClient(cls.base, "test-token")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        _tmp.cleanup()

    def test_health_and_account(self):
        h = self.client.health()
        self.assertTrue(h["ok"])
        self.assertEqual(h["symbols"], ["XAUUSD"])
        a = self.client.account()
        self.assertEqual(a["currency"], "USD")
        self.assertEqual(a["equity"], 10_000.0)

    def test_symbol_and_quote(self):
        s = self.client.symbol("XAUUSD")
        self.assertEqual(s["contract_size"], 100.0)
        self.assertEqual(s["tick_value"], 1.0)
        q = self.client.quote("XAUUSD")
        self.assertGreater(q["ask"], q["bid"])
        self.assertAlmostEqual(q["spread"], 0.4, places=6)

    def test_order_requires_stop(self):
        with self.assertRaises(BridgeError) as ctx:
            self.client.order(symbol="XAUUSD", side="buy", volume=0.01, sl=None)
        self.assertEqual(ctx.exception.status, 400)

    def test_order_rejects_symbol_outside_allowlist(self):
        with self.assertRaises(BridgeError):
            self.client.order(symbol="XBRUSD", side="buy", volume=0.01, sl=3900)

    def test_order_rejects_volume_off_step(self):
        with self.assertRaises(BridgeError):
            self.client.order(symbol="XAUUSD", side="buy", volume=0.015, sl=3900)

    def test_order_and_close_roundtrip(self):
        fill = self.client.order(symbol="XAUUSD", side="buy", volume=0.02, sl=3980, tp=None)
        self.assertEqual(fill["retcode"], 10009)
        self.assertAlmostEqual(fill["price"], 4000.20)
        ticket = fill["ticket"]
        self.assertTrue(any(p["ticket"] == ticket for p in self.client.positions()))
        closed = self.client.close(ticket)
        self.assertEqual(closed["retcode"], 10009)
        self.assertFalse(any(p["ticket"] == ticket for p in self.client.positions()))

    def test_wrong_token_rejected(self):
        with self.assertRaises(BridgeError) as ctx:
            BridgeClient(self.base, "nope").account()
        self.assertEqual(ctx.exception.status, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
