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
- **Budget review**: every client on one page, with funded and unallocated money, the
  option closest to its limit and the results still pending. Each client is shown on its
  newest request.
- **Ask what if**: type "what if returns must stay under 6%?". Claude turns it into a
  budget, limit or cutoff date (simple rules do it when Claude is off) and the planner
  does the maths.
- **Scenario comparison**: what-if plans side by side with the reason each amount moved.
  Every scenario has a link, and signed-in users can save them.
- **Confidence ranges**: 95% intervals on each limit metric and cost, as a warning. They
  never change the split.
- **Budget curve**: expected results at each budget and the point where extra money stops
  helping, assuming past efficiency repeats.
- **Exports**: a one-page PDF and a CSV of any plan or scenario.
- **Client explorer**: all 30 clients with their brief, budget, goal, guardrail and
  creatives (images, carousels and videos).
- **Plan view**: budget split chart, rationale, options considered with the reason each
  was funded or not, comparisons and proposed tests, creative recommendations, the
  evaluator's checks, cited evidence and the full tool trace.
- **What-if controls**: change the budget, the guardrail limit or the evidence cutoff and
  re-plan instantly (about 7 ms per plan, no model calls). Each scenario is re-scored
  by the evaluator.
- **Evaluation dashboard**: verdicts for all 500 scored plans and sample agreement.
- **Opt-in "Rewrite with Claude"**: off by default, rate limited, and the numbers lock
  still applies.

### Workspaces
Sign in to use your own data. Each workspace sees only its own clients.
- **Your clients**: fill in a brief, upload a CSV (there is a template) and get a plan
  from the same agent, scored by the same evaluator. Upload only the new numbers when a
  pending result arrives.
- **Approvals and history**: owners approve or reject a plan, anyone on the team can
  comment, and each entry records the split the server calculated.
- **Ad platform connections**: read-only results from Meta and Google Ads, plus a
  simulated feed for trying it out. Days that are still settling are skipped. Credentials
  are encrypted and never sent back to the browser.
- **Alerts**: in the app when results arrive or are overdue, a client is close to its
  limit, or new evidence changes a plan you approved.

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
├── spendguard/               web product: planning context, insights, accounts, imports, connectors, alerts, exports
├── dataset/                  briefs, SQLite tables, media, requests (input data)
├── docs/images/              screenshots
├── tests/                    API and workspace tests
├── web/                      Next.js frontend
│   ├── app/                  pages: /, /review, /clients/[id], /cases/[id], /evaluation, /workspace, /alerts, /history, /signin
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
uvicorn api.index:app --reload --port 8000     # interactive docs: http://127.0.0.1:8000/api/py/docs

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
| GET | `/api/py/portfolio` | Budget review: one row per client |
| POST | `/api/py/curve`, `/compare`, `/ask` | Budget curve, scenario comparison, plain-English what-if |
| GET | `/api/py/export/{case_id}.pdf` or `.csv` | Export a plan, with the same overrides as query parameters |
| POST | `/api/py/auth/signup`, `/auth/signin`, `/auth/signout` | Accounts, using a session cookie |
| various | `/api/py/workspace/clients`, `/scenarios`, `/activity`, `/connections`, `/alerts`, `/team` | Workspace data, signed in only |

The interactive docs at `/api/py/docs` list every endpoint and field.

## Deployment

SpendGuard deploys to [Vercel](https://vercel.com) as two projects from this one repository.

1. **API**: import the repo with *Root Directory* at the repo root and the framework
   preset *Other*. [`vercel.json`](vercel.json) sends every request to `api/index.py`
   and bundles the dataset and agent code with the function. Check
   `https://<api>.vercel.app/api/py/health`.
2. **Web**: import the repo again with *Root Directory* `web` (Next.js is detected) and
   set `SPENDGUARD_API_URL=https://<api>.vercel.app`. The rewrite is fixed at build time,
   so redeploy the web project if the API URL changes.

### Workspace settings

The demo works without these. Accounts need them on the API project:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | a Postgres connection string. Without it, accounts are switched off on Vercel; locally a SQLite file in `.data/` is used |
| `SPENDGUARD_SECRET_KEY` | a long random string that encrypts ad platform credentials. Changing it means reconnecting accounts |
| `CRON_SECRET` | a long random string. Vercel sends it to the daily job that syncs connections and checks alerts |
| `META_API_VERSION`, `GOOGLE_ADS_API_VERSION` | optional, default `v26.0` and `v26` |

Not built yet: password reset, email verification, email or Slack alerts, and billing.

### Optional Claude explanations and questions

Off by default, so a public demo never spends API credit. Set these on the API project:

| Variable | Value |
| --- | --- |
| `SPENDGUARD_WEB_LLM` | `on` |
| `SPENDGUARD_ANTHROPIC_API_KEY` or `ANTHROPIC_API_KEY` | your key |
| `SPENDGUARD_WEB_MODEL` | optional, default `claude-sonnet-5-5` |
| `SPENDGUARD_WEB_LLM_PER_HOUR` | optional, default 30 calls per warm instance |

More detail: [`web/README.md`](web/README.md).

## Testing and CI

```bash
python3 -m pytest -q tests                  # API tests
cd web && npm run lint && npm run build     # frontend checks
```

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the API
tests, re-runs the agent on the 37 sample requests without any model calls and fails if
any exact match is lost, and lints and builds the frontend.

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
