"""Tests for the deterministic core: policy sizing/limits and the hash-chained ledger."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ledger import Ledger
from policy import AccountState, Limits, OrderRequest, SymbolInfo, evaluate, size_position

D = Decimal

GOLD = SymbolInfo(
    name="XAUUSD",
    contract_size=D("100"),
    tick_size=D("0.01"),
    tick_value=D("1.00"),
    min_lot=D("0.01"),
    lot_step=D("0.01"),
    max_lot=D("50"),
)

BASE = dict(
    risk_per_trade_pct=D("0.5"),
    approval_pct_of_equity=D("100"),
    daily_loss_pct=D("3"),
    max_drawdown_pct=D("8"),
    max_notional_sar=D("40000"),
    max_exposure_sar=D("80000"),
    min_equity_sar=D("5000"),
    max_positions=2,
    cooldown_minutes=60,
    account_ccy_to_sar=D("3.75"),
)

NOW = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)


def limits(**over):
    return Limits(**{**BASE, **over})


def account(**over):
    base = dict(
        equity=D("10000"),
        day_start_equity=D("10000"),
        peak_equity=D("10000"),
        open_positions=0,
        open_symbols=frozenset(),
        open_exposure_sar=D("0"),
        last_loss_at=None,
        halted=False,
        now=NOW,
    )
    return AccountState(**{**base, **over})


def order(**over):
    base = dict(symbol="XAUUSD", side="buy", entry=D("4000"), stop=D("3980"), requested_lots=None)
    return OrderRequest(**{**base, **over})


class SizingTest(unittest.TestCase):
    def test_sizes_to_risk_and_floors_to_lot_step(self):
        lots = size_position(D("10000"), limits(), GOLD, D("4000"), D("3980"))
        # 0.5% of 10,000 = $50 risk; 20.00 price move = 2,000 ticks = $2,000/lot -> 0.025 -> 0.02
        self.assertEqual(lots, D("0.02"))

    def test_wider_stop_shrinks_size(self):
        self.assertEqual(size_position(D("10000"), limits(), GOLD, D("4000"), D("3900")), D("0.00"))


class PolicyTest(unittest.TestCase):
    def test_allow_within_every_limit(self):
        d = evaluate(order(), account(), limits(), GOLD)
        self.assertEqual(d.action, "allow", d.reason)
        self.assertEqual(d.lots, D("0.02"))
        self.assertEqual(d.notional_sar, D("30000.00"))

    def test_approval_threshold_triggers_above_pct_of_equity(self):
        d = evaluate(order(), account(), limits(approval_pct_of_equity=D("50")), GOLD)
        self.assertEqual(d.action, "require_approval", d.reason)
        self.assertEqual(d.lots, D("0.02"))

    def test_hard_sar_ceiling_blocks_outright(self):
        d = evaluate(order(), account(), limits(max_notional_sar=D("20000")), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("ceiling", d.reason)

    def test_total_exposure_ceiling_blocks(self):
        d = evaluate(order(), account(open_exposure_sar=D("70000")), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("exposure", d.reason)

    def test_halt_blocks_everything(self):
        d = evaluate(order(), account(halted=True), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("halted", d.reason)

    def test_unset_limit_fails_closed(self):
        d = evaluate(order(), account(), limits(max_notional_sar=None), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("unset limits", d.reason)

    def test_missing_symbol_spec_blocks(self):
        d = evaluate(order(), account(), limits(), None)
        self.assertEqual(d.action, "block")
        self.assertIn("no symbol spec", d.reason)

    def test_stop_on_wrong_side_blocks(self):
        d = evaluate(order(stop=D("4010")), account(), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("below entry", d.reason)

    def test_missing_stop_blocks(self):
        d = evaluate(order(stop=None), account(), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("no stop", d.reason)

    def test_daily_loss_limit_blocks(self):
        d = evaluate(order(), account(equity=D("9600")), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("daily loss", d.reason)

    def test_drawdown_limit_blocks(self):
        d = evaluate(order(), account(equity=D("9000"), day_start_equity=D("9000")), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("drawdown", d.reason)

    def test_min_equity_floor_blocks(self):
        d = evaluate(
            order(),
            account(equity=D("1000"), day_start_equity=D("1000"), peak_equity=D("1000")),
            limits(),
            GOLD,
        )
        self.assertEqual(d.action, "block")
        self.assertIn("SAR floor", d.reason)

    def test_one_position_per_symbol(self):
        d = evaluate(order(), account(open_symbols=frozenset({"XAUUSD"})), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("one position per symbol", d.reason)

    def test_cooldown_after_loss(self):
        d = evaluate(
            order(), account(last_loss_at=NOW - timedelta(minutes=10)), limits(), GOLD
        )
        self.assertEqual(d.action, "block")
        self.assertIn("cooldown", d.reason)

    def test_minimum_lot_blocks_when_sizing_rounds_to_zero(self):
        d = evaluate(order(stop=D("3600")), account(), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("below broker minimum", d.reason)

    def test_agent_cannot_resize(self):
        d = evaluate(order(requested_lots=D("1")), account(), limits(), GOLD)
        self.assertEqual(d.action, "block")
        self.assertIn("cannot resize", d.reason)


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name) / "ledger.db")

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def test_chain_verifies_and_detects_tampering(self):
        self.ledger.append("decision", {"symbol": "XAUUSD", "action": "allow", "lots": "0.02"})
        self.ledger.append("fill", {"symbol": "XAUUSD", "price": "4000.12", "slip": "0.12"})
        self.ledger.append("close", {"symbol": "XAUUSD", "price": "4020.00", "pnl": "39.60"})
        ok, bad = self.ledger.verify()
        self.assertTrue(ok, bad)

        # Tamper with the middle row the way a bad actor would: edit the stored payload.
        with self.ledger._conn:
            self.ledger._conn.execute(
                "UPDATE entries SET payload = ? WHERE seq = 2",
                ('{"slip":"0.00","symbol":"XAUUSD","price":"4000.12"}',),
            )
        ok, bad = self.ledger.verify()
        self.assertFalse(ok)
        self.assertEqual(bad, 2)

    def test_unknown_kinds_still_appear_in_the_trade_log(self):
        self.ledger.append("decision", {"symbol": "XAUUSD", "action": "allow"})
        self.ledger.append("veto", {"symbol": "XAUUSD", "action": "block", "reason": "halted"})
        log = self.ledger.trade_log()
        self.assertEqual([r["event"] for r in log], ["decision", "veto"])
        self.assertEqual(log[1]["reason"], "halted")

    def test_trade_log_flattens_events(self):
        self.ledger.append("decision", {"symbol": "XAUUSD", "action": "allow", "lots": "0.02"})
        self.ledger.append("fill", {"symbol": "XAUUSD", "price": "4000.12"})
        self.ledger.append("close", {"symbol": "XAUUSD", "price": "4020.00", "pnl": "39.60"})
        log = self.ledger.trade_log()
        self.assertEqual([r["event"] for r in log], ["decision", "fill", "close"])
        self.assertEqual(log[2]["entry_fill"], "4000.12")


if __name__ == "__main__":
    unittest.main(verbosity=2)
