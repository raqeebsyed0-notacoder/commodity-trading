"""Dashboard backend contract test: state, log, halt, resume — no browser, no bridge required."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "spike"))

import fake_bridge  # noqa: E402


def load_api(data_dir: Path):
    spec = importlib.util.spec_from_file_location(
        "ct_dashboard_api", ROOT / "plugin" / "dashboard" / "plugin_api.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["ct_dashboard_api"] = module
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router, prefix="/api/plugins/commodity-trading")
    return app


class DashboardApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, _, cls.state = fake_bridge.serve(port=0)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data = Path(cls.tmp.name)
        os.environ["CT_DATA_DIR"] = str(cls.data)
        os.environ["CT_BRIDGE_URL"] = f"http://127.0.0.1:{cls.server.server_address[1]}"
        os.environ["CT_BRIDGE_TOKEN"] = fake_bridge.TOKEN
        cls.client = TestClient(load_api(cls.data))

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.tmp.cleanup()

    def test_state_shows_unset_limits_and_live_account(self):
        r = self.client.get("/api/plugins/commodity-trading/state")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["limits"]["configured"])
        self.assertEqual(len(body["limits"]["unset"]), 10)
        self.assertEqual(body["account"]["currency"], "USD")
        self.assertEqual(body["positions"], [])
        self.assertTrue(body["chain_ok"])

    def test_halt_and_resume_round_trip(self):
        r = self.client.post("/api/plugins/commodity-trading/halt", json={"reason": "test"})
        self.assertTrue(r.json()["ok"])
        self.assertTrue(json.loads((self.data / "state.json").read_text())["halted"])
        self.assertTrue(self.client.get("/api/plugins/commodity-trading/state").json()["halted"])

        r = self.client.post("/api/plugins/commodity-trading/resume", json={})
        self.assertTrue(r.json()["ok"])
        self.assertFalse(self.client.get("/api/plugins/commodity-trading/state").json()["halted"])

    def test_log_endpoint_returns_written_rows(self):
        self.client.post("/api/plugins/commodity-trading/halt", json={"reason": "log test"})
        rows = self.client.get("/api/plugins/commodity-trading/log?limit=10").json()["entries"]
        self.assertTrue(any(r["event"] == "halt" for r in rows), rows)


if __name__ == "__main__":
    unittest.main(verbosity=2)
