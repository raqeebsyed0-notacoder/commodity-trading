"""Deterministic order policy for the commodity trading plugin.

Every check here runs before an order reaches the bridge. The policy fails closed:
an unset limit, a missing symbol spec, or anything unreadable blocks the order.

Nothing in this module calls a model, a network, or the broker.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_DOWN
from typing import Optional

ZERO = Decimal("0")


@dataclass(frozen=True)
class SymbolInfo:
    """Contract spec as reported by the broker's symbol_info."""

    name: str
    contract_size: Decimal   # units per lot (XAUUSD: 100 oz)
    tick_size: Decimal       # price increment
    tick_value: Decimal      # account currency per tick, per lot
    min_lot: Decimal
    lot_step: Decimal
    max_lot: Decimal


@dataclass(frozen=True)
class Limits:
    """Operator-owned. The agent can read these; it can never raise them."""

    risk_per_trade_pct: Optional[Decimal]
    approval_pct_of_equity: Optional[Decimal]
    daily_loss_pct: Optional[Decimal]
    max_drawdown_pct: Optional[Decimal]
    max_notional_sar: Optional[Decimal]
    max_exposure_sar: Optional[Decimal]
    min_equity_sar: Optional[Decimal]
    max_positions: Optional[int]
    cooldown_minutes: Optional[int]
    account_ccy_to_sar: Optional[Decimal]

    def unset(self) -> list[str]:
        names = (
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
        return [n for n in names if getattr(self, n) is None]


@dataclass(frozen=True)
class AccountState:
    equity: Decimal
    day_start_equity: Decimal
    peak_equity: Decimal
    open_positions: int
    open_symbols: frozenset[str]
    open_exposure_sar: Decimal
    last_loss_at: Optional[datetime]
    halted: bool
    now: datetime


@dataclass(frozen=True)
class OrderRequest:
    symbol: str
    side: str                      # "buy" | "sell"
    entry: Decimal
    stop: Optional[Decimal]
    requested_lots: Optional[Decimal] = None


@dataclass(frozen=True)
class Decision:
    action: str                    # allow | require_approval | block
    reason: str
    lots: Optional[Decimal] = None
    notional_sar: Optional[Decimal] = None
    risk_amount: Optional[Decimal] = None


def _block(reason: str, **kw) -> Decision:
    return Decision(action="block", reason=reason, **kw)


def size_position(
    equity: Decimal, limits: Limits, spec: SymbolInfo, entry: Decimal, stop: Decimal
) -> Decimal:
    """Lots such that a stop-out costs risk_per_trade_pct of equity, floored to lot_step."""
    risk_amount = equity * limits.risk_per_trade_pct / Decimal(100)  # type: ignore[operator]
    ticks = abs(entry - stop) / spec.tick_size
    loss_per_lot = ticks * spec.tick_value
    raw = risk_amount / loss_per_lot
    steps = (raw / spec.lot_step).to_integral_value(rounding=ROUND_DOWN)
    lots = steps * spec.lot_step
    return min(lots, spec.max_lot)


def evaluate(
    order: OrderRequest,
    account: AccountState,
    limits: Limits,
    spec: Optional[SymbolInfo],
) -> Decision:
    # 1. Fail closed on configuration.
    missing = limits.unset()
    if missing:
        return _block(f"unset limits: {', '.join(missing)}")

    # 2. Halt beats everything.
    if account.halted:
        return _block("halted by operator")

    # 3. Need a contract spec to size anything.
    if spec is None or spec.name != order.symbol:
        return _block(f"no symbol spec for {order.symbol}")

    if order.side not in ("buy", "sell"):
        return _block(f"bad side: {order.side}")
    if order.entry <= ZERO:
        return _block("entry price not positive")
    if order.stop is None:
        return _block("no stop price; refusing unstopped risk")
    if order.side == "buy" and order.stop >= order.entry:
        return _block("buy stop must sit below entry")
    if order.side == "sell" and order.stop <= order.entry:
        return _block("sell stop must sit above entry")

    # 4. Equity guards, measured against broker-reported numbers.
    day_start = account.day_start_equity or account.equity
    if day_start > ZERO:
        day_loss_pct = (day_start - account.equity) / day_start * Decimal(100)
        if day_loss_pct >= limits.daily_loss_pct:  # type: ignore[operator]
            return _block(f"daily loss {day_loss_pct:.2f}% at the {limits.daily_loss_pct}% limit")

    if account.peak_equity > ZERO:
        dd_pct = (account.peak_equity - account.equity) / account.peak_equity * Decimal(100)
        if dd_pct >= limits.max_drawdown_pct:  # type: ignore[operator]
            return _block(f"drawdown {dd_pct:.2f}% at the {limits.max_drawdown_pct}% limit")

    equity_sar = account.equity * limits.account_ccy_to_sar  # type: ignore[operator]
    if equity_sar < limits.min_equity_sar:  # type: ignore[operator]
        return _block(f"equity {equity_sar:.0f} SAR below the {limits.min_equity_sar} SAR floor")

    # 5. Position and cooldown guards.
    if account.open_positions >= limits.max_positions:  # type: ignore[operator]
        return _block(f"{account.open_positions} open positions at the {limits.max_positions} cap")
    if order.symbol in account.open_symbols:
        return _block(f"already holding {order.symbol}; one position per symbol")
    if account.last_loss_at is not None and limits.cooldown_minutes:  # type: ignore[operator]
        until = account.last_loss_at + timedelta(minutes=int(limits.cooldown_minutes))
        if account.now < until:
            return _block(f"cooldown after loss until {until.isoformat(timespec='minutes')}")

    # 6. Sizing.
    lots = size_position(account.equity, limits, spec, order.entry, order.stop)
    if lots < spec.min_lot:
        return _block(f"size {lots} below broker minimum {spec.min_lot}")
    if order.requested_lots is not None and order.requested_lots != lots:
        return _block(
            f"requested {order.requested_lots} lots but policy sizes {lots}; agent cannot resize"
        )

    notional_ccy = lots * spec.contract_size * order.entry
    notional_sar = notional_ccy * limits.account_ccy_to_sar  # type: ignore[operator]

    # 7. Hard SAR ceilings.
    if notional_sar > limits.max_notional_sar:  # type: ignore[operator]
        return _block(
            f"notional {notional_sar:.0f} SAR over the {limits.max_notional_sar} SAR per-order ceiling"
        )
    if account.open_exposure_sar + notional_sar > limits.max_exposure_sar:  # type: ignore[operator]
        return _block(
            f"exposure would reach {account.open_exposure_sar + notional_sar:.0f} SAR "
            f"over the {limits.max_exposure_sar} SAR total ceiling"
        )

    risk_amount = abs(order.entry - order.stop) / spec.tick_size * spec.tick_value * lots

    # 8. Approval threshold, in SAR, on live equity.
    approval_line = equity_sar * limits.approval_pct_of_equity / Decimal(100)  # type: ignore[operator]
    if notional_sar > approval_line:
        return Decision(
            action="require_approval",
            reason=(
                f"notional {notional_sar:.0f} SAR over the {approval_line:.0f} SAR approval line"
            ),
            lots=lots,
            notional_sar=notional_sar,
            risk_amount=risk_amount,
        )

    return Decision(
        action="allow",
        reason="within every limit",
        lots=lots,
        notional_sar=notional_sar,
        risk_amount=risk_amount,
    )
