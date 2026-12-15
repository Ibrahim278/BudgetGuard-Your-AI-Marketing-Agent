# BudgetGuard

What started as a Hackathon Prototype for the HackerRank Orchestrate has been built further with a frontend and backend.
BudgetGuard is now a full web product that decides where a marketing team's next dollar should go, shows the evidence
behind every amount, and checks each plan with an independent evaluator before anyone acts on it.

**Live app: [www.budgetguard-ai.com](https://www.budgetguard-ai.com)**. Browse the 30 demo clients without an account, or sign in
with Google, GitHub or an email link to save your own.

**Status:** a finished, working portfolio project. What would come next is in [FUTURE_UPDATES.md](FUTURE_UPDATES.md).

[![CI](https://github.com/Ibrahim278/BudgetGuard-Your-AI-Marketing-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Ibrahim278/BudgetGuard-Your-AI-Marketing-Agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs)
![Supabase](https://img.shields.io/badge/Supabase-Auth%20%2B%20Postgres-3ECF8E?logo=supabase&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-optional%20layer-D97757)

![BudgetGuard plan view with live what-if controls](docs/images/what-if.png)

## Contents

- [From prototype to product](#from-prototype-to-product)
- [The problem](#the-problem)
- [What BudgetGuard does](#what-budgetguard-does)
- [Features](#features)
- [Try it in two minutes](#try-it-in-two-minutes)
- [Trust: how plans are checked](#trust-how-plans-are-checked)
- [Architecture](#architecture)
- [How the planner decides](#how-the-planner-decides)
- [How AI is used: LLMs, not machine learning](#how-ai-is-used-llms-not-machine-learning)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Deployment](#deployment)
- [API reference](#api-reference)
- [Testing and CI](#testing-and-ci)
- [Limits and future updates](#limits-and-future-updates)
- [Hackathon origin](#hackathon-origin)

## From prototype to product

| Stage | What it added |
| --- | --- |
| **Hackathon prototype** | A deterministic Python agent that plans 500 budget requests from SQLite evidence, an evaluator that re-checks every plan from the raw data, and an optional Claude layer that rewrites explanations under a numbers lock. |
| **Web app** | A Next.js frontend over a FastAPI backend: dashboard, plan view, live what-if planning, budget curves, scenario comparison, plain-English questions, exports. |
| **Product backend** | Supabase sign-in and Postgres, team workspaces with invites, approvals and comments, your own client data by CSV or from Meta and Google Ads, alerts to Slack on a daily cron. |
| **Live product** | Renamed BudgetGuard and deployed on Vercel and Supabase at its own domain, with Google, GitHub and email sign-in, a privacy policy and terms. |
| **Evidence and trust** | Limits on spending against thin evidence, cautious ranking, an evaluator risk check of its own, a guardrail freshness check, and a replay harness that scores past plans against what settled later. |
| **Client workflow** | Uploads that match Meta and Google Ads exports by column, private links where a client approves a plan, and a comparison of each approved plan with what really happened. |

The original submission files and the 37/37 sample match are kept reproducible, and CI fails if that match is ever lost.

## The problem

It's budget review day at a marketing agency. One ad gets the most clicks, another brings in more fulfilled orders, and
the latest results from a third market are still coming in. Each client has a fixed budget, a result to improve (cheaper
orders, more qualified installs, more net value) and a second metric they must protect (returns at or below 8%,
uninstalls at or below 10%, and so on).

Picking the ad with the best-looking number is easy and often wrong. The number may come from a provisional dashboard,
from a market the client can't run in, from a report published after the decision date, from a handful of lucky early
orders, or from an ad that breaks the client's guardrail.

## What BudgetGuard does

For each budget request, BudgetGuard:

1. **Retrieves** the client's brief, eligible markets, audiences and placements, spend caps, ad limits, delivery and
   outcome reports, guardrail reports, A/B tests, video segment metrics and the creatives, using only evidence published
   by the decision date.
2. **Compares** every ad in every eligible market on the client's objective, rebuilds completed A/B tests arm by arm, and
   checks whether a single creative change can take the credit.
3. **Guards** the client's limits. Options that break the guardrail, lack settled results or have no room left are
   excluded, with the reason recorded.
4. **Allocates** the budget across what qualifies, holds back money nothing supports, recommends a creative edit or a
   test when more evidence would change the plan, and says **what would change the plan**.
5. **Shows its work.** Every funded amount comes with its settled outcomes, data dates and confidence, every tool call is
   traced, and an independent evaluator grades the plan.

Every allocation, amount and metric comes from deterministic Python, so the same inputs always give the same plan. Claude
can rewrite explanations, read plain-English questions and draft creative copy, but it never changes a number.

## Features

### Planning
- **Budget review dashboard**: every client on one screen, with funded vs. held-back money, who sits closest to their
  guardrail, and why options were not funded.
- **Plan view**: budget split, rationale, options considered with a confidence rating (95% range on the guardrail rate
  and sample size), comparisons and proposed tests, creative recommendations, evaluator checks, cited evidence and an
  animated replay of the agent's tool calls.
- **Evidence beside every dollar**: settled outcomes, delivery dates, when the outcome and guardrail numbers were last
  reported, and the evidence cutoff, with a red alert when the guardrail data doesn't match the results.
- **What-if controls**: change the budget, guardrail limit, evidence date or evidence rules and re-plan in milliseconds.
  The scenario lives in the URL, so it can be shared.
- **Budget curve** to see where extra money stops helping, and **scenario compare** for two plans side by side.
- **Ask in plain English**: type a budget question; Claude (or a rule-based parser without a key) maps it onto the
  client's approved markets and the planner answers.
- **Exports**: a one-page client PDF and a spreadsheet-safe CSV (cells that would run as formulas are neutralised).
- Search and filters over all 537 requests, an A/B test gallery, dark mode, a mobile layout and a "How it works" page.

### Teams and accounts
- **Sign-in with Supabase** (Google, GitHub or an email link). The page shows only the providers that are switched on, and
  sign-in asks for an email address and basic profile, nothing else. See the [privacy policy](https://www.budgetguard-ai.com/privacy)
  and [terms](https://www.budgetguard-ai.com/terms).
- **Team workspaces**: a personal workspace for everyone, agency workspaces with one-time invite links (optionally locked
  to an email) and owner, admin and member roles. Everything below is shared inside a workspace.
- **Approvals and comments** on any plan, with a snapshot of exactly what was approved, and a decision history.
- **Review queue**: every client's latest plan and every saved dataset with the team's latest decision, sortable by
  guardrail room, money held back or what still awaits a decision.

### Your own data
- **Plan your own client**: load an export from Meta Ads or Google Ads (CSV) and BudgetGuard matches the columns, shows you the
  match to confirm, and says what it skipped or changed. Add returns from a store report with one row per ad. The same planner
  and evaluator then run on it, and plans show each ad's own name and placement.
- **Client links**: share a plan by private link, frozen exactly as it was and explained in a few plain sentences. The client needs
  no account and can approve it or ask for changes, once. Links expire, can be switched off, and only a hash of each is stored.
- **Plan vs. actual**: after an approved plan has run, enter the real numbers. Each ad is compared with what its evidence predicted
  for the money actually spent, and is only called better or worse when chance is an unlikely explanation. The *Track record* tab
  adds up every plan.
- **Ad platform connectors** for Meta and Google Ads (credentials encrypted at rest). Google Ads signs in with a service
  account key or an OAuth refresh token; no developer token is needed since Google retired them in September 2026.
  A sync can refresh an existing dataset, skips the newest days that platforms still revise, and keeps the guardrail
  counts you uploaded together with their original date. A **simulated feed** demos the flow without an ad account.
- **Alerts** on guardrail cushion, held-back money, pending results, and **new results that change an approved plan**,
  checked daily by a Vercel cron and posted to Slack.

## Try it in two minutes

Open [Upload](https://www.budgetguard-ai.com/upload), enter any client name, set the budget to `2000`, leave the other settings alone and paste this
made-up data for a retailer selling earbuds:

```csv
ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,max_spend_usd,delivery_date,delivery_end_date,reported_on
gift,California,facebook,1200,80,4,80,900,2026-11-02,2026-11-15,2026-12-05
gift,Texas,facebook,900,50,3,50,700,2026-11-02,2026-11-15,2026-12-05
deal,California,instagram,1000,90,14,90,900,2026-11-02,2026-11-15,2026-12-05
tradein,New York,google,800,40,2,40,600,2026-11-02,2026-11-15,2026-12-05
```

**Plan it** funds `gift` in California ($900) and Texas ($700), then `tradein` in New York ($400). The `deal` ad has the cheapest
orders, about $11 each, and gets nothing: 15.6% of its orders came back, over the 8% limit.

## Trust: how plans are checked

**The evaluator** ([`code/evaluation/main.py`](code/evaluation/main.py)) re-reads the raw SQLite data with its own
queries and grades each plan:

| Area | Examples of checks |
| --- | --- |
| Format | JSON cells are arrays of objects, header and case coverage |
| Evidence | brief and all scopes retrieved, every cited source exists, nothing after `as_of`, reported metrics match a recomputation |
| Reasoning | funded options have settled results inside the limit, A/B arm figures match, credit only for an isolated change, tests fully specified |
| Decision | allocations reconcile to budget; eligibility, caps and ad limits respected; no qualifying option with room left unfunded; no clearly better option with room passed over for a worse one (ranked again from raw rows) |
| Risk | no more than 50% of a budget rests on an ad with under 30 settled outcomes (a warning, independent of the planner's rules) |

A failed Decision check fails the plan. The web app runs the evaluator on every plan and what-if, and adds a
**guardrail freshness check**: guardrail counts must cover the same deliveries as the outcomes and be no more than 7 days
older, or a plan on your own data fails.

**Settling period** (your own clients, 14 days unless the brief says otherwise): returns and cancellations arrive days after
the order, so a guardrail counted too soon after delivery always looks good. Until its counts have had the full period, an
ad's guardrail is pending and nothing is spent on it there. If the ad also has older, settled results, it is planned on those alone.
The plan names each result it is waiting for and when fresh counts can be used. A row with no `delivery_date` is held too.

**Ranking check**: the evaluator rebuilds the list of fundable options from raw rows and re-ranks them itself. A plan fails
if a clearly better option had room but the money went to a worse one. In a mutation test it caught all 285 plans with a
worse ad swapped in, and raised no false alarm on 2,685 plans across changed budgets and limits. With the evidence rules
on, it caught 254 of 257; the other 3 were close calls where the swapped-in ad had more outcomes behind it.

**Evidence rules** (on for your own clients, switchable per plan): an ad with *n* settled outcomes gets at most *n*/30 of
the budget, and ads rank on a cautious cost per outcome (a Poisson lower bound on outcomes) instead of the raw average,
so a few lucky early orders can't take a whole budget.

**The replay harness** ([`code/evaluation/replay.py`](code/evaluation/replay.py) → [`replay.md`](code/evaluation/replay.md))
re-plans every request with its cutoff moved back 0, 7, 14 and 28 days, seeing only the reports that existed then, and
scores each plan against every report that settled later.

### Results, and what they mean

| Check | Result |
| --- | --- |
| Scored requests planned | 500 / 500, output format checks pass |
| Evaluator verdicts on the submission | 500 PASS (34 get a Risk warning with `--risk`) |
| Sample plans vs. worked answers (ad, market, amount) | 37 / 37 exact |
| Replay at the real cutoff, scored against later reports | no funded dollar breached its guardrail |
| Replay one week earlier | 2 of 500 plans funded an ad that later breached |
| Claude layer on the full run | 500 calls + 190 cached, 0 errors, $9.80 |

Read these honestly. The 37 samples were the development set, so 37/37 shows the rules fit them, not that they
generalise. The 500 have no answer key, so PASS means "consistent with the evaluator's rules". The dataset has few
reports after each cutoff, so the replay is a weak held-out test until it runs on real client history. Full reports:
[`evaluation.md`](code/evaluation/evaluation.md), [`replay.md`](code/evaluation/replay.md),
[`usage_report.md`](code/evaluation/usage_report.md).

## Architecture

```mermaid
flowchart LR
    subgraph Data["Evidence"]
        S[(dataset/ SQLite,<br/>briefs, media)]
        U[Your CSV uploads]
        AP[Meta / Google Ads]
    end

    subgraph Agent["code/agent (Python)"]
        T[tools.py<br/>traced retrieval]
        P[planner.py<br/>rules, ranking, allocation]
        R[report.py<br/>plan + rationale]
        L[llm.py<br/>optional Claude, numbers lock]
    end

    E[code/evaluation<br/>evaluator, replay, judge]

    subgraph Backend["api/ + server/ (FastAPI)"]
        API[api/index.py]
        SV[evidence, insights, uploads,<br/>accounts, workspaces, alerts,<br/>connectors, export]
    end

    DB[(Supabase<br/>Auth + Postgres)]
    WEB[web/<br/>Next.js]
    SL[Slack]

    S --> T
    U --> SV
    AP --> SV
    SV --> T
    T --> P --> R
    R -. text only .-> L
    R --> API
    E --> API
    API --- SV
    SV --- DB
    SV --> SL
    API -->|/api/py/*| WEB
```

- **Deterministic core.** The planner makes every decision. Claude only touches text and must pass a numbers lock: every
  figure it writes must already exist in the evidence, and every funded ad must still be named.
- **One code path.** The batch run, the web app and CI all import the same agent and evaluator.
- **Thin backend.** `api/index.py` serves the agent and evaluator; `server/` holds the product layer. Uploaded data is
  turned into the same SQLite shape as the hackathon dataset, so your clients are planned and checked exactly the same way.
- **Same-origin frontend.** The Next.js app calls `/api/py/*`, rewritten to the FastAPI service.

## How the planner decides

1. **Evidence at the cutoff.** Only records published on or before `as_of` are used; later reports only say when a
   pending result will land.
2. **Metrics.** For each client ad in each eligible market, deliveries are pooled. The outcome count comes from the latest
   authoritative report; the guardrail rate is numerator over denominator from the latest settled report.
3. **Fundable** means: an eligible market with room, the client's own ad, a settled result, a settled guardrail that meets
   the limit, an active ad limit, and any rule the request adds.
4. **Ranking and allocation.** Candidates are ranked on the client's objective and filled greedily within the budget,
   market caps, ad limits, shared caps, remaining capacity and (when evidence rules are on) the evidence limit.
   Indivisible blocks are booked whole or not at all.
5. **Held back** is whatever no supported option can absorb, and the plan says what would release it.

More detail: [`code/README.md`](code/README.md).

## How AI is used: LLMs, not machine learning

**Short answer:** BudgetGuard uses a **large language model (Anthropic's Claude)** as an optional layer for language and
vision tasks. It does **not** use trained machine learning models. No model is trained or fine-tuned on campaign data, and
there is no scikit-learn, PyTorch or similar dependency. Every budget decision is made by deterministic Python rules and
statistics, and the product works fully with the LLM switched off (which is how the live site runs).

### Who does what

| Part | Kind of "AI" | What it does |
| --- | --- | --- |
| **Planner** ([`code/agent/planner.py`](code/agent/planner.py)) | Rules + statistics, no ML | Picks fundable ads, ranks them and splits the budget. Same input always gives the same plan. |
| **Cautious ranking** | Statistics, no ML | Ranks ads on a conservative cost per outcome, using a Poisson lower bound on the outcome count (`poisson_lower`), and caps spend on ads with few settled outcomes. Nothing is learned from data. |
| **Evaluator** ([`code/evaluation/main.py`](code/evaluation/main.py)) | Rules, no ML | Re-checks every plan from the raw data: budget, limits, guardrails, ranking. |
| **Replay harness** ([`code/evaluation/replay.py`](code/evaluation/replay.py)) | Backtesting, no ML | Plans past weeks and scores them against what settled later. |
| **Rationale rewrite** ([`code/agent/enrich.py`](code/agent/enrich.py)) | LLM (Claude) | Rewrites the planner's draft explanation into clear prose for the client. |
| **Creative drafts** | LLM (Claude) | Drafts new ad copy when the plan recommends a creative edit, marked "draft for client review". |
| **Visual placement check** | LLM with vision (Claude) | Looks at frames of a funded image or video to confirm a required element (for example a logo) is visible. |
| **Plain-English questions** ([`server/ask.py`](server/ask.py)) | LLM (Claude), rules as fallback | Turns a typed question into a planning request. Without Claude, a rule-based parser does the same job. |
| **Plan judge** ([`code/evaluation/judge.py`](code/evaluation/judge.py)) | LLM as judge (Claude) | Grades sample plans on how well they answer, stay grounded, and give actionable advice. Advisory only. |

### Guardrails on the LLM

- **Text only.** Claude never changes an allocation, an amount or a metric. It receives a finished plan and returns words.
- **Numbers lock.** Every number Claude writes must already appear in the evidence ([`code/agent/llm.py`](code/agent/llm.py),
  `numbers_locked`). Every funded ad must still be named, and the answer to the client's question must survive.
  If a rewrite fails any check, the deterministic text is kept.
- **Opt-in and capped.** The batch agent uses Claude only with `--llm auto|on` and an API key. The web API uses it only when
  `SPENDGUARD_WEB_LLM=on` and a key are set, with a limit of 30 calls an hour per instance (`SPENDGUARD_WEB_LLM_PER_HOUR`).
- **Cached and traced.** Answers are cached on disk so reruns are free and repeatable, and every call appears in the
  agent trace with whether it was accepted or rejected.

### Why an LLM and not machine learning

Budget calls here rest on small, changing samples: a handful of markets, a few dozen orders per ad, and results that are
still settling. A trained model would need far more history than one client has, and its choices would be hard to explain
or audit. Explicit rules and conservative statistics give the same answer every time, and the evaluator can check each one.
Language, on the other hand, is where an LLM helps: explaining a plan, reading a free-form question, drafting copy,
and looking at a creative. So the LLM writes and reads; the rules decide.

## Project structure

```
.
├── api/index.py                  FastAPI service over the agent and evaluator (Vercel Python function)
├── server/                       product backend
│   ├── evidence.py               evidence per funded ad, guardrail freshness check
│   ├── insights.py               confidence, budget curve, portfolio, evidence rules
│   ├── ask.py                    plain-English questions (Claude or rules)
│   ├── uploads.py                CSV uploads -> agent dataset
│   ├── columns.py                matches Meta, Google and store exports to the upload format
│   ├── track.py                  plan vs. actual, chance test, plain summary for clients
│   ├── accounts.py               reviews, comments, uploads, alerts, connections, review queue
│   ├── workspaces.py             team workspaces, members, invite links
│   ├── auth.py / db.py           Supabase token check; SQLAlchemy storage (SQLite or Postgres)
│   ├── alerts.py                 alert rules and Slack webhooks
│   ├── connectors.py             Meta, Google Ads and simulated feeds
│   └── export.py                 client PDF and safe CSV
├── code/
│   ├── agent/                    tools, metrics, planner, analysis, report, optional Claude layer
│   ├── evaluation/               evaluator, replay harness, Claude judge, reports
│   ├── traces/                   per-case tool-call traces
│   └── main.py                   batch runner -> output.csv
├── web/                          Next.js frontend
│   ├── app/                      dashboard, requests, review, cases, clients, ask, compare, tests,
│   │                             upload, uploads, account, join, evaluation, about,
│   │                             share, privacy, terms
│   ├── components/               charts, what-if, plan details, evidence table, team, exports
│   ├── lib/                      typed API client, auth context
│   └── e2e/                      Playwright tests
├── tests/                        API and product tests
├── dataset/                      hackathon input data (synthetic)
├── docs/images/                  screenshots
├── FUTURE_UPDATES.md             what would come next, in order
├── output.csv                    hackathon submission: plans for the 500 scored requests
├── requirements.txt              API dependencies
└── vercel.json                   API deployment config and daily cron
```

## Getting started

**Prerequisites:** Python 3.10+ (3.12 recommended) and Node.js 20+. Optional: an Anthropic API key for the Claude layer.

```bash
git clone https://github.com/Ibrahim278/BudgetGuard-Your-AI-Marketing-Agent.git
cd BudgetGuard-Your-AI-Marketing-Agent

# API (terminal 1)
pip install -r requirements.txt uvicorn
SPENDGUARD_DEV_AUTH=on uvicorn api.index:app --reload --port 8000   # docs at http://127.0.0.1:8000/api/py/docs

# Frontend (terminal 2)
cd web && npm install && npm run dev                                 # http://localhost:3000
```

`SPENDGUARD_DEV_AUTH=on` lets you sign in locally with any email, with no Supabase project.

**Batch agent and evaluator** (the hackathon pipeline):

```bash
python3 code/main.py --llm off                 # 500 plans -> output.csv, deterministic
python3 code/evaluation/main.py --samples      # evaluator -> code/evaluation/evaluation.md (add --risk for the risk check)
python3 code/evaluation/replay.py              # replay harness -> code/evaluation/replay.md
```

## Configuration

Set these on the **API** unless noted. All are optional: without them the app runs as a public demo with no accounts and
no model calls. The `SPENDGUARD_` prefix is the product's earlier name, kept so existing deployments keep working.

| Variable | Enables |
| --- | --- |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | Sign-in checks on the API |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (**web**) | Sign-in in the browser |
| `DATABASE_URL` | Supabase Postgres (transaction pooler, port 6543). Without it a local SQLite file is used |
| `SPENDGUARD_SECRET_KEY` | Encrypts ad-platform credentials (a Fernet key) |
| `CRON_SECRET` | Protects the daily alert check called by Vercel Cron |
| `SPENDGUARD_WEB_LLM=on` + `SPENDGUARD_ANTHROPIC_API_KEY` | Claude for questions and explanations (`SPENDGUARD_WEB_MODEL`, default `claude-sonnet-5-5`) |
| `SPENDGUARD_EVIDENCE_FULL_OUTCOMES` | Settled outcomes needed for full funding under the evidence rules (default 30) |
| `SPENDGUARD_GUARDRAIL_STALE_DAYS` | How much older guardrail data may be than the outcomes (default 7) |
| `SPENDGUARD_SETTLE_DAYS` | Default settling period: how long guardrail counts get to arrive, and the newest days a sync skips (default 14) |
| `META_GRAPH_VERSION`, `GOOGLE_ADS_API_VERSION` | Override the ad API versions |
| `SPENDGUARD_DEV_AUTH=on` | Local development only: sign in with any email |

Generate a Fernet key with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

## Deployment

BudgetGuard runs on [Vercel](https://vercel.com) as two projects from this repository, with [Supabase](https://supabase.com) for
sign-in and storage.

**1. Supabase.** Create a project. From *Connect*, copy the **Transaction pooler** address (port 6543); from *API Keys*, the
publishable key. The browser never reads tables directly, so the Data API can stay off.

**2. API on Vercel.** Import the repo with *Root Directory* at the repo root and the preset **Other** (the FastAPI preset sends every
request to the wrong path). Set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `DATABASE_URL` and `CRON_SECRET`.
[`vercel.json`](vercel.json) handles routing, bundled files and the daily alert cron.

**3. Website on Vercel.** Import the repo again with *Root Directory* `web` and the preset **Next.js**. Set
`SPENDGUARD_API_URL=https://<api>.vercel.app`, `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. These are fixed
at build time, so redeploy after changing one.

**4. Sign-in.** In Supabase, under *Authentication*:

- *URL Configuration*: set the Site URL to `https://<web>.vercel.app` and add `https://<web>.vercel.app/**` to the redirect URLs.
- *Sign In / Providers*: switch on Google or GitHub with your own OAuth client. Its redirect URI is the **Supabase** address,
  `https://<project>.supabase.co/auth/v1/callback`.
- *Emails*: connect your own SMTP server before relying on email links, since Supabase's built-in email only reaches your own
  team. The live site sends through [Resend](https://resend.com) from its own domain (Supabase: *Authentication → Emails → SMTP
  Settings*, host `smtp.resend.com`, port 465, user `resend`, password = a Resend API key).

**5. Check it.** `https://<api>.vercel.app/api/py/features` should report `"auth_provider":"supabase"` and `"database":"postgres"`.
That shows the settings are present, not that the password works: sign in and save something to be sure. Tables are created on
first use.

| If you see | Check |
| --- | --- |
| `{"detail":"Not Found"}` at the API's main address | Nothing is wrong; the API has no home page. Try `/api/py/health` |
| `"database":"sqlite"` | `DATABASE_URL` is missing, doesn't start with `postgresql://`, or the API needs a redeploy |
| `failed to resolve host` in the API logs | Brackets or symbols in the database password. Use letters and numbers, or URL-encode it |
| `provider is not enabled` | Switch the provider on in Supabase |
| `redirect_uri is not associated` | The OAuth client needs the Supabase callback address above |
| Sign-in lands on `localhost` | The Site URL and redirect URLs in Supabase |

Keep passwords, client secrets and `DATABASE_URL` out of the repository, chats and screenshots. If one leaks, replace it.

## API reference

Interactive docs are served at `/api/py/docs`.

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/api/py/health`, `/api/py/features` | Status, and which optional features are on |
| GET | `/api/py/clients`, `/api/py/clients/{id}`, `/api/py/cases`, `/api/py/cases/{id}` | Clients and budget requests |
| POST | `/api/py/plan` | `{case_id, budget_usd?, secondary_limit_pct?, as_of?, evidence_guard?}` → plan, evidence, trace, evaluation |
| POST | `/api/py/explain`, `/api/py/ask` | Claude-written explanation; plain-English question |
| POST | `/api/py/curve`, `/api/py/export/{pdf,csv}` | Budget sweep; downloads |
| GET | `/api/py/portfolio`, `/api/py/ab-tests`, `/api/py/evaluation` | Budget review, A/B gallery, evaluator summary |
| POST | `/api/py/uploads/preview` | Plan a CSV without saving it |
| POST | `/api/py/uploads/{columns,convert,returns}` | Match an ad export's columns, convert it, add store returns (nothing is stored) |
| GET, POST | `/api/py/uploads/{id}/results`, `/api/py/track-record` | Plan vs. actual |
| GET, POST | `/api/py/uploads/{id}/shares`; `/api/py/shared/view`, `/api/py/shared/decision` | Client links; what the client's page calls |
| GET, POST | `/api/py/uploads`, `/api/py/uploads/{id}/plan`, `/api/py/uploads/{id}/export/{fmt}` | Saved datasets |
| GET, POST | `/api/py/reviews`, `/api/py/comments`, `/api/py/review-queue` | Approvals, comments, review queue |
| GET, POST | `/api/py/workspaces`, `/api/py/workspace/members`, `/api/py/workspace/invites`, `/api/py/invites/accept` | Teams (pick one with the `X-Workspace` header) |
| GET, POST | `/api/py/alerts`, `/api/py/connections`, `/api/py/connections/{id}/sync` | Alerts and ad-platform connections |
| GET | `/api/py/cron/alerts` | Daily alert check (`CRON_SECRET`) |

## Testing and CI

```bash
python3 -m pytest -q tests                  # API, product, accounts, evidence and replay tests
cd web && npm run lint && npm run build     # frontend checks
cd web && npm run e2e                       # Playwright end-to-end tests (starts both servers)
```

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the Python tests, re-runs the agent on the
37 sample requests without model calls and fails if any exact match is lost, lints and builds the frontend, and runs the
Playwright tests.

## Limits and future updates

BudgetGuard is kept as a portfolio project for now. What would come next if it became a paid product (a pilot on real
ad accounts first, then edit saved plans, email notifications, monitoring and payments) is in
[`FUTURE_UPDATES.md`](FUTURE_UPDATES.md).

Known limits today:

- **No held-out accuracy yet.** The replay harness is in place; it needs real client history, saved as it stood each
  week, to give strong numbers.
- **One settling period per client.** 14 days is a starting point, not a measured figure. Set it from how long each
  client's returns really take.
- **Ranking check and the submission report.** The check runs in the web app and with `--risk`. The stored
  `evaluation.md` predates it and is left as submitted.
- **Postgres isn't covered by automated tests.** Tests run on SQLite; the live site is what exercises Supabase Postgres.
- **Exports are matched by column name.** Tested on sample files in the Meta and Google layouts, not yet on a wide range of real
  ones. Excel files must be saved as CSV, and raw order lists with no ad name can't be matched to ads.
- **A client link proves the link, not the person.** Whoever opens it types their own name.
- **Connectors untested on live accounts.** Meta and Google Ads calls are tested against recorded responses only.
- **Decision support, not autopilot.** Plans are drafts for a person to approve; BudgetGuard never moves money itself.
- **Synthetic data.** The performance figures in `dataset/` are synthetic.

## Hackathon origin

BudgetGuard began as a submission to **HackerRank Orchestrate, December 2026: "Are the Campaigns Working?"**. The
challenge contract is kept in [`problem_statement.md`](problem_statement.md), with packaging notes in
[`SUBMISSION.md`](SUBMISSION.md) and coding-agent logging rules in [`AGENTS.md`](AGENTS.md). The submitted
[`output.csv`](output.csv) is unchanged, and the hackathon requests still run without the product's evidence rules so the
results stay reproducible.
