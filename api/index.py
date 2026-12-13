"""SpendGuard web API.

Planning endpoints for the demo dataset and for clients a workspace has added.
The agent and evaluator in code/ are imported unchanged, so the hackathon
outputs stay reproducible. Workspace endpoints live in spendguard/workspace.py.

Run locally:  uvicorn api.index:app --reload --port 8000
On Vercel this file is deployed as a Python serverless function.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from spendguard.core import (CODE, DATASET, ad_view, apply_overrides, brief_summary, build_row, case_summary,  # noqa: E402
                             demo_context, evaluator_module, media_list, plan_response)
from spendguard.workspace import resolve_case, router as workspace_router, visible_client_ids  # noqa: E402
from spendguard import ask as ask_mod, export as export_mod, insights  # noqa: E402
from spendguard.db import DatabaseUnavailable  # noqa: E402
from agent.enrich import enrich_row  # noqa: E402
from agent.llm import LLM  # noqa: E402


app = FastAPI(title="SpendGuard API", version="0.2.0", docs_url="/api/py/docs", openapi_url="/api/py/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])
router = APIRouter(prefix="/api/py")


# -- optional Claude layer --------------------------------------------------
# Off unless SPENDGUARD_WEB_LLM=on *and* an API key is set, so a public deploy
# never spends API credit by accident. Answers are cached, and calls are rate limited.
WEB_LLM_ON = os.environ.get("SPENDGUARD_WEB_LLM", "off").lower() == "on"
WEB_MODEL = os.environ.get("SPENDGUARD_WEB_MODEL", "claude-sonnet-5-5")
WEB_LLM_PER_HOUR = int(os.environ.get("SPENDGUARD_WEB_LLM_PER_HOUR", "30"))
_llm_calls: list[float] = []
_llm_lock = threading.Lock()


@lru_cache(maxsize=1)
def web_llm() -> LLM:
    if not WEB_LLM_ON:
        return LLM(mode="off")
    cache = Path(os.environ.get("SPENDGUARD_WEB_LLM_CACHE", Path(tempfile.gettempdir()) / "spendguard_llm_cache"))
    return LLM(mode="auto", model=WEB_MODEL, effort="low", cache_dir=cache)


def _take_llm_slot() -> bool:
    now = time.time()
    with _llm_lock:
        _llm_calls[:] = [t for t in _llm_calls if now - t < 3600]
        if len(_llm_calls) >= WEB_LLM_PER_HOUR:
            return False
        _llm_calls.append(now)
        return True


@router.get("/health")
def health() -> dict:
    ctx = demo_context()
    s = ctx.store
    return {"ok": True, "clients": len(s.briefs), "cases": len(ctx.requests), "ads": len(s.ads),
            "llm": {"enabled": web_llm().enabled, "model": WEB_MODEL if web_llm().enabled else None}}


@router.get("/clients")
def clients() -> list[dict]:
    ctx = demo_context()
    s, reqs = ctx.store, ctx.requests.values()
    out = []
    for cid, b in sorted(s.briefs.items(), key=lambda kv: kv[1]["brand"].lower()):
        ads = [a for a in s.ads.values() if a["campaign_id"] == cid]
        out.append({**brief_summary(b),
                    "ad_count": len(ads),
                    "case_count": sum(1 for r in reqs if r["campaign_id"] == cid),
                    "thumbnail": next((m for a in sorted(ads, key=lambda a: a["ad_id"]) for m in media_list(a)
                                       if m.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))),
                                      next((m for a in ads for m in media_list(a)), None))})
    return out


@router.get("/clients/{campaign_id}")
def client(campaign_id: str, request: Request) -> dict:
    ctx = resolve_case(campaign_id, request, by_client=True)
    s = ctx.store
    b = s.briefs[campaign_id]
    ads = sorted((a for a in s.ads.values() if a["campaign_id"] == campaign_id), key=lambda a: a["ad_id"])
    cases = [case_summary(r) for r in ctx.requests.values() if r["campaign_id"] == campaign_id]
    return {**b, "ads": [ad_view(a) for a in ads], "cases": sorted(cases, key=lambda c: int(c["case_id"].split("_")[1]))}


@router.get("/cases/{case_id}")
def case(case_id: str, request: Request) -> dict:
    return resolve_case(case_id, request).requests[case_id]


DATE = r"^\d{4}-\d{2}-\d{2}$"


class Overrides(BaseModel):
    budget_usd: float | None = Field(None, ge=0, le=10_000_000, allow_inf_nan=False)
    secondary_limit_pct: float | None = Field(None, ge=0, le=100, allow_inf_nan=False)
    as_of: str | None = Field(None, pattern=DATE)


class PlanRequest(Overrides):
    case_id: str


class NamedScenario(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    overrides: Overrides = Overrides()


class CompareRequest(BaseModel):
    case_id: str
    scenarios: list[NamedScenario] = Field(min_length=1, max_length=5)


class AskRequest(BaseModel):
    case_id: str
    text: str = Field(min_length=3, max_length=500)


@router.post("/plan")
def plan(body: PlanRequest, request: Request) -> dict[str, Any]:
    """Run the deterministic planner for a case, with optional what-if overrides."""
    ctx = resolve_case(body.case_id, request)
    req, used = apply_overrides(ctx.requests[body.case_id], body.model_dump())
    return plan_response(ctx, req, used)


@router.post("/curve")
def curve(body: PlanRequest, request: Request) -> dict[str, Any]:
    """Expected result at a range of budgets, if each option repeats its past efficiency."""
    ctx = resolve_case(body.case_id, request)
    req, _ = apply_overrides(ctx.requests[body.case_id], body.model_dump())
    return insights.budget_curve(ctx, req)


@router.post("/compare")
def compare(body: CompareRequest, request: Request) -> dict[str, Any]:
    ctx = resolve_case(body.case_id, request)
    return insights.compare(ctx, ctx.requests[body.case_id], [s.model_dump() for s in body.scenarios])


@router.post("/ask")
def ask(body: AskRequest, request: Request) -> dict[str, Any]:
    """Turn a plain-English what-if into scenario values. The planner still does the maths."""
    ctx = resolve_case(body.case_id, request)
    llm = web_llm()
    use = llm if llm.enabled and _take_llm_slot() else None
    try:
        return ask_mod.interpret(body.text, ctx.requests[body.case_id], use)
    except ask_mod.NotUnderstood as exc:
        raise HTTPException(422, str(exc)) from None


@lru_cache(maxsize=1)
def _demo_portfolio() -> list[dict]:
    return insights.portfolio_rows(demo_context())


@router.get("/portfolio")
def portfolio(request: Request) -> dict[str, Any]:
    """One row per client, planned on its newest request."""
    own = []
    for cid in visible_client_ids(request):
        own += insights.portfolio_rows(resolve_case(cid, request, by_client=True))
    return {"rule": "Each client is shown on its newest budget request.", "own": own, "demo": _demo_portfolio()}


@router.get("/export/{case_id}.{ext}")
def export(case_id: str, ext: str, request: Request, budget_usd: float | None = Query(None, ge=0, le=10_000_000),
           secondary_limit_pct: float | None = Query(None, ge=0, le=100), as_of: str | None = Query(None, pattern=DATE)):
    if ext not in ("csv", "pdf"):
        raise HTTPException(404, "Choose csv or pdf.")
    ctx = resolve_case(case_id, request)
    req, used = apply_overrides(ctx.requests[case_id], {"budget_usd": budget_usd, "secondary_limit_pct": secondary_limit_pct, "as_of": as_of})
    data = plan_response(ctx, req, used)
    content: str | bytes = export_mod.to_csv(data) if ext == "csv" else export_mod.to_pdf(data)
    return Response(content, media_type="text/csv; charset=utf-8" if ext == "csv" else "application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{export_mod.filename(ctx, data, ext)}"', "Cache-Control": "no-store"})


@router.post("/explain")
def explain(body: PlanRequest, request: Request) -> dict[str, Any]:
    """Same plan, with Claude rewriting the text. Allocations never change (numbers lock in agent.llm)."""
    ctx = resolve_case(body.case_id, request)
    llm = web_llm()
    if not llm.enabled:
        raise HTTPException(503, f"Claude layer is off ({llm.reason or 'SPENDGUARD_WEB_LLM is not on'})")
    if not _take_llm_slot():
        raise HTTPException(429, "Hourly Claude budget for this demo is used up; try again later")
    req, overrides = apply_overrides(ctx.requests[body.case_id], body.model_dump())
    res = build_row(ctx.store, req)
    before = json.dumps(res["row"]["allocations_json"], sort_keys=True)
    usage0 = dict(llm.usage)
    res = enrich_row(llm, res)
    usage = {k: llm.usage.get(k, 0) - usage0.get(k, 0) for k in llm.usage}
    assert json.dumps(res["row"]["allocations_json"], sort_keys=True) == before
    out = plan_response(ctx, req, overrides, res)
    out["llm"] = {"model": llm.model, "usage": usage, "cost_usd": llm.cost_usd(usage)}
    return out


@router.get("/submission/{case_id}")
def submission_row(case_id: str) -> dict:
    """The row exactly as submitted (Claude-enriched output.csv), for comparison."""
    for name in ["output.csv"]:
        path = ROOT / name
        if path.exists():
            with open(path, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    if r["case_id"] == case_id:
                        return {k: (json.loads(v) if k.endswith("_json") else v) for k, v in r.items()}
    raise HTTPException(404, "case not in submission")


MEDIA_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
               ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime"}


@router.get("/media/{path:path}")
def media(path: str):
    full = (DATASET / path).resolve()
    if not str(full).startswith(str((DATASET / "media").resolve())) or not full.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(full, media_type=MEDIA_TYPES.get(full.suffix.lower(), "application/octet-stream"),
                        headers={"Cache-Control": "public, max-age=86400"})


@lru_cache(maxsize=1)
def _evaluation_summary() -> dict:
    mod = evaluator_module()
    results = mod.run_eval(DATASET / "marketing_requests.csv", ROOT / "output.csv",
                           CODE / "traces" / "marketing_requests_traces.jsonl")
    gold = mod.gold_agreement(CODE / "evaluation" / "sample_run_output.csv", DATASET / "sample_output.csv")
    verdicts: dict[str, int] = {}
    areas: dict[str, dict[str, int]] = {}
    for r in results:
        verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
        for area, _name, ok, _d in r["checks"]:
            a = areas.setdefault(area, {"passed": 0, "total": 0})
            a["total"] += 1
            a["passed"] += bool(ok)
    return {
        "cases": len(results),
        "verdicts": verdicts,
        "areas": areas,
        "sample_gold": {k: gold[k] for k in ["cases", "alloc_exact", "unalloc_exact", "funded_set_exact", "analyzed_match", "proposed_match"]},
        "per_case": [{"case_id": r["case_id"], "verdict": r["verdict"],
                      "failed": [n for _a, n, ok, _d in r["checks"] if not ok]} for r in results],
    }


@router.get("/evaluation")
def evaluation_summary() -> dict:
    """Evaluator verdicts over the submitted output.csv plus sample gold agreement."""
    return _evaluation_summary()


app.include_router(router)
app.include_router(workspace_router)


@app.exception_handler(DatabaseUnavailable)
def database_unavailable(_request: Request, exc: DatabaseUnavailable):
    return JSONResponse({"detail": str(exc)}, status_code=503)
