"""BudgetGuard web API.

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
from agent.analysis import analyze_comparison  # noqa: E402
from agent.tools import DataStore, Tools, Trace, load_requests  # noqa: E402

sys.path.insert(0, str(ROOT))
from server import ask as asker, insights  # noqa: E402
from server import evidence as evidence_mod  # noqa: E402
from server import export as exporter  # noqa: E402
from server import uploads as uploader  # noqa: E402
from server.accounts import make_router  # noqa: E402
from server.workspaces import make_router as make_workspace_router  # noqa: E402


def _load_evaluator():
    spec = importlib.util.spec_from_file_location("spendguard_eval", CODE / "evaluation" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


app = FastAPI(title="BudgetGuard API", version="0.1.0", docs_url="/api/py/docs", openapi_url="/api/py/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])
router = APIRouter(prefix="/api/py")

# Read-only views of the bundled dataset change only on deploy: let the CDN cache them.
CACHEABLE = ("/api/py/clients", "/api/py/cases", "/api/py/portfolio", "/api/py/ab-tests", "/api/py/evaluation",
             "/api/py/submission/", "/api/py/media/", "/api/py/uploads/template")


@app.middleware("http")
async def cache_headers(request, call_next):
    response = await call_next(request)
    if request.method == "GET" and response.status_code == 200 and request.url.path.startswith(CACHEABLE):
        response.headers.setdefault("Cache-Control", "public, max-age=300, s-maxage=86400, stale-while-revalidate=604800")
    return response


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


@router.get("/health/db")
def health_db() -> dict:
    """Touches the database so the free Supabase project stays awake (see .github/workflows/keep-supabase-awake.yml)."""
    from server import db
    try:
        return db.ping()
    except Exception as e:   # report, don't leak the connection string
        raise HTTPException(503, f"database unreachable: {type(e).__name__}") from None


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
    evidence_guard: bool = False   # cap ads with thin evidence (product rule; off for the HackerRank requests)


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
    if body.evidence_guard:
        req["evidence_policy"] = insights.evidence_policy()
        overrides["evidence_guard"] = True
    return req, overrides


def _respond(req: dict, overrides: dict, res: dict) -> dict[str, Any]:
    row = res["row"]
    # score the live plan with the same evaluator used for the submission
    mod, raw = evaluator()
    ev = mod.evaluate_case(raw, req, row_to_csv(row), res["trace"], set(requests_by_id()), risk=True)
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
        "confidence": insights.annotate_confidence(row),
        "expected": insights.expected_results(row),
        **_evidence_and_freshness(s, req, row, {"verdict": ev["verdict"],
                                                "checks": [{"area": a, "name": n, "ok": ok, "detail": d} for a, n, ok, d in ev["checks"]]}),
    }


def _evidence_and_freshness(data_store, req: dict, row: dict, evaluation: dict, loud: bool = False, settle_days: int = 0) -> dict:
    """Evidence beside each option, and a check that a funded ad's guardrail data matches its outcomes.
    Your own data (loud=True): a stale or partial guardrail FAILs the plan. Demo cases: a warning, so the
    HackerRank plans stay comparable with their submitted verdicts."""
    ev_rows = evidence_mod.evidence_rows(data_store, req, row)
    stale = evidence_mod.stale_funded(ev_rows)
    checks = evaluation["checks"] + [{"area": "Decision", "name": "guardrail data covers the same deliveries and dates as the outcomes",
                                      "ok": not stale, "detail": "; ".join(stale)}]
    young = []
    if settle_days:   # own data only: re-read the window from the records the plan used
        young = evidence_mod.unsettled_funded(ev_rows, settle_days)
        checks.append({"area": "Decision", "name": f"funded ads' guardrail counts had at least {settle_days} days to arrive",
                       "ok": not young, "detail": "; ".join(young)})
    verdict = evaluation["verdict"]
    if stale or young:
        verdict = "FAIL" if loud else ("PASS_WITH_WARNINGS" if verdict == "PASS" else verdict)
    return {"evidence": ev_rows, "evaluation": {"verdict": verdict, "checks": checks}}


@router.post("/plan")
def plan(body: PlanRequest) -> dict[str, Any]:
    """Run the deterministic planner for a case, with optional what-if overrides."""
    req, overrides = _apply(body)
    return _respond(req, overrides, build_row(store(), req))


@router.post("/export/{fmt}")
def export_plan(fmt: str, body: PlanRequest) -> Response:
    """The plan (with any what-if overrides) as a one-page client PDF or a spreadsheet-safe CSV."""
    return exporter.response(plan(body), fmt)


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


# -- product endpoints ---------------------------------------------------------
@lru_cache(maxsize=1)
def _verdicts() -> dict[str, str]:
    return {r["case_id"]: r["verdict"] for r in _evaluation_summary()["per_case"]}


@router.get("/cases")
def cases() -> list[dict]:
    """Every request (scored and sample) with its client and submitted verdict, for search and filters."""
    s, verdicts = store(), _verdicts()
    out = []
    for r in requests_by_id().values():
        b = s.briefs.get(r["campaign_id"], {})
        out.append({**_case_summary(r), "brand": b.get("brand"), "verdict": verdicts.get(r["case_id"])})
    return sorted(out, key=lambda c: int(c["case_id"].split("_")[1]))


@lru_cache(maxsize=1)
def _portfolio() -> dict:
    s, verdicts = store(), _verdicts()
    latest: dict[str, dict] = {}
    for r in requests_by_id().values():
        if r["split"] != "test":
            continue
        cur = latest.get(r["campaign_id"])
        key = (r["as_of"], int(r["case_id"].split("_")[1]))
        if cur is None or key > (cur["as_of"], int(cur["case_id"].split("_")[1])):
            latest[r["campaign_id"]] = r
    rows = []
    for cid, req in latest.items():
        plan_row = build_row(s, req)["row"]
        rows.append(insights.portfolio_row(s.briefs[cid], req, plan_row, verdicts.get(req["case_id"], "n/a")))
    rows.sort(key=lambda r: r["brand"].lower())
    reasons: dict[str, int] = {}
    for r in rows:
        for k, v in r["exclusions"].items():
            reasons[k] = reasons.get(k, 0) + v
    tight = [r for r in rows if r["min_cushion_pts"] is not None]
    return {
        "rule": "Each client is represented by its most recent scored budget request.",
        "totals": {"clients": len(rows), "budget_usd": round(sum(r["budget_usd"] for r in rows), 2),
                   "funded_usd": round(sum(r["funded_usd"] for r in rows), 2),
                   "unallocated_usd": round(sum(r["unallocated_usd"] for r in rows), 2),
                   "pending_results": sum(r["pending_results"] for r in rows),
                   "expected_outcomes": round(sum(r["expected_outcomes"] for r in rows), 1)},
        "top_exclusions": sorted(reasons.items(), key=lambda kv: -kv[1])[:8],
        "closest_to_limit": sorted(tight, key=lambda r: r["min_cushion_pts"])[:5],
        "clients": rows,
    }


@router.get("/portfolio")
def portfolio() -> dict:
    """Budget review across all clients."""
    return _portfolio()


class CurveRequest(PlanRequest):
    points: int = Field(24, ge=4, le=60)


@router.post("/curve")
def curve(body: CurveRequest) -> dict:
    """Budget sensitivity: re-plan over a sweep of budgets with the other overrides held."""
    req, _ = _apply(body)

    def plan_at(b: float) -> dict:
        return build_row(store(), {**req, "budget_usd": f"{b:g}"})["row"]

    pts = insights.budget_curve(plan_at, float(req["budget_usd"] or 0), body.points)
    return {"case_id": req["case_id"], "budget_usd": float(req["budget_usd"] or 0), "points": pts,
            "saturation_budget_usd": insights.saturation_point(pts)}


@lru_cache(maxsize=1)
def _ab_index() -> dict[str, dict]:
    """Every completed A/B test, analyzed with the event and metric of a request that covers it."""
    s = store()
    req_by_scope: dict[str, dict] = {}
    for r in requests_by_id().values():
        for sc in s.scopes_by_case.get(r["case_id"], []):
            req_by_scope.setdefault(sc["scope_id"], r)
    out = {}
    for comp_id, rows in sorted(s.ab_by_comparison.items()):
        dl = [s.deliveries.get(r["delivery_id"]) for r in rows]
        req = next((req_by_scope.get(d["scope_id"]) for d in dl if d and d["scope_id"] in req_by_scope), None)
        if not req:
            continue
        t = Tools(s, Trace(comp_id), "9999-12-31")
        try:
            a = analyze_comparison(t, {"comparison_id": comp_id, "rows": rows}, req)
        except Exception:  # pragma: no cover - malformed test rows are skipped
            continue
        first = dl[0] or {}
        scope = s.scopes.get(first.get("scope_id"), {})
        arms = []
        for ar in a["arms"]:
            ad = s.ads.get(ar["ads"][0]) if ar["ads"] else None
            arms.append({**{k: ar[k] for k in ["arm_id", "ads", "spend", "outcomes", "cpo", "secondary_rate", "meets_limit", "pending"]},
                         "ad": _ad_view(ad) if ad else None})
        best = min((x for x in arms if x["cpo"] and x["meets_limit"]), key=lambda x: x["cpo"], default=None)
        lift = None
        if len(arms) == 2 and arms[0]["cpo"] and arms[1]["cpo"]:
            lift = round(100 * (arms[0]["cpo"] - arms[1]["cpo"]) / arms[0]["cpo"], 1)
        out[comp_id] = {
            "comparison_id": comp_id, "campaign_id": req["campaign_id"], "brand": s.briefs.get(req["campaign_id"], {}).get("brand"),
            "market": scope.get("region") or scope.get("country"), "platform": scope.get("platform"),
            "success_event": req["success_event"], "secondary_metric": req["secondary_metric"],
            "secondary_operator": req["secondary_operator"], "secondary_limit_pct": req["secondary_limit_pct"],
            "varied": a["varied"], "held_fixed": a["held_fixed"], "isolated": a["isolated"], "randomized": a["randomized"],
            "reported_on": a["reported_on"], "arms": arms, "winner": best["arm_id"] if best else None,
            "cost_change_pct": lift,
        }
    return out


class AskRequest(BaseModel):
    question: str = Field(..., min_length=8, max_length=2000)
    campaign_id: str | None = None


@router.post("/ask")
def ask(body: AskRequest) -> dict[str, Any]:
    """Plan a question typed in plain English. Claude reads it when enabled; rules otherwise."""
    s = store()
    parsed, parser = None, "rules"
    llm = web_llm()
    if llm.enabled and _take_llm_slot():
        parsed = asker.parse_with_claude(llm, body.question, s.briefs)
        parser = "claude" if parsed else "rules"
    if parsed is None:
        parsed = asker.parse_rules(body.question, s.briefs)
    if body.campaign_id:
        parsed["campaign_id"] = body.campaign_id
    if not parsed.get("campaign_id") or parsed["campaign_id"] not in s.briefs:
        raise HTTPException(422, "Name a client in the question (for example Nike or Starbucks), or pick one.")
    base = asker.base_request(parsed["campaign_id"], list(requests_by_id().values()))
    if not base:
        raise HTTPException(422, "No approved markets on file for that client yet.")
    req = {**base, "question": parsed.get("restated_question") or body.question}
    overrides: dict[str, Any] = {}
    if parsed.get("budget_usd") is not None:
        req["budget_usd"] = f"{float(parsed['budget_usd']):g}"
        overrides["budget_usd"] = float(parsed["budget_usd"])
    if parsed.get("secondary_limit_pct") is not None and req.get("secondary_metric"):
        req["secondary_limit_pct"] = f"{float(parsed['secondary_limit_pct']):g}"
        overrides["secondary_limit_pct"] = float(parsed["secondary_limit_pct"])
    if parsed.get("as_of"):
        req["as_of"] = parsed["as_of"]
        overrides["as_of"] = parsed["as_of"]
    out = _respond(req, overrides, build_row(s, req))
    out["ask"] = {"parser": parser, "parsed": parsed, "based_on": base["case_id"], "original_question": body.question}
    return out


@router.get("/ab-tests")
def ab_tests() -> list[dict]:
    return list(_ab_index().values())


def _plan_dict(body: dict, _unused: dict | None = None) -> dict:
    return plan(PlanRequest(**body))


def _plan_upload(brief: dict, rows: list[dict], overrides: dict) -> dict:
    """Run the unchanged planner on uploaded data materialized as a dataset."""
    up_dir = uploader.dataset_for(brief, rows)
    up_store = DataStore(up_dir)
    req = uploader.request_for(brief, overrides.get("budget_usd"), overrides.get("secondary_limit_pct"), overrides.get("as_of"))
    if overrides.get("evidence_guard", True):   # on for your own clients; off only if you turn it off
        req["evidence_policy"] = insights.evidence_policy()
    res = build_row(up_store, req)
    row = res["row"]
    checked = _evidence_and_freshness(up_store, req, row, _evaluate_on(up_dir, req, row, res["trace"]), loud=True,
                                      settle_days=int(brief.get("settle_days", uploader.SETTLE_DAYS)))
    # Everything above works on ids; from here the text is for people, so it uses the ads' names.
    names = {i: a["ad_name"] for i, a in up_store.ads.items()}
    row = {**row, **{k: uploader.with_names(row[k], names) for k in
                     ("rationale", "evidence_refs_json", "comparisons_json", "creative_recommendations_json") if k in row}}
    scope_ids = {m["scope"]["scope_id"] for m in row["decision_metrics_json"]} | {a["scope"]["scope_id"] for a in row["allocations_json"]}
    return {"request": req, "overrides": overrides, "client": {"brand": brief["brand"], "campaign_id": req["campaign_id"]},
            "scopes": {i: up_store.scopes[i] for i in scope_ids if i in up_store.scopes},
            "ads": {a["ad_variant_id"]: _ad_view(up_store.ads[a["ad_variant_id"]]) for a in row["decision_metrics_json"] if a["ad_variant_id"] in up_store.ads},
            "plan": row, "trace": res["trace"], "confidence": insights.annotate_confidence(row),
            "expected": insights.expected_results(row),
            "settling": {k: v for k, v in uploader.settling(brief, rows).items() if k != "rows"},
            **checked}


def _evaluate_on(data_dir: Path, req: dict, row: dict, trace: dict) -> dict:
    mod, _ = evaluator()
    ev = mod.evaluate_case(mod.Raw(data_dir), req, row_to_csv(row), trace, {req["case_id"]}, risk=True)
    return {"verdict": ev["verdict"], "checks": [{"area": a, "name": n, "ok": ok, "detail": d} for a, n, ok, d in ev["checks"]]}


app.include_router(router)
app.include_router(make_router(_plan_dict, _portfolio, _plan_upload))
app.include_router(make_workspace_router())
