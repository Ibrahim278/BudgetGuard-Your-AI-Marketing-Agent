"""Turns retrieved evidence into a budget plan.

Decision procedure (applied identically to every request):
1. Retrieve the brief, the request's scopes, and the ad limits visible at as_of.
2. For each campaign ad that delivered in a scope, pool its deliveries and read
   the authoritative qualifying-outcome and secondary reports at the cutoff.
3. A candidate is fundable only if the scope is eligible with room, the ad is a
   client (campaign) ad, the primary metric is confirmed and the secondary
   metric is confirmed and meets the client's limit.
4. Rank fundable candidates on the client's objective and fill them greedily,
   respecting the request budget, each scope cap and each ad-specific limit.
5. Anything not backed by evidence stays unallocated.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .metrics import OutcomeRead, SecondaryRead, _r2, funnel_counts, meets, read_outcome, read_secondary
from .tools import Tools

MONEY = r"\$\s?(\d+(?:,\d{3})*(?:\.\d+)?)"


@dataclass
class Candidate:
    ad_id: str
    scope_id: str
    scope: dict
    deliveries: list[dict]
    spend: float
    outcome: int | None
    outcome_status: str
    outcome_reports: list[str]
    secondary_num: int | None
    secondary_den: int | None
    secondary_status: str
    secondary_reports: list[str]
    secondary_settles: str | None
    window_days: int | None
    funnel: dict[str, int]
    unit_value: float | None = None
    cpo: float | None = None
    secondary_rate: float | None = None
    meets_limit: bool | None = None
    net_value: float | None = None
    ad_cap: float | None = None
    ad_cap_ids: list[str] = field(default_factory=list)
    ad_capacity_units: int | None = None
    blocked: list[str] = field(default_factory=list)
    is_campaign_ad: bool = True
    clicks: int = 0
    impressions: int = 0

    @property
    def fundable(self) -> bool:
        return not self.blocked


def parse_request_terms(req: dict) -> dict[str, Any]:
    q = req["question"]
    terms: dict[str, Any] = {}
    # per-ad unit values, e.g. "$22 per qualifying unit for ad_09 and $25 for ad_11"
    per_ad = {}
    for m in re.finditer(MONEY + r"[^$.;]*?\bfor (ad_\d+)", q):
        per_ad[m.group(2)] = float(m.group(1).replace(",", ""))
    if per_ad and re.search(r"per (qualifying )?unit|contribution|value", q, re.I):
        terms["unit_values"] = per_ad
    m = re.search(r"at least (\d+) (?:confirmed|qualifying|settled)", q, re.I)
    if m:
        terms["min_outcomes"] = int(m.group(1))
    m = re.search(MONEY + r"[^.]*?(?:for|per) each arm", q, re.I) or re.search(r"each arm[^.]*?" + MONEY, q, re.I)
    if m:
        terms["test_arm_cost"] = float(m.group(1).replace(",", ""))
    m = re.search(MONEY + r"\s*(?:one-time|once|setup|set-up)|(?:setup|set-up|readout|one-time fee)[^.$]*?" + MONEY, q, re.I)
    if m:
        terms["test_fee"] = float((m.group(1) or m.group(2)).replace(",", ""))
    return terms


def _limit_for(limits: list[dict], ad_id: str, as_of: str) -> tuple[float | None, int | None, list[str]]:
    """Active ad-specific limit: latest record effective by as_of."""
    rel = [l for l in limits if l["ad_id"] == ad_id and l["effective_on"] <= as_of]
    if not rel:
        return None, None, []
    rel.sort(key=lambda l: (l["effective_on"], l["reported_on"], "provisional" not in l["reason"].lower(), l["limit_id"]))
    cur = rel[-1]
    return cur["max_spend_usd"], cur["remaining_capacity"], [cur["limit_id"]]


class Planner:
    def __init__(self, tools: Tools, req: dict):
        self.t = tools
        self.req = req
        self.as_of = req["as_of"]
        self.budget = float(req["budget_usd"] or 0)
        self.objective = req["objective"]
        self.event = req["success_event"]
        self.sec_metric = req["secondary_metric"]
        self.op = req["secondary_operator"]
        self.limit = float(req["secondary_limit_pct"])
        self.terms = parse_request_terms(req)
        self.value = float(req["outcome_value_usd"]) if req.get("outcome_value_usd") else None
        self.incentive = float(req["incentive_cost_usd"]) if req.get("incentive_cost_usd") else 0.0

    # ------------------------------------------------------------------
    def gather(self) -> dict:
        req = self.req
        brief = self.t.get_brief(req["campaign_id"])
        scopes = self.t.list_case_scopes(req["case_id"])
        candidates: list[Candidate] = []
        limits_by_scope = {}
        perf_by_scope = {}
        for s in sorted(scopes, key=lambda x: x["scope_id"]):
            limits = self.t.get_ad_limits(s["scope_id"])
            limits_by_scope[s["scope_id"]] = limits
            perf = self.t.query_performance(s["scope_id"])
            perf_by_scope[s["scope_id"]] = perf
            by_ad: dict[str, list[dict]] = {}
            for p in perf:
                by_ad.setdefault(p["delivery"]["ad_id"], []).append(p)
            for ad_id, plist in sorted(by_ad.items()):
                candidates.append(self._candidate(ad_id, s, plist, limits))
        return {"brief": brief, "scopes": scopes, "candidates": candidates,
                "limits": limits_by_scope, "perf": perf_by_scope}

    def _candidate(self, ad_id: str, scope: dict, plist: list[dict], limits: list[dict]) -> Candidate:
        ad = self.t.s.ads.get(ad_id, {})
        spend = sum(float(p["delivery"]["spend_usd"]) for p in plist)
        outs = [read_outcome(p["outcomes"], self.event) for p in plist]
        secs = [read_secondary(p["secondary"], self.sec_metric) for p in plist]
        funnel: dict[str, int] = {}
        for p in plist:
            for k, v in funnel_counts(p["outcomes"]).items():
                funnel[k] = funnel.get(k, 0) + v
        if all(o.status == "confirmed" for o in outs):
            outcome, ostatus = sum(o.count for o in outs), "confirmed"
        elif any(o.status == "pending" for o in outs):
            outcome, ostatus = None, "pending"
        else:
            outcome, ostatus = None, "unavailable"
        if all(s.status == "confirmed" for s in secs):
            num, den, sstatus = sum(s.numerator for s in secs), sum(s.denominator for s in secs), "confirmed"
        elif any(s.status == "pending" for s in secs):
            num, den, sstatus = None, None, "pending"
        else:
            num, den, sstatus = None, None, "unavailable"
        c = Candidate(
            ad_id=ad_id, scope_id=scope["scope_id"], scope=scope, deliveries=[p["delivery"] for p in plist],
            spend=spend, outcome=outcome, outcome_status=ostatus,
            outcome_reports=[o.report_id for o in outs if o.report_id],
            secondary_num=num, secondary_den=den, secondary_status=sstatus,
            secondary_reports=[s.report_id for s in secs if s.report_id],
            secondary_settles=max((s.settles_on for s in secs if s.settles_on), default=None),
            window_days=next((s.window_days for s in secs if s.window_days is not None), None),
            funnel=funnel,
            is_campaign_ad=(ad.get("ad_source") == "campaign" and ad.get("campaign_id") == self.req["campaign_id"]),
            clicks=sum(int(p["delivery"]["clicks"] or 0) for p in plist),
            impressions=sum(int(p["delivery"]["impressions"] or 0) for p in plist),
        )
        if outcome is not None and outcome > 0:
            c.cpo = spend / outcome
        if num is not None and den:
            c.secondary_rate = 100.0 * num / den
        c.meets_limit = meets(c.secondary_rate, self.op, self.limit)
        unit_values = self.terms.get("unit_values") or {}
        c.unit_value = unit_values.get(ad_id, self.value)
        if c.unit_value is not None and outcome is not None:
            c.net_value = outcome * (c.unit_value - self.incentive) - spend
        c.ad_cap, c.ad_capacity_units, c.ad_cap_ids = _limit_for(limits, ad_id, self.as_of)
        # blocking reasons
        if not c.is_campaign_ad:
            c.blocked.append("peer or other-campaign ad")
        if not scope["eligible"]:
            c.blocked.append("scope not eligible")
        elif scope["max_spend_usd"] is not None and scope["max_spend_usd"] <= 0:
            c.blocked.append("scope has no spend room")
        if c.ad_cap is not None and c.ad_cap <= 0:
            c.blocked.append("ad-specific limit is $0")
        if c.ad_capacity_units is not None and c.ad_capacity_units <= 0:
            c.blocked.append("no remaining fulfilment capacity")
        if ostatus != "confirmed":
            c.blocked.append(f"primary outcome {ostatus}")
        elif not outcome:
            c.blocked.append("zero confirmed outcomes")
        if sstatus != "confirmed":
            c.blocked.append(f"secondary metric {sstatus}")
        elif c.meets_limit is False:
            c.blocked.append("misses secondary limit")
        mo = self.terms.get("min_outcomes")
        if mo and outcome is not None and outcome < mo:
            c.blocked.append(f"fewer than {mo} confirmed outcomes")
        return c

    # ------------------------------------------------------------------
    def score(self, c: Candidate) -> float:
        """Higher is better. Efficiency per dollar on the client's objective."""
        if self.objective == "net_value" and c.net_value is not None and c.spend:
            return c.net_value / c.spend
        if c.cpo:
            return 1.0 / c.cpo
        return 0.0

    def allocate(self, candidates: list[Candidate]) -> tuple[list[dict], float]:
        fundable = [c for c in candidates if c.fundable]
        if self.objective == "net_value":
            fundable = [c for c in fundable if c.net_value is None or c.net_value > 0]
        fundable.sort(key=lambda c: (-self.score(c), c.cpo or 0, c.scope_id, c.ad_id))
        remaining = self.budget
        scope_room: dict[str, float] = {}
        allocations = []
        for c in fundable:
            if remaining <= 0:
                break
            cap = c.scope["max_spend_usd"]
            room = scope_room.setdefault(c.scope_id, float("inf") if cap is None else float(cap))
            amount = min(remaining, room)
            if c.ad_cap is not None:
                amount = min(amount, float(c.ad_cap))
            if c.ad_capacity_units is not None and c.cpo:
                amount = min(amount, c.ad_capacity_units * c.cpo)
            amount = math.floor(amount + 1e-9)
            if amount <= 0:
                continue
            allocations.append({"candidate": c, "amount": amount})
            scope_room[c.scope_id] = room - amount
            remaining -= amount
        return allocations, remaining
