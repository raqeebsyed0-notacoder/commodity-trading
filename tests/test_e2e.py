"""End-to-end path: bridge -> policy -> order -> ledger, against the fake bridge."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fake_bridge
from bridge_client import BridgeClient, BridgeError
from ledger import Ledger
from policy import AccountState, Limits, OrderRequest, SymbolInfo, evaluate


def spec_from_bridge(raw: dict) -> SymbolInfo:
    return SymbolInfo(
        name=raw["name"],
        contract_size=Decimal(str(raw["contract_size"])),
        tick_size=Decimal(str(raw["tick_size"])),
        tick_value=Decimal(str(raw["tick_value"])),
        min_lot=Decimal(str(raw["min_lot"])),
        lot_step=Decimal(str(raw["lot_step"])),
        max_lot=Decimal(str(raw["max_lot"])),
    )


class EndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, _, cls.state = fake_bridge.serve(port=0)
        cls.port = cls.server.server_address[1]
        cls.client = BridgeClient(f"http://127.0.0.1:{cls.port}", fake_bridge.TOKEN)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_full_order_path_and_ledger(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ledger = Ledger(Path(tmp.name) / "ledger.db")
        self.addCleanup(ledger.close)

        acct = self.client.account()
        spec = spec_from_bridge(self.client.symbol("XAUUSD"))
        quote = self.client.quote("XAUUSD")

        limits = Limits(
            risk_per_trade_pct=Decimal("0.5"),
            approval_pct_of_equity=Decimal("100"),
            daily_loss_pct=Decimal("3"),
            max_drawdown_pct=Decimal("8"),
            max_notional_sar=Decimal("40000"),
            max_exposure_sar=Decimal("80000"),
            min_equity_sar=Decimal("5000"),
            max_positions=2,
            cooldown_minutes=60,
            account_ccy_to_sar=Decimal("3.75"),
        )
        account = AccountState(
            equity=Decimal(str(acct["equity"])),
            day_start_equity=Decimal(str(acct["day_start_equity"])),
            peak_equity=Decimal(str(acct["peak_equity"])),
            open_positions=len(self.client.positions()),
            open_symbols=frozenset(p["symbol"] for p in self.client.positions()),
            open_exposure_sar=Decimal("0"),
            last_loss_at=None,
            halted=False,
            now=datetime.now(timezone.utc),
        )

        entry = Decimal(str(quote["ask"]))
        stop = (entry - Decimal("20")).quantize(Decimal("0.01"))
        decision = evaluate(OrderRequest("XAUUSD", "buy", entry, stop), account, limits, spec)
        self.assertEqual(decision.action, "allow", decision.reason)
        ledger.append("decision", {
            "symbol": "XAUUSD", "side": "buy", "action": decision.action,
            "lots": str(decision.lots), "notional_sar": str(decision.notional_sar),
            "reason": decision.reason, "quote": quote,
        })

        fill = self.client.order(
            symbol="XAUUSD", side="buy", volume=float(decision.lots),
            sl=float(stop), tp=None, deviation=20, magic=770001, comment="ct-spike",
        )
        self.assertEqual(fill["retcode"], 10009)
        ledger.append("fill", {
            "symbol": "XAUUSD", "ticket": fill["ticket"], "price": fill["price"],
            "quoted": quote["ask"], "slip": round(fill["price"] - quote["ask"], 5),
        })

        positions = self.client.positions()
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0]["sl"], float(stop))

        # A second buy on the same symbol must be refused by policy, not by the broker.
        acct2 = account.__class__(
            **{**account.__dict__, "open_positions": 1, "open_symbols": frozenset({"XAUUSD"})}
        )
        again = evaluate(OrderRequest("XAUUSD", "buy", entry, stop), acct2, limits, spec)
        self.assertEqual(again.action, "block")

        ok, bad = ledger.verify()
        self.assertTrue(ok, bad)
        kinds = [e["kind"] for e in ledger.entries()]
        self.assertEqual(kinds, ["decision", "fill"])

    def test_bad_token_is_rejected(self):
        bad = BridgeClient(f"http://127.0.0.1:{self.port}", "wrong")
        with self.assertRaises(BridgeError):
            bad.account()

    def test_order_without_stop_is_rejected_by_bridge(self):
        with self.assertRaises(BridgeError):
            self.client.order(symbol="XAUUSD", side="buy", volume=0.01, sl=None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
