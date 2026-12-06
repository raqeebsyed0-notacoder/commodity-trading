"""Smoke test for the plugin module itself, against the fake bridge.

Proves: tool registration, the pre_tool_call veto, the fail-closed limit path, and that a
successful ct_order writes decision + fill rows into a verifying ledger.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "spike"))

import fake_bridge  # noqa: E402


class CopyDriftTest(unittest.TestCase):
    """spike/ and plugin/ vendor the same core; drift here is what made a fix land in one only."""

    def test_shared_modules_are_identical(self):
        import hashlib

        for name in ("policy.py", "ledger.py", "bridge_client.py"):
            a = hashlib.sha256((ROOT / "spike" / name).read_bytes()).hexdigest()
            b = hashlib.sha256((ROOT / "plugin" / name).read_bytes()).hexdigest()
            self.assertEqual(a, b, f"{name} drifted between spike/ and plugin/")


class PluginSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, _, cls.state = fake_bridge.serve(port=0)
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        # import the plugin as a package under a temporary parent
        pkg_parent = base / "pkg"
        pkg_parent.mkdir()
        os.symlink(ROOT / "plugin", pkg_parent / "commodity_trading")
        sys.path.insert(0, str(pkg_parent))

        os.environ["CT_BRIDGE_URL"] = f"http://127.0.0.1:{cls.server.server_address[1]}"
        os.environ["CT_BRIDGE_TOKEN"] = fake_bridge.TOKEN
        os.environ["CT_DATA_DIR"] = str(base / "data")
        Path(os.environ["CT_DATA_DIR"]).mkdir()

        cls.ct = importlib.import_module("commodity_trading")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.tmp.cleanup()

    def setUp(self):
        self._data = tempfile.TemporaryDirectory()
        os.environ["CT_DATA_DIR"] = self._data.name
        self._write_limits()

    def tearDown(self):
        # the fake bridge keeps state between tests; flatten so each test starts clean
        for p in list(self.state.positions):
            self.ct.ct_close({"ticket": p["ticket"]})
        self._data.cleanup()

    def _write_limits(self, **overrides):
        limits = {
            "risk_per_trade_pct": "0.5",
            "approval_pct_of_equity": "100",
            "daily_loss_pct": "3",
            "max_drawdown_pct": "8",
            "max_notional_sar": "40000",
            "max_exposure_sar": "80000",
            "min_equity_sar": "5000",
            "max_positions": 2,
            "cooldown_minutes": 60,
            "account_ccy_to_sar": "3.75",
        }
        limits.update(overrides)
        path = Path(os.environ["CT_DATA_DIR"]) / "limits.json"
        path.write_text(json.dumps(limits))

    def test_unset_limits_block_before_anything_else(self):
        Path(os.environ["CT_DATA_DIR"], "limits.json").unlink(missing_ok=True)
        veto = self.ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980})
        self.assertIsNotNone(veto)
        self.assertEqual(veto["action"], "block")
        self.assertIn("unset limits", veto["message"])

    def test_hook_allows_within_limits_then_order_fills_and_books(self):
        self._write_limits()
        args = {"symbol": "XAUUSD", "side": "buy", "stop": 3980}
        self.assertIsNone(self.ct.on_pre_tool_call("ct_order", args))

        out = json.loads(self.ct.ct_order(args))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "filled")
        self.assertEqual(out["lots"], "0.02")

        log = json.loads(self.ct.ct_log({}))
        self.assertTrue(log["chain_ok"])
        self.assertEqual([e["event"] for e in log["entries"]], ["decision", "fill"])

    def test_hook_blocks_above_approval_line(self):
        self._write_limits(approval_pct_of_equity="10")
        veto = self.ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980})
        self.assertIsNotNone(veto)
        self.assertIn("require_approval", veto["message"])

    def test_halt_stops_orders(self):
        self._write_limits()
        self.ct.ct_halt({"reason": "smoke test"})
        try:
            veto = self.ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980})
            self.assertIsNotNone(veto)
            self.assertIn("halted", veto["message"])
        finally:
            self.ct.ct_resume({})

    def test_hook_veto_is_recorded_in_the_ledger(self):
        self._write_limits()
        self.ct.ct_halt({"reason": "regression"})
        try:
            veto = self.ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980})
            self.assertIsNotNone(veto)
            log = json.loads(self.ct.ct_log({}))
            self.assertEqual(log["entries"][-1]["event"], "veto", log["entries"][-3:])
            self.assertIn("halted", log["entries"][-1]["reason"])
            self.assertTrue(log["chain_ok"])
        finally:
            self.ct.ct_resume({})

    def test_hook_ignores_other_tools(self):
        self.assertIsNone(self.ct.on_pre_tool_call("terminal", {"command": "ls"}))

    def test_register_exposes_every_declared_tool(self):
        class Ctx:
            def __init__(self):
                self.tools = {}
                self.hooks = {}

            def register_tool(self, name, **kw):
                self.tools[name] = kw

            def register_hook(self, name, cb):
                self.hooks[name] = cb

        ctx = Ctx()
        self.ct.register(ctx)
        declared = {
            "ct_health", "ct_account", "ct_positions", "ct_quote", "ct_symbol",
            "ct_order", "ct_close", "ct_halt", "ct_resume", "ct_log", "ct_limits",
        }
        self.assertEqual(set(ctx.tools), declared)
        self.assertIn("pre_tool_call", ctx.hooks)


if __name__ == "__main__":
    unittest.main(verbosity=2)
