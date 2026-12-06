# The five seats

Five roles, five SOULs, one deterministic gate. The seats argue; the gate decides; the ledger
remembers. Nothing here places an order on its own authority.

| # | Seat | File | Owns | Never |
|---|---|---|---|---|
| 00 | Desk Orchestrator | `00-desk-orchestrator/SOUL.md` | session clock, briefs, thesis card, stand-down | a market view, an order call |
| 01 | Macro Strategist | `01-macro-strategist/SOUL.md` | regime, commodity plumbing, event calendar | prices, sizes, stops |
| 02 | Quant Analyst | `02-quant-analyst/SOUL.md` | levels, invalidation, base rate, cost realism | sizing, win rates without loss distribution |
| 03 | Risk Officer | `03-risk-officer/SOUL.md` | worst case, exposure vs ceilings, approve/reduce/refuse | passing anything without an invalidation level |
| 04 | Skeptic | `04-skeptic/SOUL.md` | steelman, attacks, pre-mortem, clear/kill | proposing trades, manufacturing contradictions |

## How a session runs

```
orchestrator ─ opens session, checks health, quotes, limits, open positions
   ├─ macro   → regime + events inside the holding period
   ├─ quant   → levels, invalidation, R, base rate, costs      (may return no_setup)
   ├─ skeptic → steelman + three attacks + pre-mortem          (may return kill)
   └─ risk    → worst-case loss, exposure vs both ceilings     (may return refuse)
orchestrator ─ assembles ONE thesis card
   → policy gate (arithmetic, no LLM)  → bridge → broker
   → ledger row (decision, fill, veto, halt, error)
   → post-session review: what the log says, not what the seats felt
```

A `no_view`, `no_setup`, `kill` or `refuse` ends the session. There is no majority vote: the seats
are advisory, the gate is arithmetic, and the operator's limits are the only numbers that bind.

## Where each seat runs

- **In Hermes** — one profile per seat (`hermes profile create desk-macro` …) with that `SOUL.md`
  copied in, so each runs with its own voice and limits.
- **Inside TradingAgents** — the same split exists as `macro` / `quant` / `risk` agents plus custom
  skills; the orchestrator shells out (`tradingagents -p "…" --json`) and reads the JSON events.
- Either way the output is the same: a card with sources, never an order.

## Handoff contract

Every seat returns exactly one object:

```json
{
  "seat": "quant",
  "verdict": "setup | no_setup",
  "direction": "long | short | none",
  "entry": 4001.2, "invalidation": 3980.0, "target": 4040.0,
  "r_multiple": 1.9,
  "base_rate": "41% over 58 occurrences, +0.12R after spread",
  "costs": "spread 0.40, commission 0.00, swap 0.00",
  "conditions": ["cancel if CPI prints above consensus"],
  "sources": ["market-search CFTC 2026-12-02", "bridge XAUUSD 1m 2026-12-06"],
  "confidence_note": "sample thin, 58 occurrences"
}
```

`confidence_note` is read by humans. It never enters sizing.

## What the seats are not

Not four models voting on a direction. The composition matters because each seat has a different
*failure mode to catch*: macro catches "right trade, wrong week", quant catches "no base rate",
skeptic catches "this is the fourth session without a trade", risk catches "one more loss and the
day is over". The gate catches all four if they are wrong.
