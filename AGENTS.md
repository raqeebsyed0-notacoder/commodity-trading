# AGENTS.md — rules for any agent working in this repository

This is a trading system that can spend real money. Treat every change as if it will run unattended
against a live account, because it eventually will.

## Hard invariants (a change that breaks one is rejected, not discussed)

1. **No order path bypasses the gate.** Every `order_send` reaches the bridge only through
   `policy.evaluate()` returning `allow`. The `pre_tool_call` hook and the tool handler must call the
   *same* decision function; never fork it.
2. **Fail closed.** An unset limit, unreadable account field, missing symbol spec, or bridge error
   blocks. "Could not evaluate" is a block — including inside the hook that enforces it.
3. **The model never sizes the trade.** Size is computed from equity, `risk_per_trade_pct`, the stop
   distance and the broker's tick value. A caller-supplied `volume` that disagrees is refused.
4. **A stop loss is mandatory at two layers** — policy, and the bridge before `order_send`.
5. **Every decision is recorded before the order is sent**, including refusals. A veto row is written
   at the point of refusal; `trade_log()` passes unknown kinds through instead of filtering them.
6. **No secrets in this repo, and none in chat.** The bridge token lives in `.env` on the operator's
   machine; broker credentials never leave the Windows host.
7. **`spike/` and `plugin/` vendor the same core.** Either keep them byte-identical (there is a hash
   test) or remove the duplicate — never patch one copy.
8. **Demo before real money.** Nothing here promotes itself to a live account; that is an operator
   ruling, not a config flag a test can flip.

## Commands

```bash
python3 -m unittest discover -s spike -p 'test_*.py'   # policy, sizing, ledger chain
(cd bridge && python3 -m unittest test_bridge)         # bridge contract against the MT5 shim
python3 -m unittest test_plugin                        # hook, tools, veto logging
python3 -m unittest test_dashboard                     # dashboard backend
node scripts/desktop_smoke.mjs                         # desktop pane registration + render
PYTHONPATH=bridge:bridge/shim python3 e2e_run.py       # 19-step end-to-end run
hermes plugins validate plugin && hermes plugins doctor plugin
```

A change is done when the suites above pass **and** the e2e run still shows 19 steps with no
`!! EXPECTED` lines.

## Layout

| Path | Owns |
|---|---|
| `spike/policy.py` | sizing and every limit; pure functions, no network |
| `spike/ledger.py` | hash-chained SQLite; tamper detection |
| `bridge/mt5_bridge.py` | the only component that talks to MT5 |
| `plugin/__init__.py` | 11 tools + the `pre_tool_call` gate |
| `plugin/dashboard/` | dashboard tab (manifest, bundle, FastAPI backend) |
| `plugin/desktop/` | desktop pane + status-bar chip |
| `agents/` | the five seats: SOULs and their handoff contract |
| `docs/` | brief, plan, model research, discovery validation |

## Desk protocol (what the agents are for)

A session runs: orchestrator opens → macro seat (regime, events) → quant seat (levels, base rate,
costs) → skeptic (steel­man, attacks) → risk seat (worst case, exposure, approve/reduce/refuse) →
orchestrator assembles one thesis card → gate → execution or stand-down → ledger → post-session
review. A seat that returns `no_view`, `no_setup` or `kill` ends the session; nothing escalates past
the gate on a majority vote, because the gate is arithmetic and the votes are not.

## Models

Portal Super account. `deepseek/deepseek-v4.1-flash` for the daily research loop,
`z-ai/glm-5.3-flash` for a second opinion/chart read, `anthropic/claude-sonnet-5.5` for authoring
agents, skills and hard failure analysis. Opus/Fable only after a repeated failure Sonnet cannot
close.

## Writing code here

- Prefer boring, explicit code. No new dependency for something stdlib does.
- Keep `policy.py` free of I/O so it can be read and tested in one sitting.
- Every new limit or refusal branch needs a test that proves it blocks.
- If you add a ledger kind, add it to the dashboard and pane rendering in the same change.
