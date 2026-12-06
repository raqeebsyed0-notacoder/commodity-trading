"""Hash-chained SQLite ledger for the commodity trading plugin.

Every decision, order, fill and outcome appends one row. Each row's hash covers the
previous row's hash, so editing history breaks the chain and `verify()` finds the
first broken row. This is the log the Founder reads before real money.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

GENESIS = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    kind       TEXT NOT NULL,
    payload    TEXT NOT NULL,
    prev_hash  TEXT NOT NULL,
    hash       TEXT NOT NULL
);
"""


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _row_hash(prev_hash: str, ts: str, kind: str, payload: str) -> str:
    return hashlib.sha256(f"{prev_hash}|{ts}|{kind}|{payload}".encode("utf-8")).hexdigest()


class Ledger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.execute(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def head_hash(self) -> str:
        row = self._conn.execute("SELECT hash FROM entries ORDER BY seq DESC LIMIT 1").fetchone()
        return row[0] if row else GENESIS

    def append(self, kind: str, payload: dict[str, Any], ts: Optional[str] = None) -> str:
        ts = ts or datetime.now(timezone.utc).isoformat(timespec="seconds")
        body = _canonical(payload)
        prev = self.head_hash()
        digest = _row_hash(prev, ts, kind, body)
        with self._conn:
            self._conn.execute(
                "INSERT INTO entries (ts, kind, payload, prev_hash, hash) VALUES (?,?,?,?,?)",
                (ts, kind, body, prev, digest),
            )
        return digest

    def entries(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT seq, ts, kind, payload, prev_hash, hash FROM entries ORDER BY seq"
        ).fetchall()
        return [
            {"seq": r[0], "ts": r[1], "kind": r[2], "payload": json.loads(r[3]),
             "prev_hash": r[4], "hash": r[5]}
            for r in rows
        ]

    def verify(self) -> tuple[bool, Optional[int]]:
        """Return (ok, first_bad_seq). Recomputes every hash from the stored rows."""
        prev = GENESIS
        for row in self.entries():
            expected = _row_hash(prev, row["ts"], row["kind"], _canonical(row["payload"]))
            if row["prev_hash"] != prev or row["hash"] != expected:
                return False, row["seq"]
            prev = row["hash"]
        return True, None

    def trade_log(self) -> list[dict[str, Any]]:
        """Flat, human-readable rows: the per-trade record the Founder reads.

        Every stored kind appears. Unknown kinds pass through with their own name as the
        event rather than being dropped — a log that silently omits a refusal is worse than
        no log, because it reads as if nothing happened.
        """
        out: list[dict[str, Any]] = []
        opens: dict[str, dict[str, Any]] = {}
        for e in self.entries():
            p = e["payload"]
            if e["kind"] == "fill":
                opens.setdefault(p.get("symbol", "?"), {})["entry_fill"] = p.get("price")
                out.append({**p, "ts": e["ts"], "event": "fill"})
            elif e["kind"] == "close":
                o = opens.pop(p.get("symbol", "?"), {})
                out.append({**p, "ts": e["ts"], "event": "close",
                            "entry_fill": o.get("entry_fill")})
            else:
                out.append({**p, "ts": e["ts"], "event": e["kind"]})
        return out
