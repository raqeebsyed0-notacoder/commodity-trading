"""Reproduction: does a veto at the pre_tool_call gate reach the trade log?

Symptom as reported: every refusal that happens inside the hook (halted, duplicate symbol,
above the approval line) leaves no row in the ledger, so the log a human reads shows fewer
events than the system actually decided.

Runs N=5 to show it is deterministic, not a one-off.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TMP = tempfile.TemporaryDirectory()
BASE = Path(TMP.name)
os.environ.update(
    CT_BRIDGE_TOKEN="probe-token",
    CT_SYMBOLS="XAUUSD",
    CT_STATE_FILE=str(BASE / "bridge_state.json"),
    CT_DATA_DIR=str(BASE / "data"),
)
Path(os.environ["CT_DATA_DIR"]).mkdir()

sys.path.insert(0, str(ROOT / "bridge"))
sys.path.insert(0, str(ROOT / "bridge" / "shim"))
sys.path.insert(0, str(ROOT / "spike"))

import mt5_bridge  # noqa: E402

pkg = BASE / "pkg"
pkg.mkdir()
os.symlink(ROOT / "plugin", pkg / "commodity_trading")
sys.path.insert(0, str(pkg))
ct = importlib.import_module("commodity_trading")

mt5_bridge.connect()
server = mt5_bridge.make_server("127.0.0.1", 0, "probe-token")
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ["CT_BRIDGE_URL"] = f"http://127.0.0.1:{server.server_address[1]}"

limits = {
    "risk_per_trade_pct": "0.5", "approval_pct_of_equity": "100", "daily_loss_pct": "3",
    "max_drawdown_pct": "8", "max_notional_sar": "40000", "max_exposure_sar": "80000",
    "min_equity_sar": "5000", "max_positions": 2, "cooldown_minutes": 60,
    "account_ccy_to_sar": "3.75",
}
Path(os.environ["CT_DATA_DIR"], "limits.json").write_text(json.dumps(limits))

log_path = Path(os.environ["CT_DATA_DIR"]) / "ledger.db"


def rows() -> tuple[int, list[str]]:
    data = json.loads(ct.ct_log({"limit": 100}))
    return len(data["entries"]), [e["event"] for e in data["entries"]]


print("--- before any hook veto ---")
n0, kinds0 = rows()
print("rows:", n0, kinds0)

# Put the system in a state the policy must refuse: halted.
Path(os.environ["CT_DATA_DIR"], "state.json").write_text(json.dumps({"halted": True, "reason": "probe"}))
veto = ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980})
print("hook verdict (halted):", veto)

n1, kinds1 = rows()
print("rows after veto:", n1, kinds1)
print("RESULT: veto recorded in ledger:", n1 > n0)
print("ledger file exists:", log_path.exists(), "size:", log_path.stat().st_size if log_path.exists() else 0)

for i in range(5):
    ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980})
n2, _ = rows()
print(f"after 5 more vetoes: {n2} rows (delta {n2 - n1})")

# second route to a veto: above the approval line
Path(os.environ["CT_DATA_DIR"], "state.json").write_text(json.dumps({"halted": False}))
Path(os.environ["CT_DATA_DIR"], "limits.json").write_text(
    json.dumps(dict(limits, approval_pct_of_equity="5"))
)
print("hook verdict (above approval line):",
      ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980}))
n3, _ = rows()
print(f"after approval-line veto: {n3} rows (delta {n3 - n2})")

server.shutdown()
TMP.cleanup()
