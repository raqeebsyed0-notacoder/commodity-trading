"""Discriminating probe for the veto-not-logged symptom.

H1 control flow: the hook returns before any write exists.
H2 data dir: the hook writes to a different ledger than the one the log tool reads.
H3 read filter: the row is written but trade_log() drops the kind.
H4 silent exception: append raises and something swallows it.

One observation separates them: call the exact write path the fix will use, from inside the
same process and data dir, then read it back through ct_log and look for stray ledger files.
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
    CT_BRIDGE_TOKEN="probe-token", CT_SYMBOLS="XAUUSD",
    CT_STATE_FILE=str(BASE / "bridge_state.json"), CT_DATA_DIR=str(BASE / "data"),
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

Path(os.environ["CT_DATA_DIR"], "limits.json").write_text(json.dumps({
    "risk_per_trade_pct": "0.5", "approval_pct_of_equity": "100", "daily_loss_pct": "3",
    "max_drawdown_pct": "8", "max_notional_sar": "40000", "max_exposure_sar": "80000",
    "min_equity_sar": "5000", "max_positions": 2, "cooldown_minutes": 60,
    "account_ccy_to_sar": "3.75",
}))
Path(os.environ["CT_DATA_DIR"], "state.json").write_text(json.dumps({"halted": True}))


def snapshot(label: str) -> int:
    data = json.loads(ct.ct_log({"limit": 200}))
    dbs = list(BASE.rglob("ledger.db"))
    print(f"{label}: rows={len(data['entries'])} kinds={[e['event'] for e in data['entries']]} "
          f"dbs={[str(p.relative_to(BASE)) for p in dbs]} "
          f"sizes={[p.stat().st_size for p in dbs]}")
    return len(data["entries"])


n0 = snapshot("start")

# H1/H2: does the hook itself append anything?
print("hook:", ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980}))
n1 = snapshot("after hook veto")

# H3/H4: the write path the fix would use, same module instance, same data dir
digest = ct.ledger().append("veto_probe", {"why": "direct append from probe"})
print("direct append returned:", digest[:16], "...")
n2 = snapshot("after direct append")

print()
print("H1 control-flow (hook has no write):", "supported" if n1 == n0 else "refuted")
print("H2 data-dir divergence:", "refuted" if len(list(BASE.rglob('ledger.db'))) == 1 else "supported")
print("H3 read-filter drops veto rows:", "refuted" if n2 > n1 else "supported")
print("H4 silent exception in append:", "refuted" if n2 > n1 else "still possible")

server.shutdown()
TMP.cleanup()
