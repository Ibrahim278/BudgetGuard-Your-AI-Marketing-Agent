"""Read-only analysis on top of a plan: confidence, budget curve, scenario diffs, portfolio.

Nothing here changes an allocation.
"""
from __future__ import annotations

import math
from typing import Any

from .core import Context, Solution, apply_overrides, media_list, resolve_budget, solve

Z = 1.96  # 95% interval
BIG = 10_000_000.0


def wilson(k: int, n: int) -> tuple[float, float]:
    """95% Wilson interval for a proportion, as percentages."""
    if n <= 0:
        return 0.0, 100.0
    p, z2 = k / n, Z * Z
    mid = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return 100 * max(0.0, mid - half), 100 * min(1.0, mid + half)


def poisson_interval(k: int) -> tuple[float, float]:
    """95% interval for a count (Wilson-Hilferty approximation to the exact Poisson interval)."""
    low = k * (1 - 1 / (9 * k) - Z / (3 * math.sqrt(k))) ** 3 if k > 0 else 0.0
    u = k + 1
    return max(0.0, low), u * (1 - 1 / (9 * u) + Z / (3 * math.sqrt(u))) ** 3


def label(sol: Solution, c) -> dict:
    ad = sol.planner.t.s.ads.get(c.ad_id) or {}
    return {"ad_id": c.ad_id, "ad_name": ad.get("name"), "scope_id": c.scope_id,
            "market": c.scope.get("region") or c.scope.get("country"), "platform": c.scope.get("platform")}


def gap_points(rate: float, op: str, limit: float) -> float:
    """Distance inside the limit, in percentage points (negative means it breaks the limit)."""
    return limit - rate if op in ("<=", "<") else rate - limit


def limit_room(op: str, limit: float) -> float:
    """The failure rate the client allows: 8 for "at most 8%", 10 for "at least 90%"."""
    return limit if op in ("<=", "<") else 100 - limit


def confidence(sol: Solution) -> list[dict]:
    """How much each option's numbers could move on sample size alone."""
    op, limit = sol.planner.op, sol.planner.limit
    funded = sol.funded
    out = []
    for c in sol.candidates:
        if not c.is_campaign_ad or not c.scope["eligible"] or c.secondary_num is None or not c.secondary_den or not c.outcome:
            continue
        lo, hi = wilson(c.secondary_num, c.secondary_den)
        olo, ohi = poisson_interval(c.outcome)
        worst, best = (hi, lo) if op in ("<=", "<") else (lo, hi)
        if gap_points(worst, op, limit) >= 0:
            side = "inside"
        elif gap_points(best, op, limit) < 0:
            side = "outside"
        else:
            side = "unclear"
        level = "low" if side == "unclear" or c.outcome < 10 else ("high" if c.outcome >= 30 else "medium")
        why = []
        if side == "unclear":
            why.append(f"{c.secondary_num} of {c.secondary_den} is too few to be sure which side of {limit:g}% the true rate sits on")
        if c.outcome < 30:
            why.append(f"only {c.outcome} confirmed outcomes, so cost per outcome is a rough estimate")
        out.append({**label(sol, c), "funded": (c.ad_id, c.scope_id) in funded, "level": level, "limit_side": side,
                    "rate_low": round(lo, 2), "rate_high": round(hi, 2),
                    "cost_low": round(c.spend / ohi, 2), "cost_high": round(c.spend / olo, 2) if olo else None,
                    "outcomes": c.outcome, "note": "; ".join(why) or "enough data to trust both numbers"})
    return out


def projected(sol: Solution, allocs: list[dict]) -> float:
    """Expected result if each option repeats its past efficiency."""
    total = 0.0
    net = sol.planner.objective == "net_value"
    for a in allocs:
        c = a["candidate"]
        if c.projected_outcomes is not None:
            total += (c.projected_net or 0.0) if net else c.projected_outcomes
        elif c.spend:
            total += a["amount"] * ((c.net_value or 0.0) if net else (c.outcome or 0)) / c.spend
    return round(total, 2)


def budget_curve(ctx: Context, req: dict, points: int = 48) -> dict[str, Any]:
    sol = solve(ctx, req)
    budget = sol.planner.budget
    top, left = resolve_budget(sol, BIG)
    capacity = None if left <= 0.5 else round(sum(a["amount"] for a in top), 2)
    x_max = max(budget * 2, 100.0)
    if capacity is not None:
        x_max = max(x_max, min(capacity * 1.25, budget * 4))
    xs = {round(x_max * i / points, 2) for i in range(points + 1)} | {budget}
    if capacity is not None and capacity <= x_max:
        xs.add(capacity)
    out = []
    for x in sorted(xs):
        allocs, rest = resolve_budget(sol, x)
        out.append({"budget": x, "result": projected(sol, allocs), "funded": round(x - rest, 2), "options": len(allocs)})
    return {"points": out, "budget": budget, "capacity": capacity,
            "unit": "net value (USD)" if sol.planner.objective == "net_value" else sol.planner.event.replace("_", " "),
            "is_money": sol.planner.objective == "net_value"}


