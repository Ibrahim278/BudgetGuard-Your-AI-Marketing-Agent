"""Analytics built on top of finished plans: confidence ranges, budget curves,
portfolio roll-ups and the A/B gallery. Nothing here changes an allocation."""
from __future__ import annotations

import math
import os
from typing import Any, Callable

Z95 = 1.96


def wilson(num: int | float | None, den: int | float | None, z: float = Z95) -> tuple[float, float] | None:
    """95% Wilson score interval for a proportion, in percent."""
    if num is None or not den:
        return None
    n, p = float(den), float(num) / float(den)
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return round(100 * max(0.0, centre - half), 2), round(100 * min(1.0, centre + half), 2)


def _crosses(lo: float, hi: float, op: str, limit: float) -> bool:
    if op in ("<=", "<"):
        return hi > limit >= lo or (op == "<" and hi >= limit > lo)
    return lo < limit <= hi or (op == ">" and lo <= limit < hi)


def confidence(metric: dict) -> dict:
    """Confidence for one decision metric: secondary-rate interval and outcome sample size."""
    sec = metric.get("secondary") or {}
    ci = wilson(sec.get("numerator"), sec.get("denominator"))
    out: dict[str, Any] = {"secondary_ci": ci, "outcomes": metric.get("qualifying_outcomes") or 0, "flags": []}
    if ci and sec.get("limit") is not None and sec.get("operator"):
        if _crosses(ci[0], ci[1], sec["operator"], float(sec["limit"])):
            out["flags"].append(f"95% range {ci[0]}%–{ci[1]}% straddles the {sec['operator']} {sec['limit']:g}% limit")
    if out["outcomes"] and out["outcomes"] < 30:
        out["flags"].append(f"only {out['outcomes']} qualifying outcomes; cost per outcome is noisy")
    if sec.get("denominator") and sec["denominator"] < 100:
        out["flags"].append(f"secondary rate rests on {sec['denominator']} observations")
    out["level"] = "low" if len(out["flags"]) >= 2 or any("straddles" in f for f in out["flags"]) else ("medium" if out["flags"] else "high")
    return out


def evidence_policy() -> dict:
    """Product rules: an ad with n settled outcomes takes at most n / full_outcomes of a budget, and ads
    are ranked on a conservative cost per outcome. With settle_window, only outcomes whose guardrail window
    had closed when the guardrail was reported count toward n. Opt-in: 35 of the 37 worked sample answers give over
    20% to an ad under 30 outcomes, so the threshold is a starting point to tune with the replay harness."""
    return {"full_outcomes": int(os.environ.get("SPENDGUARD_EVIDENCE_FULL_OUTCOMES", "30")), "conservative_rank": True,
            "settle_window": True}


def annotate_confidence(plan: dict) -> dict[str, dict]:
    """Keyed by 'ad|scope'."""
    return {f"{m['ad_variant_id']}|{m['scope']['scope_id']}": confidence(m) for m in plan["decision_metrics_json"]}


def expected_results(plan: dict) -> dict:
    """Projected outcomes and value of the funded split, at observed rates."""
    by_key = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in plan["decision_metrics_json"]}
    outcomes = value = 0.0
    for a in plan["allocations_json"]:
        m = by_key.get((a["ad_variant_id"], a["scope"]["scope_id"]))
        if not m or not m.get("spend_usd"):
            continue
        rate = (m.get("qualifying_outcomes") or 0) / float(m["spend_usd"])
        outcomes += a["allocation_usd"] * rate
        if m["primary"]["name"] == "net_value" and m["primary"]["value"] is not None:
            value += a["allocation_usd"] * float(m["primary"]["value"]) / float(m["spend_usd"])
        elif m.get("unit_value_usd"):
            value += a["allocation_usd"] * rate * float(m["unit_value_usd"])
    return {"expected_outcomes": round(outcomes, 1), "expected_value_usd": round(value, 2)}


def budget_curve(plan_fn: Callable[[float], dict], budget: float, points: int = 24) -> list[dict]:
    """Re-plan across a budget sweep; shows where extra money stops being used."""
    top = max(budget * 4, 50.0)
    out = []
    for i in range(points + 1):
        b = round(top * i / points, 2)
        plan = plan_fn(b)
        funded = round(sum(a["allocation_usd"] for a in plan["allocations_json"]), 2)
        out.append({"budget_usd": b, "funded_usd": funded, "unallocated_usd": round(plan["unallocated_budget_usd"], 2),
                    **expected_results(plan)})
    return out


def saturation_point(curve: list[dict]) -> float | None:
    """Smallest budget after which funded spend stops growing."""
    if not curve:
        return None
    max_funded = curve[-1]["funded_usd"]
    for p in curve:
        if p["funded_usd"] >= max_funded - 0.01:
            return p["budget_usd"]
    return None


def cushion(metric: dict) -> float | None:
    sec = metric.get("secondary") or {}
    if sec.get("value") is None or sec.get("limit") is None:
        return None
    v, lim = float(sec["value"]), float(sec["limit"])
    return round(lim - v, 2) if sec.get("operator", "<=").startswith("<") else round(v - lim, 2)


def portfolio_row(client: dict, req: dict, plan: dict, verdict: str) -> dict:
    funded_keys = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in plan["allocations_json"]}
    funded_metrics = [m for m in plan["decision_metrics_json"] if (m["ad_variant_id"], m["scope"]["scope_id"]) in funded_keys]
    cushions = [c for c in (cushion(m) for m in funded_metrics) if c is not None]
    pending = sum(1 for m in plan["decision_metrics_json"]
                  if m["primary"]["status"] == "pending" or (m.get("secondary") or {}).get("status") == "pending")
    reasons: dict[str, int] = {}
    for m in plan["decision_metrics_json"]:
        why = m.get("excluded_because") or []
        for r in why if isinstance(why, list) else [why]:
            reasons[r] = reasons.get(r, 0) + 1
    budget = float(req["budget_usd"] or 0)
    funded = round(sum(a["allocation_usd"] for a in plan["allocations_json"]), 2)
    return {
        "campaign_id": client["campaign_id"], "brand": client["brand"], "case_id": req["case_id"], "as_of": req["as_of"],
        "objective": req["objective"], "secondary_metric": req["secondary_metric"],
        "secondary_operator": req["secondary_operator"], "secondary_limit_pct": req["secondary_limit_pct"],
        "budget_usd": budget, "funded_usd": funded, "unallocated_usd": round(plan["unallocated_budget_usd"], 2),
        "min_cushion_pts": min(cushions) if cushions else None, "pending_results": pending,
        "exclusions": reasons, "verdict": verdict, "funded_ads": sorted({k[0] for k in funded_keys}),
        **expected_results(plan),
    }
