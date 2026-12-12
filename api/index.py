"""SpendGuard web API.

A thin FastAPI layer over the hackathon agent in code/agent. It imports the
agent and evaluator read-only and never writes submission files, so the
hackathon outputs stay reproducible.

Run locally:  uvicorn api.index:app --reload --port 8000
On Vercel this file is deployed as a Python serverless function.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "code"
DATASET = ROOT / "dataset"
sys.path.insert(0, str(CODE))

from agent.enrich import enrich_row  # noqa: E402
from agent.llm import LLM  # noqa: E402
from agent.report import build_row, row_to_csv  # noqa: E402
from agent.tools import DataStore, load_requests  # noqa: E402


def _load_evaluator():
    spec = importlib.util.spec_from_file_location("spendguard_eval", CODE / "evaluation" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


app = FastAPI(title="SpendGuard API", version="0.1.0", docs_url="/api/py/docs", openapi_url="/api/py/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])
router = APIRouter(prefix="/api/py")


# -- shared state (loaded once per warm function) ----------------------------
@lru_cache(maxsize=1)
def store() -> DataStore:
    return DataStore(DATASET)


@lru_cache(maxsize=1)
def evaluator():
    mod = _load_evaluator()
    return mod, mod.Raw(DATASET)


@lru_cache(maxsize=1)
def requests_by_id() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for name, split in [("marketing_requests.csv", "test"), ("sample_marketing_requests.csv", "sample")]:
        for r in load_requests(DATASET / name):
            out.setdefault(r["case_id"], {**r, "split": split})
    return out


def _media_list(ad: dict) -> list[str]:
    return [m.strip() for m in (ad.get("media_path") or "").splitlines() if m.strip()]


def _ad_view(ad: dict) -> dict:
    return {**ad, "media": _media_list(ad)}


def _brief_summary(b: dict) -> dict:
    return {k: v for k, v in b.items() if k != "text"}


def _case_summary(r: dict) -> dict:
    return {k: r[k] for k in ["case_id", "campaign_id", "question", "as_of", "budget_usd", "objective",
                              "success_event", "secondary_metric", "secondary_operator", "secondary_limit_pct", "split"]}


# -- endpoints --------------------------------------------------------------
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
    s = store()
    return {"ok": True, "clients": len(s.briefs), "cases": len(requests_by_id()), "ads": len(s.ads),
            "llm": {"enabled": web_llm().enabled, "model": WEB_MODEL if web_llm().enabled else None}}


@router.get("/clients")
def clients() -> list[dict]:
    s = store()
    reqs = requests_by_id().values()
    out = []
    for cid, b in sorted(s.briefs.items(), key=lambda kv: kv[1]["brand"].lower()):
        ads = [a for a in s.ads.values() if a["campaign_id"] == cid]
        out.append({**_brief_summary(b),
                    "ad_count": len(ads),
                    "case_count": sum(1 for r in reqs if r["campaign_id"] == cid),
                    "thumbnail": next((m for a in sorted(ads, key=lambda a: a["ad_id"]) for m in _media_list(a)
                                       if m.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))),
                                      next((m for a in ads for m in _media_list(a)), None))})
    return out


@router.get("/clients/{campaign_id}")
def client(campaign_id: str) -> dict:
    s = store()
    b = s.briefs.get(campaign_id)
    if not b:
        raise HTTPException(404, "unknown campaign")
    ads = sorted((a for a in s.ads.values() if a["campaign_id"] == campaign_id), key=lambda a: a["ad_id"])
    cases = [_case_summary(r) for r in requests_by_id().values() if r["campaign_id"] == campaign_id]
    return {**b, "ads": [_ad_view(a) for a in ads], "cases": sorted(cases, key=lambda c: int(c["case_id"].split("_")[1]))}


@router.get("/cases/{case_id}")
def case(case_id: str) -> dict:
    r = requests_by_id().get(case_id)
    if not r:
        raise HTTPException(404, "unknown case")
    return r


class PlanRequest(BaseModel):
    case_id: str
    budget_usd: float | None = Field(None, ge=0, le=10_000_000)
    secondary_limit_pct: float | None = Field(None, ge=0, le=100)
    as_of: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def _apply(body: PlanRequest) -> tuple[dict, dict]:
    base = requests_by_id().get(body.case_id)
    if not base:
        raise HTTPException(404, "unknown case")
    req = dict(base)
    overrides = {}
    if body.budget_usd is not None:
        req["budget_usd"] = f"{body.budget_usd:g}"
        overrides["budget_usd"] = body.budget_usd
    if body.secondary_limit_pct is not None:
        req["secondary_limit_pct"] = f"{body.secondary_limit_pct:g}"
        overrides["secondary_limit_pct"] = body.secondary_limit_pct
    if body.as_of is not None:
        req["as_of"] = body.as_of
        overrides["as_of"] = body.as_of
    return req, overrides


def _respond(req: dict, overrides: dict, res: dict) -> dict[str, Any]:
    row = res["row"]
    # score the live plan with the same evaluator used for the submission
    mod, raw = evaluator()
    ev = mod.evaluate_case(raw, req, row_to_csv(row), res["trace"], set(requests_by_id()))
    s = store()
    scope_ids = {sc["scope_id"] for sc in s.scopes_by_case.get(req["case_id"], [])}
    ad_ids = {m["ad_variant_id"] for m in row["decision_metrics_json"]} | {a["ad_variant_id"] for a in row["allocations_json"]}
    for m in row["decision_metrics_json"] + row["allocations_json"]:
        scope_ids.add(m["scope"]["scope_id"])
    brief = s.briefs.get(req["campaign_id"], {})
    return {
        "request": req,
        "overrides": overrides,
        "client": _brief_summary(brief) if brief else None,
        "scopes": {i: s.scopes[i] for i in sorted(scope_ids) if i in s.scopes},
        "ads": {i: _ad_view(s.ads[i]) for i in sorted(ad_ids) if i in s.ads},
        "plan": row,
        "trace": res["trace"],
        "evaluation": {"verdict": ev["verdict"],
                       "checks": [{"area": a, "name": n, "ok": ok, "detail": d} for a, n, ok, d in ev["checks"]]},
    }


@router.post("/plan")
def plan(body: PlanRequest) -> dict[str, Any]:
    """Run the deterministic planner for a case, with optional what-if overrides."""
    req, overrides = _apply(body)
    return _respond(req, overrides, build_row(store(), req))


@router.post("/explain")
def explain(body: PlanRequest) -> dict[str, Any]:
    """Same plan, with Claude rewriting the text. Allocations never change (numbers lock in agent.llm)."""
    llm = web_llm()
    if not llm.enabled:
        raise HTTPException(503, f"Claude layer is off ({llm.reason or 'SPENDGUARD_WEB_LLM is not on'})")
    if not _take_llm_slot():
        raise HTTPException(429, "Hourly Claude budget for this demo is used up; try again later")
    req, overrides = _apply(body)
    res = build_row(store(), req)
    before = json.dumps(res["row"]["allocations_json"], sort_keys=True)
    usage0 = dict(llm.usage)
    res = enrich_row(llm, res)
    usage = {k: llm.usage.get(k, 0) - usage0.get(k, 0) for k in llm.usage}
    assert json.dumps(res["row"]["allocations_json"], sort_keys=True) == before
    out = _respond(req, overrides, res)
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
    mod, _ = evaluator()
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