def closest_to_limit(sol: Solution) -> dict | None:
    best = None
    for a in sol.allocations:
        c = a["candidate"]
        if c.secondary_rate is None:
            continue
        gap = gap_points(c.secondary_rate, sol.planner.op, sol.planner.limit)
        if best is None or gap < best["gap_points"]:
            best = {**label(sol, c), "rate": round(c.secondary_rate, 2), "limit": sol.planner.limit, "operator": sol.planner.op,
                    "metric": sol.planner.sec_metric, "gap_points": round(gap, 2),
                    "room_share": round(gap / allowed, 4) if (allowed := limit_room(sol.planner.op, sol.planner.limit)) else 0.0}
    return best


def pending_results(ctx: Context, sol: Solution) -> list[dict]:
    """Client options in eligible markets whose results had not settled by the cutoff."""
    out = []
    p = sol.planner
    for c in sol.candidates:
        if not c.is_campaign_ad or not c.scope["eligible"]:
            continue
        for what, status, reports in [("result", c.outcome_status, c.outcome_reports), ("limit metric", c.secondary_status, c.secondary_reports)]:
            if status != "pending":
                continue
            if what == "limit metric":
                due = c.secondary_settles
            else:
                rows = [r for d in c.deliveries for r in ctx.store.outcomes_by_delivery.get(d["delivery_id"], []) if r["report_id"] in reports]
                due = max((r["settles_on"] for r in rows if r["settles_on"]), default=None)
            out.append({**label(sol, c), "waiting_for": what,
                        "metric": p.sec_metric if what == "limit metric" else p.event, "due": due})
    return out


def scenario(ctx: Context, base: dict, name: str, overrides: dict) -> tuple[dict, Solution]:
    req, used = apply_overrides(base, overrides)
    sol = solve(ctx, req)
    return {"name": name, "overrides": used,
            "budget_usd": sol.planner.budget, "secondary_limit_pct": sol.planner.limit, "as_of": req["as_of"],
            "funded_usd": round(sol.planner.budget - sol.unallocated, 2), "unallocated_usd": sol.unallocated,
            "projected": projected(sol, sol.allocations), "closest": closest_to_limit(sol),
            "low_confidence": sum(1 for c in confidence(sol) if c["funded"] and c["level"] == "low"),
            "allocations": [{**label(sol, a["candidate"]), "amount": a["amount"], "limited_by": a.get("limited_by")} for a in sol.allocations]}, sol


def explain_changes(a: Solution, b: Solution) -> list[dict]:
    """What moved between plan a and plan b, with the planner's own reason."""
    fa, fb = a.funded, b.funded
    ca = {(c.ad_id, c.scope_id): c for c in a.candidates}
    cb = {(c.ad_id, c.scope_id): c for c in b.candidates}
    out = []
    for key in sorted(fa.keys() | fb.keys()):
        before, after = (float(f[key]["amount"]) if key in f else 0.0 for f in (fa, fb))
        if abs(before - after) < 0.005:
            continue
        c = cb.get(key) or ca[key]
        if not after:
            now = cb.get(key)
            if now is None:
                why = "no results visible at this cutoff"
            elif now.blocked:
                why = now.blocked[0]
            else:
                why = "the budget went to better-ranked options first"
        elif not before:
            was = ca.get(key)
            if was is None:
                why = "results are now visible at this cutoff"
            elif was.blocked:
                why = f"no longer blocked ({was.blocked[0]})"
            else:
                why = "the budget now reaches this option"
        else:
            why = f"amount now set by {fb[key].get('limited_by') or 'its block price'}"
        out.append({**label(b, c), "before": before, "after": after, "reason": why})
    return out


def compare(ctx: Context, base: dict, items: list[dict]) -> dict[str, Any]:
    results, first = [], None
    for it in items:
        view, sol = scenario(ctx, base, it["name"], it.get("overrides") or {})
        view["changes"] = explain_changes(first, sol) if first else []
        first = first or sol
        results.append(view)
    assert first is not None
    net = first.planner.objective == "net_value"
    return {"scenarios": results, "is_money": net, "unit": "net value (USD)" if net else first.planner.event.replace("_", " ")}


def latest_request(requests: list[dict]) -> dict:
    """The request that stands for a client in the budget review: the newest decision date."""
    return max(requests, key=lambda r: (r["as_of"], int(r["case_id"].rsplit("_", 1)[1])))


def portfolio_rows(ctx: Context) -> list[dict]:
    by_client: dict[str, list[dict]] = {}
    for r in ctx.requests.values():
        by_client.setdefault(r["campaign_id"], []).append(r)
    out = []
    for cid, reqs in by_client.items():
        brief = ctx.store.briefs.get(cid)
        if not brief:
            continue
        req = latest_request(reqs)
        sol = solve(ctx, req)
        ads = sorted((a for a in ctx.store.ads.values() if a["campaign_id"] == cid), key=lambda a: a["ad_id"])
        pend = pending_results(ctx, sol)
        out.append({"campaign_id": cid, "brand": brief["brand"], "title": brief["title"], "case_id": req["case_id"],
                    "as_of": req["as_of"], "deadline": req.get("decision_deadline"), "requests": len(reqs),
                    "budget_usd": sol.planner.budget, "funded_usd": round(sol.planner.budget - sol.unallocated, 2),
                    "unallocated_usd": sol.unallocated, "funded_options": len(sol.allocations),
                    "closest": closest_to_limit(sol), "pending": pend,
                    "low_confidence": sum(1 for c in confidence(sol) if c["funded"] and c["level"] == "low"),
                    "thumbnail": next((m for a in ads for m in media_list(a)), None)})
    return out
