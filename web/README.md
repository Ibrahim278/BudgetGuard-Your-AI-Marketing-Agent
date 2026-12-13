# SpendGuard web app

A Next.js frontend over the SpendGuard agent. The Python agent in `../code/agent` does all
planning; `../api/index.py` wraps it in a small FastAPI service, and this app calls that
service through a same-origin rewrite at `/api/py/*`.

```
browser ──> Next.js (web/)  ──/api/py/*──>  FastAPI (api/index.py)  ──>  code/agent + dataset/
```

## Pages

| Page | What it shows |
| --- | --- |
| `/` | What SpendGuard does, headline results, all 30 clients |
| `/clients/[id]` | Brief, budget, creatives (images, carousels, videos), every budget request |
| `/cases/[id]` | Budget split chart, rationale, options considered, A/B tests and proposed tests, creative recommendations, evaluator checks, cited evidence and the tool trace. **What-if controls** re-plan live when you change the budget, guardrail limit or evidence cutoff |
| `/review` | Every client on one page: funded, unallocated, closest to limit, pending |
| `/workspace` | Your own clients, CSV upload, ad platform connections, team invites |
| `/alerts`, `/history` | In-app alerts; approvals, rejections and comments |
| `/signin` | Sign in, create a workspace or join one from an invite link |
| `/evaluation` | Evaluator verdicts on the 500 submitted plans and agreement with the 37 sample answers |

## Run locally

```bash
# terminal 1: API (from the repo root)
pip install -r requirements.txt uvicorn
uvicorn api.index:app --reload --port 8000     # docs at http://127.0.0.1:8000/api/py/docs

# terminal 2: web
cd web
npm install
npm run dev                                    # http://localhost:3000, proxies /api/py to :8000
```

## API

| Endpoint | |
| --- | --- |
| `GET /api/py/health` | counts, and whether the Claude layer is on |
| `GET /api/py/clients`, `/clients/{campaign_id}` | briefs, ads, requests |
| `GET /api/py/cases/{case_id}` | one request |
| `POST /api/py/plan` | `{case_id, budget_usd?, secondary_limit_pct?, as_of?}` → plan, trace, evaluator verdict and checks (about 7 ms, no model calls) |
| `POST /api/py/explain` | same body; Claude rewrites the text, allocations never change (opt-in, see below) |
| `GET /api/py/submission/{case_id}` | the row exactly as submitted in `output.csv` |
| `GET /api/py/evaluation` | evaluator summary over `output.csv` |
| `GET /api/py/media/{path}` | creative files from `dataset/media` |

## Deploy on Vercel

Deploy the repo as **two Vercel projects** from the same GitHub repository. This keeps the
hackathon files at the repo root untouched.

1. **API project.** Import the repo, keep *Root Directory* at the repo root, framework
   preset *Other*. `vercel.json` routes every request to `api/index.py` and bundles
   `dataset/`, `code/agent` and `output.csv` with the function. Check that
   `https://<api>.vercel.app/api/py/health` answers.
2. **Web project.** Import the same repo again, set *Root Directory* to `web` (framework
   Next.js is detected). Add the environment variable
   `SPENDGUARD_API_URL=https://<api>.vercel.app` and deploy. The rewrite is set at build
   time, so redeploy the web project if the API URL changes.

### Optional: live Claude explanations

Off by default, so a public demo never spends API credit. To turn it on, set these on the
**API** project:

| Variable | Value |
| --- | --- |
| `SPENDGUARD_WEB_LLM` | `on` |
| `SPENDGUARD_ANTHROPIC_API_KEY` (or `ANTHROPIC_API_KEY`) | your key |
| `SPENDGUARD_WEB_MODEL` | optional, default `claude-sonnet-5-5` |
| `SPENDGUARD_WEB_LLM_PER_HOUR` | optional, default 30 calls per warm instance |

A "Rewrite with Claude" button then appears on plans that are not already in the
submission (what-if scenarios and sample cases). The numbers lock from the agent still
applies: any figure not in the evidence sends the text back to the deterministic version.
