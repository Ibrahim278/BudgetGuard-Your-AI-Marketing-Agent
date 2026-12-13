"""Shared planning context: the demo dataset and any client a workspace has uploaded.

Both go through the same agent and the same evaluator. The agent code in code/agent
is imported unchanged, so the published sample results stay reproducible.
"""
from __future__ import annotations

import dataclasses
import importlib.util
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "code"
DATASET = ROOT / "dataset"
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

from agent.planner import Candidate, Planner  # noqa: E402
from agent.report import build_row, row_to_csv  # noqa: E402
from agent.tools import DataStore, Tools, Trace, load_requests  # noqa: E402


@lru_cache(maxsize=1)
def evaluator_module():
    spec = importlib.util.spec_from_file_location("spendguard_eval", CODE / "evaluation" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


@dataclass
class Context:
    store: DataStore
    raw: Any
    requests: dict[str, dict]


@lru_cache(maxsize=1)
def demo_context() -> Context:
    requests: dict[str, dict] = {}
    for name, split in [("marketing_requests.csv", "test"), ("sample_marketing_requests.csv", "sample")]:
        for r in load_requests(DATASET / name):
            requests.setdefault(r["case_id"], {**r, "split": split})
    return Context(DataStore(DATASET), evaluator_module().Raw(DATASET), requests)


def apply_overrides(base: dict, overrides: dict | None) -> tuple[dict, dict]:
    """Return the request with what-if values applied, and the overrides actually used."""
    req, used = dict(base), {}
    for key in ("budget_usd", "secondary_limit_pct", "as_of"):
        val = (overrides or {}).get(key)
        if val is None:
            continue
        req[key] = val if key == "as_of" else f"{round(float(val), 4):.4f}".rstrip("0").rstrip(".")
        used[key] = val
    return req, used


@dataclass
class Solution:
    req: dict
    candidates: list[Candidate]
    allocations: list[dict]  # {"candidate", "amount", "limited_by"?}
    unallocated: float
    planner: Planner

    @property
    def funded(self) -> dict[tuple[str, str], dict]:
        return {(a["candidate"].ad_id, a["candidate"].scope_id): a for a in self.allocations}


def solve(ctx: Context, req: dict) -> Solution:
    """Run only the planner (no rationale or evidence text). Same decisions as build_row."""
    p = Planner(Tools(ctx.store, Trace(req["case_id"]), req["as_of"]), req)
    cands = p.gather()["candidates"]
    allocs, _ = p.allocate(cands)
    return Solution(req, cands, allocs, round(p.budget - sum(a["amount"] for a in allocs), 2), p)


def resolve_budget(sol: Solution, budget: float) -> tuple[list[dict], float]:
    """Allocate a different budget over evidence that is already loaded."""
    p = sol.planner
    rules = {"creative does not match the placement requirement", "block price exceeds budget or scope cap"}
    cands = [dataclasses.replace(c, blocked=[b for b in c.blocked if b not in rules]) for c in sol.candidates]
    old, p.budget = p.budget, budget
    try:
        allocs, _ = p.allocate(cands)
    finally:
        p.budget = old
    return allocs, round(budget - sum(a["amount"] for a in allocs), 2)


def media_list(ad: dict) -> list[str]:
    return [m.strip() for m in (ad.get("media_path") or "").splitlines() if m.strip()]


def ad_view(ad: dict) -> dict:
    return {**ad, "media": media_list(ad)}


def brief_summary(b: dict) -> dict:
    return {k: v for k, v in b.items() if k != "text"}


def case_summary(r: dict) -> dict:
    return {k: r[k] for k in ["case_id", "campaign_id", "question", "as_of", "budget_usd", "objective", "success_event",
                              "secondary_metric", "secondary_operator", "secondary_limit_pct", "split"]}


def plan_response(ctx: Context, req: dict, overrides: dict, res: dict | None = None) -> dict[str, Any]:
    """Plan a request and score it with the same evaluator the submission used."""
    from .insights import confidence

    res = res or build_row(ctx.store, req)
    row = res["row"]
    ev = evaluator_module().evaluate_case(ctx.raw, req, row_to_csv(row), res["trace"], set(ctx.requests))
    s = ctx.store
    listed = row["decision_metrics_json"] + row["allocations_json"]
    scope_ids = {sc["scope_id"] for sc in s.scopes_by_case.get(req["case_id"], [])} | {m["scope"]["scope_id"] for m in listed}
    ad_ids = {m["ad_variant_id"] for m in listed}
    brief = s.briefs.get(req["campaign_id"], {})
    return {
        "request": req,
        "overrides": overrides,
        "client": brief_summary(brief) if brief else None,
        "scopes": {i: s.scopes[i] for i in sorted(scope_ids) if i in s.scopes},
        "ads": {i: ad_view(s.ads[i]) for i in sorted(ad_ids) if i in s.ads},
        "plan": row,
        "trace": res["trace"],
        "confidence": confidence(solve(ctx, req)),
        "evaluation": {"verdict": ev["verdict"],
                       "checks": [{"area": a, "name": n, "ok": ok, "detail": d} for a, n, ok, d in ev["checks"]]},
    }
