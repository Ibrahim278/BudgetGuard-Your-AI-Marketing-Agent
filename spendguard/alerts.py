"""In-app alerts. Each condition is raised once; it can fire again when the numbers change."""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .clients import PREFIX, context_for
from .core import Context, demo_context, apply_overrides, solve
from .db import Activity, Alert, ClientRecord
from .insights import closest_to_limit, pending_results

NEAR = 0.15  # less than 15% of the allowed failure rate is left


def words(s: str) -> str:
    return s.replace("_", " ")


def raise_alert(db: Session, org_id: int, kind: str, case_id: str, title: str, body: str, key: str) -> int:
    key = f"{kind}:{case_id}:{key}"[:200]
    if db.scalar(select(Alert.id).where(Alert.org_id == org_id, Alert.dedupe_key == key)):
        return 0
    db.add(Alert(org_id=org_id, kind=kind, case_id=case_id, title=title[:200], body=body, dedupe_key=key))
    db.flush()
    return 1


def snapshot(sol) -> dict:
    """The part of a plan an approval covers."""
    ads = sol.planner.t.s.ads
    return {"budget_usd": sol.planner.budget, "unallocated_usd": sol.unallocated, "as_of": sol.req["as_of"],
            "limit_pct": sol.planner.limit,
            "allocations": sorted(({"ad_id": a["candidate"].ad_id, "ad_name": (ads.get(a["candidate"].ad_id) or {}).get("name"),
                                    "scope_id": a["candidate"].scope_id,
                                    "market": a["candidate"].scope.get("region") or a["candidate"].scope.get("country"),
                                    "amount": float(a["amount"])} for a in sol.allocations),
                                  key=lambda x: (x["ad_id"], x["scope_id"]))}


def split_of(snap: dict) -> list[tuple]:
    return sorted((a.get("ad_name") or a["ad_id"], a["scope_id"], round(a["amount"], 2)) for a in snap.get("allocations", []))


def latest_decisions(db: Session, org_id: int) -> dict[str, Activity]:
    out: dict[str, Activity] = {}
    for a in db.scalars(select(Activity).where(Activity.org_id == org_id, Activity.kind != "comment").order_by(Activity.id)):
        out[a.case_id] = a
    return out


def arrivals(db: Session, org_id: int, client: ClientRecord, arrived: list[dict]) -> int:
    if not arrived:
        return 0
    brand = client.settings["brand"]
    names = ", ".join(sorted({f"{a['ad_name']} ({a['market']})" for a in arrived})[:4])
    more = f" and {len(arrived) - 4} more" if len(arrived) > 4 else ""
    return raise_alert(db, org_id, "results_arrived", f"{PREFIX}{client.id}", f"{brand}: pending results arrived",
                       f"New results for {names}{more}. The plan now uses them.", f"v{client.version}")


def check_org(db: Session, org_id: int, today: date | None = None) -> int:
    """Look for near-limit plans, overdue results and approvals that no longer match the evidence."""
    today_s = (today or date.today()).isoformat()
    raised = 0
    clients = {f"{PREFIX}{c.id}": c for c in db.scalars(select(ClientRecord).where(ClientRecord.org_id == org_id))}
    contexts: dict[str, Context] = {}
    for case_id, rec in clients.items():
        if not rec.rows:
            continue
        ctx = contexts[case_id] = context_for(rec)
        sol = solve(ctx, ctx.requests[case_id])
        brand = rec.settings["brand"]
        near = closest_to_limit(sol)
        if near and near["room_share"] <= NEAR:
            raised += raise_alert(db, org_id, "near_limit", case_id, f"{brand}: close to the limit",
                                  f"{near['ad_name'] or near['ad_id']} in {near['market']} is at {near['rate']:g}% {words(near['metric'])}, "
                                  f"{near['gap_points']:g} points from the {near['limit']:g}% limit.", f"{near['ad_id']}:{near['rate']}:{near['limit']}")
        for p in pending_results(ctx, sol):
            if p["due"] and p["due"] < today_s:
                raised += raise_alert(db, org_id, "overdue", case_id, f"{brand}: a pending result is overdue",
                                      f"{p['ad_name'] or p['ad_id']} in {p['market']} was due to settle on {p['due']}. "
                                      f"Upload its {words(p['metric'])} so the plan can use it.", f"{p['ad_id']}:{p['scope_id']}:{p['due']}:{p['waiting_for']}")
    for case_id, act in latest_decisions(db, org_id).items():
        if act.kind != "approved":
            continue
        demo = case_id not in clients
        if not demo and case_id not in contexts:
            continue
        ctx = demo_context() if demo else contexts[case_id]
        base = ctx.requests.get(case_id)
        if not base:
            continue
        overrides = dict(act.overrides)
        if demo and "as_of" not in overrides:  # has anything settled since the plan was approved?
            overrides["as_of"] = max(today_s, base["as_of"])
        req, _ = apply_overrides(base, overrides)
        snap = snapshot(solve(ctx, req))
        if split_of(snap) != split_of(act.snapshot):
            brand = ctx.store.briefs[base["campaign_id"]]["brand"]
            raised += raise_alert(db, org_id, "plan_changed", case_id, f"{brand}: an approved plan is out of date",
                                  f"The evidence up to {snap['as_of']} gives a different budget split for {case_id} than the one "
                                  f"{act.user_name} approved. Review it before spending more.", f"{act.id}:{hash_split(snap)}")
    return raised


def hash_split(snap: dict) -> str:
    import hashlib

    return hashlib.sha256(repr(split_of(snap)).encode()).hexdigest()[:12]
