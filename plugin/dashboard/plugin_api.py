"""Dashboard backend for the commodity-trading plugin, mounted at /api/plugins/commodity-trading/.

Reads through the same core the Hermes plugin uses: the bridge client for live state, the
hash-chained ledger for history. Read-only except halt/resume, which the operator owns.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

router = APIRouter()

HERE = Path(__file__).resolve().parent          # <plugin>/dashboard
CORE = HERE.parent                              # <plugin>, where policy/ledger/bridge_client live


def _load(name: str):
    path = CORE / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"ct_dash_{name}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(module)
    return module


def data_dir() -> Path:
    override = os.environ.get("CT_DATA_DIR")
    if override:
        return Path(override)
    try:
        from plugins.plugin_storage import plugin_data_dir  # type: ignore

        return plugin_data_dir("commodity-trading")
    except Exception:
        return Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")) / "plugin-data" / "commodity-trading"


def read_json(name: str) -> dict:
    path = data_dir() / name
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def limits_view() -> dict[str, Any]:
    raw = read_json("limits.json")
    keys = (
        "risk_per_trade_pct", "approval_pct_of_equity", "daily_loss_pct", "max_drawdown_pct",
        "max_notional_sar", "max_exposure_sar", "min_equity_sar", "max_positions",
        "cooldown_minutes", "account_ccy_to_sar",
    )
    unset = [k for k in keys if raw.get(k) in (None, "")]
    return {"values": {k: raw.get(k) for k in keys}, "unset": unset, "configured": not unset}


@router.get("/state")
def state() -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": True,
        "halted": bool(read_json("state.json").get("halted")),
        "halt_reason": read_json("state.json").get("reason", ""),
        "limits": limits_view(),
        "data_dir": str(data_dir()),
        "bridge": None,
        "positions": [],
        "account": None,
        "error": None,
    }

    url = os.environ.get("CT_BRIDGE_URL", "")
    token = os.environ.get("CT_BRIDGE_TOKEN", "")
    if url and token:
        try:
            client = _load("bridge_client").BridgeClient(url, token)
            out["account"] = client.account()
            out["positions"] = client.positions()
            out["bridge"] = client.health()
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
    else:
        out["error"] = "CT_BRIDGE_URL / CT_BRIDGE_TOKEN not set on the dashboard process"

    try:
        ledger = _load("ledger").Ledger(data_dir() / "ledger.db")
        ok, bad = ledger.verify()
        out["chain_ok"] = ok
        out["first_bad_seq"] = bad
        out["entries"] = len(ledger.entries())
        ledger.close()
    except Exception as exc:
        out["chain_ok"] = None
        out["chain_error"] = f"{type(exc).__name__}: {exc}"
    return out


@router.get("/log")
def log(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    ledger = _load("ledger").Ledger(data_dir() / "ledger.db")
    try:
        ok, bad = ledger.verify()
        return {"ok": True, "chain_ok": ok, "first_bad_seq": bad, "entries": ledger.trade_log()[-limit:]}
    finally:
        ledger.close()


class HaltBody(BaseModel):
    reason: str = "operator halt from dashboard"


@router.post("/halt")
def halt(body: HaltBody) -> dict[str, Any]:
    path = data_dir() / "state.json"
    state_doc = {"halted": True, "reason": body.reason}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state_doc, indent=2))
    try:
        ledger = _load("ledger").Ledger(data_dir() / "ledger.db")
        ledger.append("halt", {**state_doc, "source": "dashboard"})
        ledger.close()
    except Exception:
        pass  # the state file is the authority; a ledger write failure must not un-halt
    return {"ok": True, "state": state_doc}


@router.post("/resume")
def resume() -> dict[str, Any]:
    path = data_dir() / "state.json"
    state_doc = {"halted": False, "reason": ""}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state_doc, indent=2))
    try:
        ledger = _load("ledger").Ledger(data_dir() / "ledger.db")
        ledger.append("resume", {**state_doc, "source": "dashboard"})
        ledger.close()
    except Exception:
        pass
    return {"ok": True, "state": state_doc}
