# Model research — for the commodity trading plugin

Source of truth for price/limits: the Nous Portal inference API catalog
(`https://inference-api.nousresearch.com/v1/models`, fetched 2026-12-06). Prices are USD per
million tokens; the Portal is what this account actually pays.

## Rate card and cost per research run

A run = one thesis on one symbol: ~150k input tokens (bars, macro context, tool results) and
~15k output tokens. Month = 2 symbols × 21 sessions = 42 runs.

| Model | $/M in | $/M out | Context | Per run | 42 runs/mo |
|---|---:|---:|---:|---:|---:|
| deepseek/deepseek-v4.1-flash | 0.106 | 0.513 | 1,048,576 | $0.024 | $0.99 |
| z-ai/glm-5.3-flash | 0.120 | 0.400 | 1,048,576 | $0.024 | $1.01 |
| z-ai/glm-5.3 | 0.910 | 2.860 | 1,048,576 | $0.179 | $7.53 |
| deepseek/deepseek-v4-pro | 1.320 | 3.960 | 1,048,576 | $0.257 | $10.81 |
| z-ai/glm-5.4 | 1.400 | 4.400 | 1,048,576 | $0.276 | $11.59 |
| anthropic/claude-sonnet-5.5 | 1.600 | 8.000 | 1,000,000 | $0.360 | $15.12 |
| anthropic/claude-opus-5.5 | 3.200 | 16.000 | 1,000,000 | $0.720 | $30.24 |
| anthropic/claude-fable-5.2 | 6.400 | 32.000 | 1,000,000 | $1.440 | $60.48 |

Spread between the cheapest and the most expensive option: **60× on input, 62× on output**.

## What the catalog says about each

- **deepseek-v4.1-flash** — hybrid-reasoning MoE, image input, thinking on by default and
  switchable off, `reasoning` effort low/high/xhigh/max. 1M context. $0.106/$0.513.
- **deepseek-v4-pro** — 1.6T total / 49B active MoE, 1M context, thinking on by default. 12× the
  price of Flash on input.
- **glm-5.3** — 743B MoE, text only, thinking always on (`low`/`high`/`max`), 1M context.
- **glm-5.4** — first GLM flagship with native vision, Loop Transformer; thinking always on.
- **glm-5.3-flash** — 320B/18B active, multimodal, 1M context, cheapest GLM.
- **claude-sonnet-5.5 / opus-5.5 / fable-5.2** — 1M context, reasoning mandatory with
  low→max effort. Fable is Anthropic's "most capable for the most demanding technical work";
  Opus 5.5 the flagship; Sonnet 5.5 the well-scoped everyday class.

## Budget consequence

The whole monthly model budget is about $20. Fable at 42 runs consumes three months of it; Opus
1.5 months; Sonnet 0.75 months. DeepSeek Flash and GLM Flash cost about $1 for the same schedule,
leaving room for the weekly review and the code work.

## Subscription options for a $100/month budget (checked 2026-12-06)

- **Claude Max, ~$100/mo** — includes **$100/month of Claude Platform API credits** (claimable by
  linking a Console org; no card needed). Covers the Claude API, Managed Agents, Agent SDK and
  Playground. **Does not cover Claude Code**, does not roll over, expires each cycle. So it is
  credit at par: $100 buys $100 of Claude tokens — at Fable rates that is ~69 research runs/month.
- **Nous Portal Super, $100/mo** — Hermes usage included within daily/weekly/monthly limits, a
  cloud agent (4 GB RAM / 100 GB disk), and *any* model in the catalog; pricier models draw the
  included usage down faster. API keys draw credits rather than included usage. One bill covers
  DeepSeek Flash ($0.11/$0.51), GLM Flash ($0.12/$0.40) and Claude when a run needs it.
- Practical difference for this build: the trading loop is 42 cheap runs/month (~$1 on DeepSeek).
  The Claude-only credit converts that into ~$60/month of research, while the same $100 on the
  Portal leaves headroom for the weekly log review, the monthly retrain and coding.

## Benchmarks and failure modes (merged from three sourced research passes, 2026-12-06)

Vendor-published, not independent. Every score below is agentic/coding — **no vendor publishes a
commodity-trading or forecast-accuracy number.** These tables rank coding agents, not market skill.

| Model | Vendor $/M (in/out) | Terminal-Bench | DeepSWE / FrontierCode | HLE (tools) | Thinking | Documented weaknesses |
|---|---|---|---|---|---|---|
| Fable 5.2 | $8 / $40 | Sci 74.6 | FrontierSWE 69.9 | 74.2 | forced on | cyber/bio safeguards fall back to Opus 4.8/5; 30-day retention |
| Opus 5.5 | $4 / $20 | 66.4 | FrontierCode 54.4 | 67.7 | forced on | thinking can't be disabled; safeguard fallbacks depress scores |
| Sonnet 5.5 | $2 / $10 | 70.6 | FrontierCode 46.2–52.1 | 64.5 | forced on | weaker on open-ended judgement; xhigh beats max on FrontierCode |
| DeepSeek V4.1 Flash | $0.15 / $0.60 | 42.3 (TB4) | DeepSWE 77.0 | 63.9 | switchable | sparse-attention boundary risk; reasoning_content must be replayed; scaffold-sensitive |
| GLM-5.3 | $1.40 / $4.40 | 88.2 (TB2.1) | DeepSWE 66.9 | not pub. | forced on | text-only; thinking can't be disabled; 1M ctx but vendor gaps on hard agentic |
| GLM-5.3-Flash | $0.15 / $0.50 | 84.3 (TB2.1) | DeepSWE 63.4 | not pub. | forced on | 320B/18B; trails flagship on NL2Repo/vision |

Notes that matter for a trading desk:

- **Benchmark tiers don't map to judgement.** Sonnet 5.5 beats Opus 5.5 on Terminal-Bench 4.0
  (70.6 vs 66.4) while costing half. Fable's edge shows up on open-ended, days-long work — not on
  a rules-gated signal that a deterministic layer confirms or kills anyway.
- **Forced thinking costs money on every call.** Fable, Opus, Sonnet, GLM-5.3/Flash and GLM-5.4
  cannot turn reasoning off; DeepSeek V4.1 Flash can. For a 42-run/month cron loop that is the
  difference between $1 and $10 before any token of output.
- **GLM-5.4 is not verifiable yet**: no public weights, no benchmark scores of its own, no exact
  parameter count — its "2T–3T-class" claim is not independently checkable. Avoid for now.
- **Portal prices sit below Anthropic/DeepSeek list** (Fable $6.40 vs $8, Opus $3.20 vs $4, Sonnet
  $1.60 vs $2, DeepSeek $0.106 vs $0.15). Staying on the Portal is ~20% cheaper for identical
  models, plus cheap DeepSeek/GLM in the same bill.

## Recommendation for this build

**Account decided 2026-12-06: Nous Portal Super, $100/month.**

- **Loop (daily, 2 symbols):** `deepseek/deepseek-v4.1-flash` — $1/mo, thinking can be off, tools OK.
- **Second opinion / chart reading:** `z-ai/glm-5.3-flash` — multimodal, $1/mo.
- **Weekly log review:** `z-ai/glm-5.3` or `deepseek/deepseek-v4-pro` — $7–11/mo if run weekly.
- **Authoring the agents/skills and hard failure analysis:** `anthropic/claude-sonnet-5.5`.
- **Opus 5.5 / Fable 5.2:** only after a repeated, specific failure that Sonnet cannot close.
  Neither is justified at 60× the loop cost for a rules-confirmed signal.
