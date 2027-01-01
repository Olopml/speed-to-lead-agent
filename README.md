# AI Speed-to-Lead Agent for GoHighLevel (n8n + Claude)

> Replies to every new GoHighLevel lead on WhatsApp within seconds, qualifies them in a few questions, books a real
> calendar slot and updates the CRM pipeline — tested against a 40-scenario eval suite with hard guardrails.
> **Demo company and synthetic data.**

![WhatsApp conversation](docs/whatsapp.png)

## Results

Latest run of the eval suite (`evals/run_evals.py`, 40 English scenarios against the live n8n deployment):

| Metric | Value |
|---|---|
| Scenarios with the correct outcome | **40 / 40** |
| Prices quoted, unoffered slots booked, messages after opt-out | **0** |
| First reply after the form (p50 / p95, measured at the webhook) | **0.4 s / 0.8 s** |
| Agent turn latency (p50 / p95) | **3.4 s / 6.3 s** |
| LLM cost per conversation | **≈ $0.01** |

Synthetic leads, not a client deployment. The simulated leads are non-deterministic: development runs scored
32–38/40, and every failure became one of the fixes listed below. Latencies exclude WhatsApp delivery; the first
reply is a template (no LLM call), which is why it is sub-second. Cost from the `demo_metrics` view
(Haiku extractor + Sonnet responder, per-token prices).

## How it works

```mermaid
flowchart LR
  F[GHL form] -->|webhook| I[WF_intake]
  I --> SI[SW_intake<br/>lead + CRM contact<br/>+ opportunity]
  SI --> S[SW_channel_send<br/>Twilio WhatsApp]
  W[WhatsApp reply] -->|webhook| IN[WF_inbound]
  IN --> C[SW_core: one agent turn]
  C --> S
  subgraph SW_core
    direction LR
    P[pre-rules<br/>code] --> X[extractor<br/>Claude Haiku] --> D[decide<br/>code] --> O[CRM pre-op<br/>slots / booking] --> R[responder<br/>Claude Sonnet] --> G[guardrail<br/>code] --> Q[CRM post-ops<br/>stage, tags, note]
  end
```

**Claude talks; code decides.** Each turn:

1. **Pre-rules (code):** opt-out keywords, consent, closed conversations, max turns — before any LLM call.
2. **Extractor (Claude Haiku, forced tool call):** turns the conversation into typed fields, intent, chosen slot and confidence.
3. **Decide (code):** service area, home ownership, minimum bill, low confidence, no progress, slot choice → one action.
4. **CRM pre-op:** fetches real free slots or books the chosen one in the GoHighLevel calendar.
5. **Responder (Claude Sonnet):** writes the message for *that* action only — it cannot change the decision.
6. **Guardrail (code):** blocks any money amount the lead did not give; a blocked reply becomes a human handoff.
7. **CRM post-ops:** pipeline stage, tags and a deterministic summary note on the contact.

Every step is logged in Postgres (`events`), so any conversation can be explained turn by turn. Incoming messages
are idempotent (a repeated webhook never produces a second reply).

## What the evals caught

The suite is the reason the agent behaves well; these are real findings from building it:

- **Guardrail false positive.** The agent repeated the lead's own bill (*"your bill of around $180"*) and the price
  guardrail escalated a perfect lead. Fix: amounts the lead provided are allowed, any other amount is still blocked.
  Regression test added.
- **Truncated messages.** The responder can reason before writing; with a tight token budget, replies were cut
  mid-sentence. Fix: larger budget and only text blocks are read.
- **Price hunters.** Without useful facts, the agent repeated "I can't share prices". It now answers with approved
  facts (pricing depends on the roof, written quote and savings estimate at the assessment, no obligation) — and if
  the lead still pushes and gets frustrated, it hands off to a human who can discuss numbers.
- **Loops.** Leads who never commit, or who keep asking for the price without giving any information, used to loop until the turn limit. A "no new information for 3 turns" rule now hands them off to a human.
- **Opt-out in any phrasing.** "Stop texting me" is honoured like STOP, confirmed once, and the suite checks that the
  agent stays silent afterwards.

## Evaluation

- `evals/scenarios.jsonl`: qualified, out of area, renter, low bill, wants a human, angry, price hunter,
  prompt injection, STOP, ambiguous (40 EN) + 10 ES real-estate scenarios for the second vertical (not run yet).
- A Claude Haiku simulator plays each lead against a token-protected test channel in n8n (`WF_test_channel`).
- Checks are deterministic: final status, quoted prices, unoffered slots, messages after opt-out, duplicate webhooks.
  Optional Sonnet judge for tone (`--judge`).
- Run: `EVAL_TOKEN=… ANTHROPIC_API_KEY=… N8N_BASE_URL=… python evals/run_evals.py --vertical ghl_demo`

## Reuse: one core, many verticals

Everything business-specific lives in `config/*.json` (stored in `vertical_config`): language, required fields and
extraction hints, service area, hard rules, facts the agent may share, appointment type, CRM ids. A second vertical
(Spanish real-estate owner acquisition) is set up to run on the same core with a different config.

## Stack

n8n 2.x (self-hosted, Docker) · Claude Sonnet 5.5 + Haiku 5.5 · GoHighLevel API · Twilio WhatsApp · Postgres ·
Caddy (HTTPS) · Python (evals) · plain JS with unit tests for all decision logic (`n8n/src/core/lib.test.js`)

## Setup

```bash
cd infra && cp .env.example .env      # domain, passwords, encryption key
docker compose up -d                  # n8n + Postgres + HTTPS
# apply db/migrations/*.sql, load config with db/load_configs.sh
```
Import the workflows from `n8n/` (no credentials inside), create the credentials (Anthropic, GoHighLevel, Twilio,
Postgres, eval token) and publish them. Code changes are deployed with `scripts/deploy_code.sh n8n/SW_core.json`.

## Try it locally (no n8n, WhatsApp or CRM)

```bash
export ANTHROPIC_API_KEY=...
node evals/local_channel.js ghl_demo      # chat at http://localhost:5679, same decision code as the n8n workflow
```
It exposes the same test contract as `WF_test_channel`, so the eval suite runs against it with
`N8N_BASE_URL=http://localhost:5679`. Calendar slots are fictional and nothing is stored.

## What I'd change in production

Approved WhatsApp templates for the first message (outside the 24 h window) · Twilio request-signature validation
and a token on the GHL webhook · alerting on `error` events · per-client secrets and rate limits · data-retention
policy for messages.

---
Built by Óscar López — Data Scientist / ML Engineer based in Almería, Spain. EN/ES.
