# Discovery validation — governed gold desk vs buying a bot

Status: **prepared**, one operator-reported evidence set, no external participants contacted.
Date: 2026-12-06. Owner: Raqeeb Syed Hussain. Reviews the questionnaire pasted from a bot-matching
site (markets / control / capital / platform) against what is actually being built.

Every artifact below is a prepared plan or a classification. No interview, test or trade has been
run for this document; the only observed evidence is the operator's own trading history, and it is
reported by the operator, n=1.

## 1. Decision frame

**Decision:** build the governed single-operator desk (current path) or buy/rent a third-party bot.

| Option | What it means | Why it loses or wins |
|---|---|---|
| A. Buy a bot | Pay a vendor for signals/execution | You inherit an unverifiable loss distribution and no control of the gate |
| B. Build governed (chosen) | Own bridge, deterministic policy, hash-chained log | Only path where the operator can audit every refusal |
| C. Hybrid | Buy signals, execute manually against policy | Slower, but survivable; a fallback if B's edge fails |

**Kill criteria (precommitted):** after ≥100 demo trades — expectancy ≤ 0 after spread, commission
and swap; or max drawdown above the precommitted line; or any order that bypassed the gate; or the
operator cannot explain the reason line on a sampled row.

**Persevere criteria:** ≥100 demo trades, positive expectancy after costs, drawdown inside the
line, zero unauthorized orders, and the operator reads the log and accepts it.

**Budget and stop:** demo account only, 8 weeks, ~$100 of model spend. Any real-money step is a
separate ruling and is not covered by this decision.

## 2. Evidence ledger

| Claim | Type | Can it carry the gate? |
|---|---|---|
| Operator trades XAUUSD on Vantage MT5 | operator-reported (n=1) | No — one segment member, self-report |
| Loss side, not win rate, decides survival | arithmetic (see §6) | Yes — this is math, not opinion |
| Retail AI-bot claims are frequently fraudulent; ESMA/CFTC have warned | secondary/regulatory | Supports caution, does not validate a customer |
| "Hundreds of trades beats a great week" | operator-reported heuristic | Directionally right, not a criterion |
| Anyone else wants this | **absent** | No — this is the open gap |

Problem gate: **validated for the operator, inconclusive for a market.** The operator's own
statement is enough to justify building for himself; it cannot justify a product.

## 3. Customer discovery plan (not run)

Five past-behaviour interviews with Vantage MT5 gold traders, 30 minutes each, recruited from the
operator's network — none of them the founder.

1. Walk me through your last ten trades — what made you enter each one?
2. When a trade went against you, what did you do, and what did you decide it on?
3. What is the worst single loss you have taken, and what caused the size?
4. Have you ever paid for signals or a bot? What happened when it lost?
5. What would you need to see before you let software place the order?

Stop asking about intent; ask what they did. Praise and "I'd use that" are not evidence.

## 4. Assumption portfolio (ranked, precommitted)

| # | Assumption | Test | Pass | Fail | Inconclusive | Owner / deadline |
|---|---|---|---|---|---|---|
| A1 | The loss side is the felt pain, not entry signals | 8 interviews (§3) | ≥5 describe a sizing or exit failure unprompted | ≤2 do | 3–4 | Founder, 3 weeks |
| A2 | A rules-gated desk earns positive expectancy after costs on this instrument | 100-trade demo log | expectancy > 0, DD inside line | expectancy ≤ 0 | <100 trades | Founder, 8 weeks |
| A3 | The gate is usable, not just safe | halt drill + log audit | halt < 30 s, zero bypasses, every row explainable | any bypass | untested | Founder, week 2 |
| A4 | Unit economics work | cost per trade vs R | model+bridge cost < 0.25R | > 0.5R | 0.25–0.5R | Founder, week 4 |

A1 gates the product question. A2–A4 gate whether this desk is worth running at all.

## 5. Receipt

- **Single operator, own use: persevere.** The build already exists, the gate is tested, the
  ledger records refusals. The remaining test is A2 — the log, not the code.
- **As a product for other traders: inconclusive.** Zero external evidence. No PRD, no pricing, no
  onboarding work until A1 is run with real people.
- **Rejected paths:** buying a third-party bot; fully autonomous execution without an approval
  transport; any recovery/martingale sizing; adding forex or indices before gold clears A2.

## 6. Why the 70% framing is the right instinct and the wrong metric

Expectancy in R (risk units) = win% × 1 − loss% × (avg loss / avg win). Computed:

| Win rate | avg loss = 1× win | 2× | 4× |
|---|---|---|---|
| 50% | 0.00 | −0.50 | −1.50 |
| 60% | +0.20 | −0.20 | −1.00 |
| 70% | +0.40 | +0.10 | −0.50 |
| 85% | +0.70 | +0.55 | +0.25 |

At 70% wins you break even only if the average loss stays under **2.33×** the average win. That is
why the policy caps risk at a fixed fraction of equity and refuses an order without a stop: it
bounds the left tail by construction instead of hoping the model gets exits right.

## 7. GTM hypothesis (only if A1 passes)

Sell the **log**, not the returns: "your account, your broker, our gate on every order." Segment:
Vantage MT5 gold traders, 1–3 years in, who have already lost an account once. Proof asset: an
audited, hash-chained ledger export — never a win-rate screenshot. Price anchor: below the cost of
one blown account, not a percentage of profits.

## 8. Verdict on the pasted questionnaire

Keep: gold-only, the control question, demo-first, platform. It correctly puts drawdown, per-trade
risk, martingale avoidance and cost-inclusive backtests on the checklist.

Fix:

1. **"AI analysis and trade management" is the riskiest option, not the middle one.** Management
   means moving stops, averaging in and holding losers — the exact behaviour that turns a good win
   rate into a blown account. Our threshold approval grants entry approval only; exits are rules.
2. **No expectancy arithmetic.** A win rate without the loss distribution says nothing (§6).
3. **"Hundreds of trades" is a sample-size instinct.** The pass bar must be precommitted: expectancy,
   drawdown line, and zero unauthorized orders.
4. **Missing:** who holds the credentials (bridge on your machine, token only), what happens when the
   bridge dies mid-position, spread behaviour at rollover and news, and a halt drill.
5. **Missing:** the vendor's incentive. A bot seller is paid whether or not you survive.
