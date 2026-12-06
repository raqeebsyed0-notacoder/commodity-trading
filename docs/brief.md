# Commodity Trading Plugin — Clarified Brief

Owner: Raqeeb Syed Hussain (Founder, Euphoria)
Status: **clarified** (interview closed, Round 5) — 2026-12-05
Interview record: rounds 1–5, all three clarity dimensions resolved.

## Goal

A Hermes plugin that researches, decides and executes **gold and oil CFD trades on the Founder's
own MT5 broker**, with a policy gate no model can bypass, a complete per-trade ledger, and demo
trading as the only door to real money.

## The pipeline (one plugin, five stages — not five agents)

1. **Data** — MT5 bridge on the Windows host: ticks, bars, symbol specs, spread for `XAUUSD` and the
   broker's Brent/WTI symbols. Optional macro context from `market-search` (CFTC positioning,
   futures curves, FRED) and `fxmacrodata` (commodities, official-source releases).
2. **Research** — TradingAgents CLI (`tradingagents -p "…" --json`), Apache-2.0, run on DeepSeek via
   our provider. Custom `macro` + `quant` agents and a commodity skill written as Markdown, because
   the stock agents are US-equity shaped. Output: a thesis with numbered sources, no orders.
3. **Decision** — deterministic rules, not prose: entry conditions, session windows, spread filter,
   max concurrent positions, cooldown after a loss. The model proposes; the rules confirm.
4. **Policy gate** — seatbelt/trade-preflight pattern as a `pre_tool_call` hook: symbol allowlist,
   notional cap, daily-loss kill switch, per-entry **approval threshold**, global halt.
5. **Execution + ledger** — Hermes plugin → authenticated bridge → MT5 Python API `order_send`
   with SL/TP, magic number and deviation. Every decision, order, fill, slippage and outcome goes
   to a hash-chained SQLite ledger, exportable as the trade log the Founder reads.

Ops: cron for session windows, Telegram cards for approvals and fills, a one-word halt.

## Non-goals

- No crypto venue, DEX, or prediction markets.
- No custody of funds or keys by the agent; MT5 credentials live on the Windows host only.
- No NautilusTrader (no MT5 adapter), no OpenBB/FinRobot/AI-Hedge-Fund stack, no five-agent
  orchestration — three research brains add redundancy, not edge.
- No CME/exchange futures, contract metadata, roll or margin logic — CFDs have none.
- No autonomous entries above the approval threshold, ever.

## Constraints (accepted)

- Venue is MT5/CFD, so the execution leg is a custom bridge; the Windows host is part of the system.
- The `MetaTrader5` Python package is Windows-only. Wine/Omarchy rejected for the runtime.
- The plugin holds only a bridge token; broker credentials never leave the Windows host.
- Demo account first; real money only after the Founder's own read of the trade log.

## Acceptance criteria

1. A demo-account test order travels plugin → bridge → MT5, fills with SL/TP, and appears in the ledger
   within one poll interval.
2. An order **above** the threshold produces a Telegram card and does not fire without a tap; a
   decline leaves no order.
3. An order **below** the threshold fires and is logged without a tap.
4. Halt stops new orders and (optionally) flattens, within one poll interval; the ledger shows why.
5. Every trade row carries: signal inputs, one-line reason, quote at decision time, fill price,
   slippage, outcome.
6. Replay over recorded data reproduces the same decisions — the rules are deterministic.
7. A rejected/failed order (bad volume, market closed, no connection) surfaces as an error card,
   never a silent drop.

## Risk model (shape approved; numeric values set at install, hook fails closed while unset)

- **Sizing**: `risk_per_trade_pct` of equity to the stop, lots derived from the broker's symbol
  spec (tick value, stop distance, contract size) — never a lot count picked by a model.
- **Approval**: an entry whose notional exceeds `approval_pct_of_equity` of live equity produces a
  Telegram card and waits for a tap; below it, the entry fires and is logged.
- **Daily kill**: equity down `daily_loss_pct` on the day → no new entries until the next session.
- **Concurrency**: max N open positions, one per symbol, no averaging down, no re-entry cooldown
  shorter than `cooldown_minutes` after a loss.
- **Hard SAR ceiling (emergency, config-only, agent cannot raise it)**: `max_notional_sar` per order
  and `max_exposure_sar` total; breaching either blocks the order outright.
- **Full stop**: drawdown past `max_drawdown_pct` or equity below `min_equity_sar` → flatten optional,
  block everything, require a manual re-arm.
- All comparisons run in the `pre_tool_call` hook against **broker-reported equity**, never a number
  the model states. If any limit is unset or unreadable, the hook blocks — fail closed.

## Model account (decided 2026-12-06)

- **Nous Portal Super, $100/month** — one bill, all models. Portal prices run ~20% under Anthropic
  and DeepSeek list (Fable $6.40/$32, Opus $3.20/$16, Sonnet $1.60/$8, DeepSeek Flash
  $0.106/$0.513 per million tokens), so the same $100 buys more than a Claude Max credit.
- Model split: `deepseek/deepseek-v4.1-flash` for the daily loop, `z-ai/glm-5.3-flash` for the
  second opinion (multimodal), `z-ai/glm-5.3` or `deepseek/deepseek-v4-pro` for the weekly log
  review, `anthropic/claude-sonnet-5.5` for authoring agents and hard failure analysis.
  Opus 5.5 / Fable 5.2 only after a repeated failure Sonnet cannot close.

## Assumptions carried (unconfirmed)

- **Approval threshold**: resolved — percentage of account equity drives sizing and the approval
  card; a hard fixed SAR ceiling sits behind it as the emergency kill-switch.
- Bridge reachability from the fleet host: private link (Tailscale/WireGuard) or an outbound-only
  connection from the Windows host; no public port.
- Broker symbol names for Brent/WTI differ per broker (`XBRUSD`, `UKOIL`, `XTIUSD`…) — read from
  the account at setup, never hardcoded.
- Research runs daily at most, on a fixed budget; one thesis per symbol per session.

## Next path

Bounded spike before any plugin scaffolding: stand up the Windows bridge against the **demo**
account, prove one market order + one rejection path + the ledger row, then plan the plugin
(`omh-plan`) around that proven seam. Nothing in this brief has been installed or built yet.
