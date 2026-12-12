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
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "code"
DATASET = ROOT / "dataset"
sys.path.insert(0, str(CODE))

from agent.report import build_row, row_to_csv  # noqa: E402
from agent.tools import DataStore, load_requests  # noqa: E402


def _load_evaluator():
    spec = importlib.util.spec_from_file_location("spendguard_eval", CODE / "evaluation" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


app = FastAPI(title="SpendGuard API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])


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


def _brief_summary(b: dict) -> dict:
    return {k: v for k, v in b.items() if k != "text"}


def _case_summary(r: dict) -> dict:
    return {k: r[k] for k in ["case_id", "campaign_id", "question", "as_of", "budget_usd", "objective",
                              "success_event", "secondary_metric", "secondary_operator", "secondary_limit_pct", "split"]}


# -- endpoints --------------------------------------------------------------
@app.get("/api/health")
def health() -> dict:
    s = store()
    return {"ok": True, "clients": len(s.briefs), "cases": len(requests_by_id()), "ads": len(s.ads)}


@app.get("/api/clients")
def clients() -> list[dict]:
    s = store()
    reqs = requests_by_id().values()
    out = []
    for cid, b in sorted(s.briefs.items(), key=lambda kv: kv[1]["brand"].lower()):
        ads = [a for a in s.ads.values() if a["campaign_id"] == cid]
        out.append({**_brief_summary(b),
                    "ad_count": len(ads),
                    "case_count": sum(1 for r in reqs if r["campaign_id"] == cid),
                    "thumbnail": next((a["media_path"] for a in ads if (a.get("media_path") or "").lower().endswith((".jpg", ".jpeg", ".png", ".webp"))), None)})
    return out


@app.get("/api/clients/{campaign_id}")
def client(campaign_id: str) -> dict:
    s = store()
    b = s.briefs.get(campaign_id)
    if not b:
        raise HTTPException(404, "unknown campaign")
    ads = sorted((a for a in s.ads.values() if a["campaign_id"] == campaign_id), key=lambda a: a["ad_id"])
    cases = [_case_summary(r) for r in requests_by_id().values() if r["campaign_id"] == campaign_id]
    return {**b, "ads": ads, "cases": sorted(cases, key=lambda c: int(c["case_id"].split("_")[1]))}


@app.get("/api/cases/{case_id}")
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


@app.post("/api/plan")
def plan(body: PlanRequest) -> dict[str, Any]:
    """Run the deterministic planner for a case, with optional what-if overrides."""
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
    res = build_row(store(), req)
    row = res["row"]
    # score the live plan with the same evaluator used for the submission
    mod, raw = evaluator()
    ev = mod.evaluate_case(raw, req, row_to_csv(row), res["trace"], set(requests_by_id()))
    return {
        "request": req,
        "overrides": overrides,
        "plan": row,
        "trace": res["trace"],
        "evaluation": {"verdict": ev["verdict"],
                       "checks": [{"area": a, "name": n, "ok": ok, "detail": d} for a, n, ok, d in ev["checks"]]},
    }


@app.get("/api/submission/{case_id}")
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


@app.get("/api/media/{path:path}")
def media(path: str):
    full = (DATASET / path).resolve()
    if not str(full).startswith(str((DATASET / "media").resolve())) or not full.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(full, media_type=MEDIA_TYPES.get(full.suffix.lower(), "application/octet-stream"),
                        headers={"Cache-Control": "public, max-age=86400"})
