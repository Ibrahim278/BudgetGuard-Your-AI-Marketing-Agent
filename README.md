# SpendGuard

**An evidence-first AI agent that decides where a marketing agency's next dollar should go, and an evaluator that checks every decision it makes.**

[![CI](https://github.com/Ibrahim278/Spendgaurd-Your-AI-Marketing-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Ibrahim278/Spendgaurd-Your-AI-Marketing-Agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs)
![Claude](https://img.shields.io/badge/Claude-optional%20layer-D97757)

![SpendGuard plan view with live what-if controls](docs/images/what-if.png)

## Contents

- [The problem](#the-problem)
- [What SpendGuard does](#what-spendguard-does)
- [Features](#features)
- [Results](#results)
- [Architecture](#architecture)
- [How the agent decides](#how-the-agent-decides)
- [How the evaluator checks it](#how-the-evaluator-checks-it)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [API reference](#api-reference)
- [Deployment](#deployment)
- [Testing and CI](#testing-and-ci)
- [Design decisions and limits](#design-decisions-and-limits)
- [Origin](#origin)

## The problem

It's budget review day at a marketing agency. One ad gets the most clicks, another
brings in more fulfilled orders, and the latest results from a third market are still
coming in. Each of 30 clients has a fixed budget, a result to improve (cheaper
fulfilled orders, more qualified downloads, more net value) and a limit on a second
metric they must protect (returns at or below 8%, uninstalls at or below 10%, and so on).

Picking the ad with the best-looking number is easy and often wrong: the number may come
from a provisional dashboard, from a market the client can't run in, from a report
published after the decision date, or from an ad that breaks the client's guardrail.

## What SpendGuard does

For each budget request, SpendGuard:

1. **Retrieves** the client's brief, the eligible markets, audiences and placements, spend
   caps, ad limits, delivery and outcome reports, secondary-metric reports, A/B tests,
   video segment metrics and the creatives themselves, using only evidence published
   by the decision date.
2. **Compares** every ad in every eligible market on the client's objective, rebuilds
   completed A/B tests arm by arm, and checks whether a single creative change can take
   the credit.
3. **Guards** the client's limits: options that break the secondary metric, lack settled
   results, or have no room left are excluded, with the reason recorded.
4. **Allocates** the budget across what qualifies, leaves unsupported money unallocated,
   recommends creative edits or a test when more evidence would change the plan, and
   explains **what would change the plan**.

Every allocation, amount and metric comes from deterministic Python, so the same inputs
always produce the same plan. An optional Claude layer rewrites the explanation and
drafts creative copy, but it can never change a number.

## Features

### Agent
- **Traced retrieval tools**: `get_brief`, `list_case_scopes`, `get_ad_limits`,
  `query_performance`, `get_ab_tests`, `get_video_segments`, `inspect_creative`,
  `campaign_ads`. Every call is logged, so each decision can be audited.
- **Evidence cutoff**: nothing published after the request's `as_of` date is used.
- **Authoritative metrics**: signed or final reports replace snapshots; dashboard
  placeholders, provisional and partial exports never count.
- **Constraint-aware allocation**: budget, scope caps, ad limits, shared caps,
  indivisible booking blocks, minimum-outcome rules and placement creative rules.
- **A/B analysis**: arm reconstruction, catalog-verified creative diffs, credit only for
  an isolated change.
- **Test proposals**: arms, what varies, what stays fixed, sizing, cost against the
  remaining budget and timing against the deadline.
- **Creative briefs**: the element to change, the base asset, the success metric and the
  guardrail; video edits cite the strongest CTA segment.
- **Direct answers**: cushion to the limit, stress tests, outcomes per $100, "can we
  commit today?", benchmark comparability and more, answered before the general
  rationale.

### Evaluator
- Independent re-read of the raw SQLite data with its own queries.
- Checks the evidence retrieved, whether comparisons support the claims, and whether
  the final decision stayed within budget, eligibility, caps and the client's limit.
- Agreement scoring against 37 worked sample plans.
- Optional Claude judge for answer quality, grounding, consistency, actionability and
  clarity.

### Web app
- **Budget review dashboard**: all 30 clients on one screen with funded vs. held-back money, who sits closest to their guardrail, and why options were not funded.
- **Plan view**: budget split, rationale, options considered with a **confidence** rating (95% range on the guardrail rate and sample size), comparisons and proposed tests, creative recommendations, evaluator checks, cited evidence and an animated **replay of the agent's tool calls**.
- **What-if controls**: change the budget, guardrail limit or evidence date and re-plan in about 7 ms; the scenario lives in the URL so it can be shared.
- **Budget curve**: re-plans across a budget sweep to show where extra money stops helping.
- **Scenario compare**: two plans side by side with what moved and why.
- **Ask in plain English**: type a budget question; Claude (or a rule-based parser without a key) maps it onto the client's approved markets and the planner answers.
- **Plan your own client**: paste or upload a CSV of ads and results; SpendGuard builds a dataset from it and runs the same planner and evaluator.
- **Accounts (Supabase)**: sign in with email or GitHub, approve, reject or request changes on a plan with a snapshot of what was approved, comment threads, decision history, saved datasets.
- **Team workspaces**: everyone gets a personal workspace; create agency workspaces and invite teammates with one-time links (optionally locked to an email, owner/admin/member roles). Approvals, comments, datasets, alerts and connections are shared inside a workspace.
- **Review queue**: every client's latest plan and every saved dataset with the team's latest decision, sortable by what is closest to its guardrail, most money held back or still awaiting a decision.
- **Alerts**: per-client rules (guardrail cushion, held-back money, pending results) and **"new results change the approved plan"** for your own data, checked daily by a Vercel cron and posted to Slack.
- **Ad platform connectors**: pull ad-level results from Meta and Google Ads into a dataset or refresh an existing one (credentials encrypted at rest). Google Ads signs in with a service account key or an OAuth refresh token; no developer token is needed since Google retired them in September 2026. A **simulated feed** demos the whole flow without an ad account. A settling window skips the newest days, which the platforms keep revising, and a refresh keeps the guardrail counts you uploaded by CSV.
- **Exports, search and polish**: a one-page client PDF and a spreadsheet-safe CSV (cells that would run as formulas are neutralised) for any plan or what-if, search and filters over all 537 requests, an A/B test gallery, dark mode, a mobile menu and a "How it works" page.

| Home | Plan view |
| --- | --- |
| ![Home page](docs/images/home.png) | ![Plan view](docs/images/plan.png) |

![Evaluation dashboard](docs/images/evaluation.png)

## Results

| Check | Result |
| --- | --- |
| Scored requests planned | 500 / 500, output format checks pass |
| Evaluator verdicts | 500 PASS, 0 warnings, 0 fail |
| Sample plans vs. worked answers (ad, market, amount) | 37 / 37 exact |
| Sample unallocated budget, comparisons analyzed, tests proposed | 37 / 37 each |
| Claude layer on the full run | 500 calls + 190 cached, 0 errors, $9.80 |
| Claude answers rejected by the numbers lock (deterministic text kept) | 54 |
| Runtime | about 2 s without a key; about 7 min with Claude (8 workers) |

Full reports: [`code/evaluation/evaluation.md`](code/evaluation/evaluation.md) and
[`code/evaluation/usage_report.md`](code/evaluation/usage_report.md).

### What these numbers do and don't show

The 37 samples were the development set, so 37 / 37 shows the rules fit them, not that they generalise. The 500 have
no answer key, so PASS means "consistent with the evaluator's rules", and the evaluator was built alongside the planner.
Two audits found gaps the evaluator shared with the planner: no limit on spending against a small sample, and no check
that the best ad was chosen (it caught 19 of 240 deliberately worse picks). The product now has:

- **Evidence rules** (on for uploaded clients, off for the HackerRank requests): an ad with *n* settled outcomes gets at
  most *n*/30 of the budget, and ads rank on a conservative cost per outcome (Poisson lower bound), not the raw average.
- **An independent risk check** in the evaluator: more than 50% of a budget on an ad with under 30 settled outcomes is a
  warning (`--risk`; 34 of the 500 submitted plans trip it).
- **A guardrail freshness check**: guardrail counts must cover the same deliveries as the outcomes and be no more than
  7 days older, or a plan on your own data FAILs.
- **A replay harness** ([`code/evaluation/replay.py`](code/evaluation/replay.py) → [`replay.md`](code/evaluation/replay.md)):
  re-plans every request with its cutoff moved back 0, 7, 14 and 28 days, seeing only reports that existed then, and scores
  each plan against every report that settled later. On the 500: no funded dollar breached its guardrail under settled
  numbers at the real cutoff, 2 plans did a week earlier, and planning earlier mostly means holding money back.
  The dataset has few late reports, so this is a weak held-out test; real client history would make it a strong one.

## Architecture

```mermaid
flowchart LR
    subgraph Data["dataset/"]
        B[Campaign briefs .md]
        S[(SQLite: scopes, deliveries,<br/>outcomes, secondary, limits,<br/>A/B tests, video segments, ads)]
        M[Media: images, videos]
    end

    subgraph Agent["code/agent (Python)"]
        T[tools.py<br/>traced retrieval]
        MT[metrics.py<br/>authoritative reports]
        AN[analysis.py<br/>A/B + creative diffs]
        P[planner.py<br/>candidates + allocation]
        R[report.py<br/>plan + rationale]
        L[llm.py / enrich.py<br/>optional Claude layer]
    end

    E[code/evaluation<br/>evaluator + judge]
    CSV[output.csv]
    API[api/index.py<br/>FastAPI]
    WEB[web/<br/>Next.js]

    Data --> T --> MT --> P
    T --> AN --> P --> R
    R -. text only .-> L
    R --> CSV --> E
    R --> API
    E --> API
    API -->|/api/py/*| WEB
```

- **Deterministic core.** The planner makes every decision; the Claude layer only
  touches text and must pass a numbers lock (every figure it writes must already exist
  in the evidence, every funded ad must still be named).
- **Thin API.** `api/index.py` imports the agent and evaluator unchanged and exposes
  them over HTTP, so the batch run, the web app and CI all exercise the same code.
- **Same-origin frontend.** The Next.js app calls `/api/py/*`, which is rewritten to the
  FastAPI service (localhost in development, the API deployment in production).

## How the agent decides

1. **Evidence at the cutoff.** Only records published on or before `as_of` are used;
   later reports are only used to say when a pending result will land.
2. **Metrics.** For each client ad in each eligible scope, deliveries are pooled; the
   outcome count comes from the latest authoritative report, and the secondary rate is
   numerator over denominator from the latest settled report.
3. **Fundable** means: an eligible scope with room, a client ad (not a peer's), a settled
   primary result, a settled secondary that meets the limit, an active ad limit, and any
   rule the request adds.
4. **Allocation.** Candidates are ranked on the client's objective (cost per outcome,
   outcomes per dollar, or net value per dollar) and filled greedily within budget,
   scope caps, ad limits and shared caps. Indivisible blocks are booked whole or not at all.
5. **Unallocated** is whatever no supported option can absorb, and the plan says what
   would release it.

More detail: [`code/README.md`](code/README.md).

## How the evaluator checks it

[`code/evaluation/main.py`](code/evaluation/main.py) re-reads the dataset with its own
queries and grades each plan in four areas:

| Area | Examples of checks |
| --- | --- |
| Format | JSON cells are arrays of objects, header and case coverage |
| Evidence | brief and all scopes retrieved, every cited source exists, nothing after `as_of`, reported metrics match a recomputation |
| Reasoning | funded options have settled results inside the limit, A/B arm figures match, credit only for an isolated change, tests fully specified |
| Decision | allocations reconcile to budget, eligibility, caps and ad limits respected, no qualifying option with room left unfunded, rationale cites the limit |

A failed Decision check fails the case. The web app runs the same evaluator on every
what-if scenario.

## Project structure

```
.
├── api/
│   └── index.py              FastAPI service over the agent and evaluator (Vercel Python function)
├── server/                   product layer used by the API
│   ├── insights.py           confidence ranges, budget curve, portfolio roll-up
│   ├── ask.py                plain-English question parsing (Claude or rules)
│   ├── uploads.py            CSV uploads -> agent dataset
│   ├── accounts.py           reviews, comments, uploads, alerts, connections, review queue routes
│   ├── workspaces.py         team workspaces, members and invite links
│   ├── auth.py / db.py       Supabase token check; SQLAlchemy storage (SQLite or Postgres)
│   ├── alerts.py             alert rules and Slack webhooks
│   └── connectors.py         Meta Marketing API and Google Ads API pulls
├── code/
│   ├── agent/
│   │   ├── tools.py          traced retrieval tools + DataStore
│   │   ├── metrics.py        authoritative outcome and secondary metrics
│   │   ├── planner.py        candidates, constraints, allocation
│   │   ├── analysis.py       A/B tests, creative diffs, video segments, benchmarks
│   │   ├── report.py         output row, rationale, creative briefs, trace
│   │   ├── llm.py            optional Claude client, cache, numbers lock
│   │   └── enrich.py         optional rationale rewrite, copy drafts, visual check
│   ├── evaluation/
│   │   ├── main.py           evaluator
│   │   ├── judge.py          optional Claude judge
│   │   ├── evaluation.md     evaluator report
│   │   └── usage_report.md   token and cost report
│   ├── traces/               per-case tool-call traces
│   └── main.py               batch runner -> output.csv
├── dataset/                  briefs, SQLite tables, media, requests (input data)
├── docs/images/              screenshots
├── tests/                    API tests
├── web/                      Next.js frontend
│   ├── app/                  pages: dashboard, requests, cases, clients, ask, compare, tests, upload, account, evaluation, about
│   ├── e2e/                  Playwright smoke tests
│   ├── components/           chart, what-if panel, plan details, media
│   └── lib/api.ts            typed API client
├── output.csv                plans for the 500 scored requests
├── requirements.txt          API dependencies
└── vercel.json               API deployment config
```

## Getting started

### Prerequisites
- Python 3.10+ (3.12 recommended)
- Node.js 20+ for the web app
- Optional: `ffmpeg`/`ffprobe` for video metadata, an Anthropic API key for the Claude layer

### Run the agent and evaluator

```bash
git clone https://github.com/Ibrahim278/Spendgaurd-Your-AI-Marketing-Agent.git
cd Spendgaurd-Your-AI-Marketing-Agent

pip install -r code/requirements.txt          # optional extras: Pillow, anthropic
python3 code/main.py --llm off                # 500 plans -> output.csv (about 2 s, deterministic)
python3 code/evaluation/main.py --samples     # evaluator -> code/evaluation/evaluation.md
```

Without `--llm off`, the runner uses Claude automatically when `ANTHROPIC_API_KEY` or
`SPENDGUARD_ANTHROPIC_API_KEY` is set. Cached answers in `code/traces/llm_cache/` make
reruns free and identical.

### Run the web app

```bash
# terminal 1: API (repo root)
pip install -r requirements.txt uvicorn
SPENDGUARD_DEV_AUTH=on uvicorn api.index:app --reload --port 8000   # docs: http://127.0.0.1:8000/api/py/docs

# terminal 2: frontend
cd web
npm install
npm run dev                                    # http://localhost:3000
```

## API reference

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/api/py/health` | Counts, and whether the Claude layer is on |
| GET | `/api/py/clients` | All clients with budget, goal, ad and request counts |
| GET | `/api/py/clients/{campaign_id}` | Brief, ads and requests for one client |
| GET | `/api/py/cases/{case_id}` | One budget request |
| POST | `/api/py/plan` | `{case_id, budget_usd?, secondary_limit_pct?, as_of?}` → plan, trace, evaluator verdict and checks |
| POST | `/api/py/explain` | Same body; Claude rewrites the text (opt-in) |
| GET | `/api/py/submission/{case_id}` | The row as written in `output.csv` |
| GET | `/api/py/evaluation` | Evaluator summary over `output.csv` and sample agreement |
| GET | `/api/py/media/{path}` | Creative files from `dataset/media` |
| GET | `/api/py/portfolio` | Budget review across all clients |
| POST | `/api/py/curve` | Budget sweep for one request |
| GET | `/api/py/ab-tests` | Every completed A/B test, rebuilt arm by arm |
| POST | `/api/py/ask` | `{question, campaign_id?}` → plan for a plain-English question |
| POST | `/api/py/export/{pdf,csv}` | Download a plan (same body as `/plan`); `/api/py/uploads/{id}/export/{fmt}` for saved datasets |
| POST | `/api/py/uploads/preview` | Plan an uploaded CSV without saving it |
| GET, POST | `/api/py/reviews`, `/api/py/comments` | Decisions and comments on a plan (signed in) |
| GET, POST | `/api/py/uploads`, `/api/py/uploads/{id}/plan` | Saved datasets (signed in) |
| GET, POST | `/api/py/alerts`, `/api/py/connections`, `/api/py/connections/{id}/sync` | Alerts and ad-platform connections (signed in) |
| GET, POST | `/api/py/workspaces`, `/api/py/workspace/members`, `/api/py/workspace/invites`, `/api/py/invites/accept` | Team workspaces and invites (signed in; pick one with the `X-Workspace` header) |
| GET | `/api/py/review-queue` | Latest plans with the workspace's latest decision on each |
| GET | `/api/py/cron/alerts` | Daily alert check (Vercel Cron, `CRON_SECRET`) |

## Deployment

SpendGuard deploys to [Vercel](https://vercel.com) as two projects from this one repository.

1. **API**: import the repo with *Root Directory* at the repo root and the framework
   preset *Other*. [`vercel.json`](vercel.json) sends every request to `api/index.py`
   and bundles the dataset and agent code with the function. Check
   `https://<api>.vercel.app/api/py/health`.
2. **Web**: import the repo again with *Root Directory* `web` (Next.js is detected) and
   set `SPENDGUARD_API_URL=https://<api>.vercel.app`. The rewrite is fixed at build time,
   so redeploy the web project if the API URL changes.

### Environment variables

Set these on the **API** project unless noted. Everything is optional: without them the
app runs as a public demo with no accounts and no model calls.

| Variable | Enables |
| --- | --- |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` (or `SUPABASE_ANON_KEY`) | Sign-in checks on the API |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (**web** project) | Sign-in in the browser |
| `DATABASE_URL` | Supabase Postgres for reviews, comments, uploads, alerts and connections. Use the pooler connection string (port 6543). Without it a local SQLite file is used |
| `SPENDGUARD_SECRET_KEY` | Encrypts ad-platform credentials (a Fernet key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) |
| `CRON_SECRET` | Protects the daily alert check that Vercel Cron calls |
| `SPENDGUARD_WEB_LLM=on` + `SPENDGUARD_ANTHROPIC_API_KEY` | Claude for reading questions and rewriting explanations (`SPENDGUARD_WEB_MODEL`, default `claude-sonnet-5-5`; `SPENDGUARD_WEB_LLM_PER_HOUR`, default 30) |
| `SPENDGUARD_SETTLE_DAYS` | Days at the end of a sync to skip while platforms still revise them (default 3) |
| `META_GRAPH_VERSION`, `GOOGLE_ADS_API_VERSION` | Override the ad API versions (defaults `v24.0`, `v26`) |
| `SPENDGUARD_DEV_AUTH=on` | Local development only: sign in with any email, no Supabase |

### Supabase setup

1. Create a project at [supabase.com](https://supabase.com).
2. In *Project Settings → API*, copy the project URL and the publishable key into the variables above.
3. In *Connect*, copy the **Transaction pooler** connection string into `DATABASE_URL`. Tables are created on first use.
4. In *Authentication → URL Configuration*, add your web URL (and `http://localhost:3000`) as redirect URLs. Enable the GitHub provider if you want GitHub sign-in.

## Testing and CI

```bash
python3 -m pytest -q tests                  # API, product and accounts tests
cd web && npm run lint && npm run build     # frontend checks
cd web && npm run e2e                       # Playwright end-to-end tests (starts both servers)
```

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the API
tests, re-runs the agent on the 37 sample requests without any model calls and fails if
any exact match is lost, lints and builds the frontend, and runs the Playwright end-to-end tests.

## Design decisions and limits

- **Decisions stay deterministic.** Budget calls need to be reproducible and auditable,
  so the model writes prose, never numbers. Without a key, identical inputs always give
  an identical `output.csv`.
- **Unallocated is a valid answer.** Money that no option can absorb with settled
  evidence inside the limit is held back, with what would release it.
- **Text and metadata for creatives by default.** Without Claude, creative inspection
  uses copy, CTA, file metadata and segment metrics; the visual placement check needs
  the Claude layer.
- **Synthetic data.** The performance figures in `dataset/` are synthetic.

## Origin

SpendGuard started as a submission to **HackerRank Orchestrate, December 2026: "Are the
Campaigns Working?"**. The original challenge contract is kept in
[`problem_statement.md`](problem_statement.md), with packaging notes in
[`SUBMISSION.md`](SUBMISSION.md) and coding-agent logging rules in [`AGENTS.md`](AGENTS.md).
