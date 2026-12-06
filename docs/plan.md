# Commodity trading plugin — build plan

Clarified brief: `brief.md`. Model choice: `model-research.md` (Portal Super, DeepSeek loop).
Owner: Raqeeb Syed Hussain. Date: 2026-12-06.

## What already runs (verified, Linux)

`spike/` — the deterministic core, 23 tests passing (`python3 -m unittest discover`).

| File | Role | State |
|---|---|---|
| `policy.py` | sizing from broker spec, every limit, fail-closed | 17 tests |
| `ledger.py` | hash-chained SQLite, tamper detection, trade log | 2 tests |
| `bridge_client.py` | bearer-token HTTP client to the Windows bridge | exercised |
| `fake_bridge.py` | same contract as the real bridge, no MT5 attached | exercised |
| `test_e2e.py` | bridge → policy → order → ledger, plus rejection paths | 3 tests |

Measured behaviour on $10,000 equity, 0.5% risk, XAUUSD at 4000: 0.02 lots, 30,000 SAR notional,
$40 at risk. A 20-point stop sizes correctly; a 400-point stop rounds below the broker minimum and
is refused. Editing one ledger row makes `verify()` return `(False, 2)`.

## Bridge contract (the Windows side must implement exactly this)

`GET /health` → `{ok, terminal_connected, trade_allowed}`
`GET /account` → `{equity, balance, currency, day_start_equity, peak_equity, leverage}`
`GET /positions` → `[{ticket, symbol, type, volume, price_open, sl, tp}]`
`GET /symbol/{name}` → `{name, contract_size, tick_size, tick_value, min_lot, lot_step, max_lot, digits}`
`GET /quote/{name}` → `{symbol, bid, ask, spread}`
`POST /order` → `{symbol, side, volume, sl, tp, deviation, magic, comment}` → `{ticket, price, retcode, comment}`
`POST /close` → `{ticket, volume}` → `{ticket, price, retcode, comment}`

Rules: bearer token on every call; binds to the tailnet interface only, never a public port;
`/order` rejects any request without `sl` (retcode 10016); no endpoint accepts a symbol outside
the configured allowlist.

## Debug pass — refusals were invisible in the trade log

Symptom: with the system halted (and again above the approval line), the `pre_tool_call` gate
returned `block` but the trade log stayed empty — 7 vetoes, 0 rows, reproduced deterministically.

Hypotheses: **H1** the hook has no write on its veto path (control flow); **H2** it writes to a
different ledger than the log tool reads (data dir); **H3** `trade_log()` drops kinds it does not
know (read filter); **H4** the append raises and something swallows it.

Discriminating observation: calling the exact write path directly — `append("veto_probe", …)`
returned a digest, and a raw `SELECT` showed the row, while `trade_log()` still returned one row
out of two and `entries()` returned both. Only one `ledger.db` existed.

Root cause: two defects, both demonstrated — **H1** the hook never appended, and **H3**
`trade_log()` had a three-kind whitelist with no default branch, so any other kind vanished. H2
and H4 eliminated. Fix: the hook records a `veto` row for every refusal (including evaluation
errors), and `trade_log()` passes unknown kinds through. Regression tests cover both; the probe
now shows 1 row after the first veto, 7 after seven, chain still verifying.

Second finding from the same run: `spike/` and `plugin/` vendor the same core, so the first fix
landed in one copy only — a hash-equality test now fails when they drift.

## Milestones

- **M0 — done.** Policy, ledger, client, fake bridge, 23 tests.
- **M1 — Windows bridge.** Written (`bridge/mt5_bridge.py`, ~330 lines, stdlib only + MetaTrader5)
  and contract-tested on Linux against a shim: 7 tests cover auth, account, symbol, quote, order
  shaping, mandatory SL, symbol allowlist, volume step, and the close round-trip. Still unproven on
  a real terminal — that is the next thing to run.
- **M2 — plugin shell.** Done. `plugin/` validates (`hermes plugins validate`), passes
  `hermes plugins doctor` (11 tools, 1 hook), and 6 smoke tests drive it end-to-end against the
  fake bridge: veto on unset limits, allow + fill + ledger rows, block above the approval line,
  halt, and non-trading tools untouched.
- **M3 — dashboard tab.** Done. `plugin/dashboard/` ships manifest + React bundle + FastAPI backend;
  discovery lists it at `/commodity-trading`; 3 backend tests cover state, halt/resume and the log.
- **M4 — approval card.** Telegram tap-to-approve above the equity line, so that branch can open.
- **M5 — research stage.** `tradingagents -p --json` with custom `macro`/`quant` commodity agents;
  thesis and sources written to the ledger; the decision layer stays deterministic.
- **M6 — demo soak.** Run, then the Founder reads `ct_log` and decides.

## Open items before M1

1. Demo account number, server name, and the broker's exact symbol strings: **XAUUSD confirmed**
   2026-12-06; oil symbol not confirmed and not required for the first cut.
2. Where the bridge lives (Windows VPS vs the desktop) and how the fleet reaches it
   (Tailscale/WireGuard, no public port).
3. Numeric values for the limits at install: `risk_per_trade_pct`, `approval_pct_of_equity`,
   `daily_loss_pct`, `max_drawdown_pct`, `max_notional_sar`, `max_exposure_sar`, `min_equity_sar`,
   `account_ccy_to_sar`. Until every one is set, the policy blocks every order by design.
