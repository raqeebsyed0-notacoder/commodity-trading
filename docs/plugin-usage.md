# commodity-trading (Hermes plugin)

Governed MT5 order path. The model may propose; this plugin decides whether an order exists.

## Install

```bash
cp -r plugin ~/.hermes/plugins/commodity-trading
hermes plugins enable commodity-trading
```

Environment (`.env`, never `config.yaml`):

```
CT_BRIDGE_URL=http://<windows-host>:8787
CT_BRIDGE_TOKEN=<token generated on the Windows host>
```

Then copy `limits.example.json` to `<plugin data>/limits.json` — run `ct_limits` once and it
prints the exact path. Until every numeric limit is set, **every order blocks by design**.

## Tools

| Tool | Purpose |
|---|---|
| `ct_health` | bridge reachable, terminal connected, trading allowed |
| `ct_account` | equity, day-start, peak, open positions, unset limits |
| `ct_positions` | open positions |
| `ct_quote` / `ct_symbol` | live bid/ask; contract size, tick size/value, lot bounds |
| `ct_limits` | the operator limits and what is still unset |
| `ct_order` | the only write path; gated twice (hook + handler) |
| `ct_close` | close a position by ticket |
| `ct_halt` / `ct_resume` | stop / allow new orders |
| `ct_log` | recent trade log + chain verification |

## Safety model

1. `pre_tool_call` evaluates every `ct_order` and returns `{"action": "block"}` if the policy
   does not return `allow`. A broken bridge blocks, not passes.
2. `ct_order` re-evaluates before sending — defence in depth, not a second opinion.
3. Sizing comes from the broker's contract spec and the stop distance. A `volume` argument that
   disagrees with the computed size is refused; the agent cannot resize.
4. Above the equity approval line the order is **refused**. The approval transport (Telegram
   card) is not built yet, so that branch stays closed rather than self-approving.
5. Every decision, fill, error, halt and resume appends to a hash-chained ledger.

## Not built yet

- Telegram approval card for the above-threshold branch (M3).
- Research stage: TradingAgents thesis written into the ledger (M4).
- Nothing here has run against a real MT5 terminal; the bridge contract is tested against a shim.
