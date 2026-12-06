"""commodity-trading — governed MT5 order path for Hermes.

The model may propose a trade. This plugin is what decides whether it exists: every
``ct_order`` passes through :mod:`policy` (sizing from the broker's contract spec, daily
loss, drawdown, SAR ceilings, exposure, cooldown, approval line) before it reaches the
bridge. Limits are operator-owned JSON; when any of them is unset, everything blocks.

Configuration
    CT_BRIDGE_URL, CT_BRIDGE_TOKEN  — environment (token in .env, never in config.yaml)
    <plugin data>/limits.json       — operator-owned numbers; copy of limits.example.json
    <plugin data>/state.json        — halted flag
    <plugin data>/ledger.db         — hash-chained trade log
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from .bridge_client import BridgeClient, BridgeError
from .ledger import Ledger
from .policy import AccountState, Decision, Limits, OrderRequest, SymbolInfo, evaluate

logger = logging.getLogger(__name__)

TOOLSET = "commodity_trading"
LIMIT_KEYS = (
    "risk_per_trade_pct",
    "approval_pct_of_equity",
    "daily_loss_pct",
    "max_drawdown_pct",
    "max_notional_sar",
    "max_exposure_sar",
    "min_equity_sar",
    "max_positions",
    "cooldown_minutes",
    "account_ccy_to_sar",
)


# --------------------------------------------------------------------------- storage


def _data_dir() -> Path:
    override = os.environ.get("CT_DATA_DIR")
    if override:
        path = Path(override)
        path.mkdir(parents=True, exist_ok=True)
        return path
    try:
        from plugins.plugin_storage import plugin_data_dir  # type: ignore

        return plugin_data_dir("commodity-trading")
    except Exception:
        home = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
        path = home / "plugin-data" / "commodity-trading"
        path.mkdir(parents=True, exist_ok=True)
        return path


def _limits_path() -> Path:
    return _data_dir() / "limits.json"


def _state_path() -> Path:
    return _data_dir() / "state.json"


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        logger.warning("commodity-trading: unreadable %s", path)
        return {}


def load_limits() -> tuple[Limits, list[str]]:
    raw = _read_json(_limits_path())

    def dec(key: str) -> Decimal | None:
        value = raw.get(key)
        return None if value in (None, "") else Decimal(str(value))

    limits = Limits(
        risk_per_trade_pct=dec("risk_per_trade_pct"),
        approval_pct_of_equity=dec("approval_pct_of_equity"),
        daily_loss_pct=dec("daily_loss_pct"),
        max_drawdown_pct=dec("max_drawdown_pct"),
        max_notional_sar=dec("max_notional_sar"),
        max_exposure_sar=dec("max_exposure_sar"),
        min_equity_sar=dec("min_equity_sar"),
        max_positions=raw.get("max_positions"),
        cooldown_minutes=raw.get("cooldown_minutes"),
        account_ccy_to_sar=dec("account_ccy_to_sar"),
    )
    return limits, limits.unset()


def load_state() -> dict:
    return {"halted": False, "reason": "", **_read_json(_state_path())}


def save_state(state: dict) -> None:
    _state_path().write_text(json.dumps(state, indent=2))


def client() -> BridgeClient:
    url = os.environ.get("CT_BRIDGE_URL", "")
    token = os.environ.get("CT_BRIDGE_TOKEN", "")
    if not url or not token:
        raise RuntimeError("CT_BRIDGE_URL and CT_BRIDGE_TOKEN must be set")
    return BridgeClient(url, token)


def ledger() -> Ledger:
    return Ledger(_data_dir() / "ledger.db")


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


# --------------------------------------------------------------------------- state assembly


def _spec(raw: dict) -> SymbolInfo:
    return SymbolInfo(
        name=raw["name"],
        contract_size=_dec(raw["contract_size"]),
        tick_size=_dec(raw["tick_size"]),
        tick_value=_dec(raw["tick_value"]),
        min_lot=_dec(raw["min_lot"]),
        lot_step=_dec(raw["lot_step"]),
        max_lot=_dec(raw["max_lot"]),
    )


def build_account(bridge: BridgeClient, limits: Limits) -> AccountState:
    acct = bridge.account()
    positions = bridge.positions()
    fx = limits.account_ccy_to_sar or Decimal(0)
    exposure = sum(
        (
            _dec(p["volume"]) * _dec(p["price_open"]) * Decimal(100)  # gold contract size
            for p in positions
        ),
        Decimal(0),
    ) * fx
    state = load_state()
    return AccountState(
        equity=_dec(acct["equity"]),
        day_start_equity=_dec(acct["day_start_equity"]),
        peak_equity=_dec(acct["peak_equity"]),
        open_positions=len(positions),
        open_symbols=frozenset(p["symbol"] for p in positions),
        open_exposure_sar=exposure,
        last_loss_at=None,
        halted=bool(state.get("halted")),
        now=datetime.now(timezone.utc),
    )


def decide(args: dict[str, Any]) -> tuple[Decision, AccountState, dict]:
    """Shared by the hook and the ct_order handler, so both agree."""
    limits, missing = load_limits()
    bridge = client()
    account = build_account(bridge, limits)
    symbol = str(args.get("symbol", "")).upper()
    spec_raw = bridge.symbol(symbol)
    quote = bridge.quote(symbol)
    entry = _dec(args.get("entry") or quote["ask"])
    stop = args.get("stop") or args.get("sl")
    requested = args.get("volume")
    decision = evaluate(
        OrderRequest(
            symbol=symbol,
            side=str(args.get("side", "")).lower(),
            entry=entry,
            stop=_dec(stop) if stop not in (None, "") else None,
            requested_lots=_dec(requested) if requested not in (None, "") else None,
        ),
        account,
        limits,
        _spec(spec_raw),
    )
    if missing:
        decision = Decision(
            action="block",
            reason=f"unset limits: {', '.join(missing)} (edit {_limits_path()})",
            lots=decision.lots,
            notional_sar=decision.notional_sar,
            risk_amount=decision.risk_amount,
        )
    return decision, account, quote


# --------------------------------------------------------------------------- tools


def _ok(**kw: Any) -> str:
    return json.dumps({"ok": True, **kw}, default=str)


def _err(message: str) -> str:
    return json.dumps({"ok": False, "error": message})


def ct_health(args: dict, **_kw: Any) -> str:
    try:
        return _ok(bridge=client().health())
    except (BridgeError, RuntimeError) as exc:
        return _err(str(exc))


def ct_account(args: dict, **_kw: Any) -> str:
    limits, missing = load_limits()
    try:
        bridge = client()
        acct = bridge.account()
        positions = bridge.positions()
    except (BridgeError, RuntimeError) as exc:
        return _err(str(exc))
    return _ok(account=acct, open_positions=positions, unset_limits=missing)


def ct_positions(args: dict, **_kw: Any) -> str:
    try:
        return _ok(positions=client().positions())
    except (BridgeError, RuntimeError) as exc:
        return _err(str(exc))


def ct_quote(args: dict, **_kw: Any) -> str:
    try:
        return _ok(quote=client().quote(str(args.get("symbol", "")).upper()))
    except (BridgeError, RuntimeError, KeyError) as exc:
        return _err(str(exc))


def ct_symbol(args: dict, **_kw: Any) -> str:
    try:
        return _ok(symbol=client().symbol(str(args.get("symbol", "")).upper()))
    except (BridgeError, RuntimeError, KeyError) as exc:
        return _err(str(exc))


def ct_limits(args: dict, **_kw: Any) -> str:
    limits, missing = load_limits()
    values = {k: getattr(limits, k) for k in LIMIT_KEYS}
    return _ok(
        limits={k: (str(v) if isinstance(v, Decimal) else v) for k, v in values.items()},
        unset=missing,
        path=str(_limits_path()),
        blocked=bool(missing),
    )


def ct_order(args: dict, **_kw: Any) -> str:
    try:
        decision, account, quote = decide(args)
    except (BridgeError, RuntimeError, KeyError) as exc:
        return _err(str(exc))

    log = ledger()
    log.append(
        "decision",
        {
            "symbol": str(args.get("symbol", "")).upper(),
            "side": str(args.get("side", "")).lower(),
            "action": decision.action,
            "reason": decision.reason,
            "lots": str(decision.lots) if decision.lots is not None else None,
            "notional_sar": str(decision.notional_sar) if decision.notional_sar is not None else None,
            "risk_amount": str(decision.risk_amount) if decision.risk_amount is not None else None,
            "equity": str(account.equity),
            "quote": quote,
            "args": args,
        },
    )

    if decision.action != "allow":
        return json.dumps(
            {
                "ok": False,
                "action": decision.action,
                "reason": decision.reason,
                "lots": str(decision.lots) if decision.lots is not None else None,
            }
        )

    try:
        fill = client().order(
            symbol=str(args.get("symbol", "")).upper(),
            side=str(args.get("side", "")).lower(),
            volume=float(decision.lots),
            sl=float(args.get("stop") or args.get("sl")),
            tp=args.get("take_profit") or args.get("tp"),
            deviation=int(args.get("deviation") or 20),
            magic=770001,
            comment="hermes-ct",
        )
    except BridgeError as exc:
        log.append("error", {"stage": "order_send", "error": str(exc), "args": args})
        return _err(f"bridge rejected: {exc}")

    log.append(
        "fill",
        {
            "symbol": str(args.get("symbol", "")).upper(),
            "ticket": fill.get("ticket"),
            "price": fill.get("price"),
            "quoted": quote.get("ask"),
            "slip": round(float(fill.get("price") or 0) - float(quote.get("ask") or 0), 5),
            "lots": str(decision.lots),
        },
    )
    return _ok(action="filled", fill=fill, lots=str(decision.lots),
               notional_sar=str(decision.notional_sar))


def ct_close(args: dict, **_kw: Any) -> str:
    ticket = int(args.get("ticket") or 0)
    if not ticket:
        return _err("ticket required")
    try:
        result = client().close(ticket)
    except BridgeError as exc:
        return _err(f"bridge rejected: {exc}")
    ledger().append("close", {"ticket": ticket, **result})
    return _ok(close=result)


def ct_halt(args: dict, **_kw: Any) -> str:
    state = {"halted": True, "reason": str(args.get("reason") or "operator halt"),
             "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    save_state(state)
    ledger().append("halt", state)
    return _ok(state=state)


def ct_resume(args: dict, **_kw: Any) -> str:
    state = {"halted": False, "reason": "", "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    save_state(state)
    ledger().append("resume", state)
    return _ok(state=state)


def ct_log(args: dict, **_kw: Any) -> str:
    limit = int(args.get("limit") or 20)
    rows = ledger().trade_log()[-limit:]
    ok, bad = ledger().verify()
    return _ok(entries=rows, chain_ok=ok, first_bad_seq=bad)


# --------------------------------------------------------------------------- hook


def _record_veto(action: str, reason: str, args: dict[str, Any], decision: Any = None) -> None:
    """A refusal is an event. Losing it to a broken audit write must not reopen the gate."""
    try:
        ledger().append(
            "veto",
            {
                "action": action,
                "reason": reason,
                "symbol": str(args.get("symbol", "")).upper(),
                "side": str(args.get("side", "")).lower(),
                "stop": args.get("stop") or args.get("sl"),
                "lots": str(decision.lots) if getattr(decision, "lots", None) is not None else None,
                "args": args,
            },
        )
    except Exception as exc:  # keep blocking; surface the audit failure in the log
        logger.error("commodity-trading: could not record veto: %s", exc)


def on_pre_tool_call(tool_name: str = "", args: dict | None = None, **_kw: Any) -> dict | None:
    """Veto any ct_order the policy does not allow, and record the refusal. Fail closed."""
    if tool_name != "ct_order":
        return None
    args = args or {}
    try:
        decision, _account, _quote = decide(args)
    except Exception as exc:  # a broken bridge must not become an open door
        logger.warning("commodity-trading: policy evaluation failed: %s", exc)
        _record_veto("error", f"policy could not evaluate: {exc}", args)
        return {"action": "block", "message": f"commodity-trading policy could not evaluate: {exc}"}
    if decision.action == "allow":
        return None
    _record_veto(decision.action, decision.reason, args, decision)
    return {
        "action": "block",
        "message": f"commodity-trading blocked the order ({decision.action}): {decision.reason}",
    }


# --------------------------------------------------------------------------- schemas

_SYMBOL = {"type": "string", "description": "Broker symbol, e.g. XAUUSD"}

ORDER_SCHEMA = {
    "name": "ct_order",
    "description": (
        "Place one market order on the user's MT5 account. Size is decided by policy from "
        "risk_per_trade_pct and the stop distance; a volume argument must match it exactly. "
        "Above the equity approval line the order is refused until an approval transport "
        "exists. Never call this to test the connection."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "symbol": _SYMBOL,
            "side": {"type": "string", "enum": ["buy", "sell"]},
            "stop": {"type": "number", "description": "Stop-loss price, mandatory"},
            "entry": {"type": "number", "description": "Reference price; defaults to live ask"},
            "volume": {"type": "number", "description": "Only if it equals the policy size"},
            "take_profit": {"type": "number"},
        },
        "required": ["symbol", "side", "stop"],
    },
}


def register(ctx) -> None:
    tools = [
        (
            "ct_health",
            {"type": "object", "properties": {}},
            ct_health,
            "Is the MT5 bridge reachable and trading allowed?",
        ),
        (
            "ct_account",
            {"type": "object", "properties": {}},
            ct_account,
            "Equity, day-start equity, peak equity, open positions, unset limits.",
        ),
        (
            "ct_positions",
            {"type": "object", "properties": {}},
            ct_positions,
            "Open positions on the MT5 account.",
        ),
        (
            "ct_quote",
            {"type": "object", "properties": {"symbol": _SYMBOL}, "required": ["symbol"]},
            ct_quote,
            "Live bid/ask and spread for a symbol.",
        ),
        (
            "ct_symbol",
            {"type": "object", "properties": {"symbol": _SYMBOL}, "required": ["symbol"]},
            ct_symbol,
            "Contract size, tick size/value, lot bounds, digits for a symbol.",
        ),
        (
            "ct_limits",
            {"type": "object", "properties": {}},
            ct_limits,
            "Show the operator limits and which ones are still unset.",
        ),
        (
            "ct_close",
            {
                "type": "object",
                "properties": {"ticket": {"type": "integer"}},
                "required": ["ticket"],
            },
            ct_close,
            "Close one open position by ticket.",
        ),
        (
            "ct_halt",
            {"type": "object", "properties": {"reason": {"type": "string"}}},
            ct_halt,
            "Halt trading: every subsequent order is blocked until ct_resume.",
        ),
        (
            "ct_resume",
            {"type": "object", "properties": {}},
            ct_resume,
            "Clear a halt (operator action).",
        ),
        (
            "ct_log",
            {"type": "object", "properties": {"limit": {"type": "integer"}}},
            ct_log,
            "Recent trade log with chain verification.",
        ),
    ]
    for name, schema, handler, description in tools:
        ctx.register_tool(
            name=name,
            toolset=TOOLSET,
            schema={
                "name": name,
                "description": description,
                "parameters": schema,
            },
            handler=handler,
            description=description,
            emoji="📈",
        )

    ctx.register_tool(
        name="ct_order",
        toolset=TOOLSET,
        schema=ORDER_SCHEMA,
        handler=ct_order,
        description=ORDER_SCHEMA["description"],
        emoji="📈",
    )

    ctx.register_hook("pre_tool_call", on_pre_tool_call)
    logger.info("commodity-trading: %d tools + pre_tool_call policy hook registered", len(tools) + 1)
