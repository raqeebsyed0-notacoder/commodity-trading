"""End-to-end run of the whole stack: plugin -> policy -> bridge -> (MT5 shim) -> ledger.

Not a unit test. This is the run that shows what actually happens when the pieces are wired
together with production code: the real bridge module (against the MetaTrader5 shim) and the
real plugin module, driven through their public handlers.

    PYTHONPATH=bridge:bridge/shim python3 e2e_run.py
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

# --- environment the real modules read at import -------------------------------------------
os.environ["CT_BRIDGE_TOKEN"] = "e2e-token"
os.environ["CT_BRIDGE_HOST"] = "127.0.0.1"
os.environ["CT_BRIDGE_PORT"] = "0"
os.environ["CT_SYMBOLS"] = "XAUUSD"
os.environ["CT_STATE_FILE"] = str(BASE / "bridge_state.json")
os.environ["CT_DATA_DIR"] = str(BASE / "data")
Path(os.environ["CT_DATA_DIR"]).mkdir()

sys.path.insert(0, str(ROOT / "bridge"))
sys.path.insert(0, str(ROOT / "bridge" / "shim"))
sys.path.insert(0, str(ROOT / "spike"))

import mt5_bridge  # noqa: E402

pkg_parent = BASE / "pkg"
pkg_parent.mkdir()
os.symlink(ROOT / "plugin", pkg_parent / "commodity_trading")
sys.path.insert(0, str(pkg_parent))
ct = importlib.import_module("commodity_trading")

STEP = 0


def run(label: str, fn, *args, expect_ok: bool | None = None) -> dict:
    global STEP
    STEP += 1
    try:
        raw = fn(*args) if args else fn({})
        out = json.loads(raw) if isinstance(raw, str) else raw
    except Exception as exc:  # a crash is a finding, not a stack trace to swallow
        out = {"ok": False, "crash": f"{type(exc).__name__}: {exc}"}
    status = "crash" if "crash" in out else ("ok" if out.get("ok") else "refused")
    print(f"\n[{STEP:02d}] {label}: {status}")
    print("     " + json.dumps(out, default=str)[:900])
    if expect_ok is True and not out.get("ok"):
        print("     !! EXPECTED OK")
    if expect_ok is False and out.get("ok"):
        print("     !! EXPECTED REFUSAL")
    return out


def main() -> int:
    mt5_bridge.connect()
    server = mt5_bridge.make_server("127.0.0.1", 0, "e2e-token")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ["CT_BRIDGE_URL"] = f"http://127.0.0.1:{server.server_address[1]}"

    print("=" * 78)
    print("E2E: plugin -> policy -> bridge -> MT5 shim")
    print("=" * 78)

    run("health", ct.ct_health, expect_ok=True)
    run("limits before configuration (must refuse everything)", ct.ct_limits, expect_ok=True)
    run("order with unset limits (must refuse)", ct.ct_order,
        {"symbol": "XAUUSD", "side": "buy", "stop": 3980}, expect_ok=False)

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
    Path(os.environ["CT_DATA_DIR"], "limits.json").write_text(json.dumps(limits))

    run("limits after configuration", ct.ct_limits, expect_ok=True)
    run("account", ct.ct_account, expect_ok=True)
    run("symbol", ct.ct_symbol, {"symbol": "XAUUSD"}, expect_ok=True)
    run("quote", ct.ct_quote, {"symbol": "XAUUSD"}, expect_ok=True)
    fill = run("order within limits (must fill)", ct.ct_order,
               {"symbol": "XAUUSD", "side": "buy", "stop": 3980}, expect_ok=True)
    run("positions after fill", ct.ct_positions, expect_ok=True)
    run("second order same symbol (must refuse)", ct.ct_order,
        {"symbol": "XAUUSD", "side": "buy", "stop": 3980}, expect_ok=False)
    run("trade log + chain", ct.ct_log, {"limit": 10}, expect_ok=True)

    ticket = (fill.get("fill") or {}).get("ticket")
    if ticket:
        run("close position", ct.ct_close, {"ticket": ticket}, expect_ok=True)
    run("positions after close", ct.ct_positions, expect_ok=True)

    tight = dict(limits, approval_pct_of_equity="5")
    Path(os.environ["CT_DATA_DIR"], "limits.json").write_text(json.dumps(tight))
    run("order above approval line (must refuse)", ct.ct_order,
        {"symbol": "XAUUSD", "side": "buy", "stop": 3980}, expect_ok=False)
    Path(os.environ["CT_DATA_DIR"], "limits.json").write_text(json.dumps(limits))

    run("halt", ct.ct_halt, {"reason": "e2e"}, expect_ok=True)
    run("order while halted (must refuse)", ct.ct_order,
        {"symbol": "XAUUSD", "side": "buy", "stop": 3980}, expect_ok=False)
    run("resume", ct.ct_resume, expect_ok=True)
    run("order after resume (must fill)", ct.ct_order,
        {"symbol": "XAUUSD", "side": "buy", "stop": 3980}, expect_ok=True)
    run("final log + chain", ct.ct_log, {"limit": 30}, expect_ok=True)

    # hook-level view: what the pre_tool_call gate does with the same call
    veto = ct.on_pre_tool_call("ct_order", {"symbol": "XAUUSD", "side": "buy", "stop": 3980})
    print(f"\n[hook] pre_tool_call on a duplicate entry: {json.dumps(veto, default=str)[:300]}")

    server.shutdown()
    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
