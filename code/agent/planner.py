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
from datetime import date, timedelta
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
    # outcomes whose guardrail window (e.g. 7 days for returns) had closed when the guardrail was reported
    mature_outcomes: int | None = None
    unit_value_source: str | None = None
    block_price: float | None = None
    creative_match: float | None = None
    projected_outcomes: int | None = None
    projected_net: float | None = None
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
    m = re.search(MONEY + r"[^.]*?(?:for|per) (?:each )?arm", q, re.I) or re.search(r"each arm[^.]*?" + MONEY, q, re.I)
    if m:
        terms["test_arm_cost"] = float(m.group(1).replace(",", ""))
    m = re.search(r"one-time " + MONEY, q, re.I) or re.search(MONEY + r"\s*(?:one-time|once|setup|set-up)", q, re.I)
    if m:
        terms["test_fee"] = float(m.group(1).replace(",", ""))
    # dated contribution terms: "... published and effective on DATE are $22 per qualifying unit for ad_09 and $25 for ad_11"
    dated = []
    for sent in re.split(r"(?<=[.?!])\s+", q):
        dm = re.search(r"effective on (\d{4}-\d{2}-\d{2})", sent)
        if dm and "contribution" in sent.lower():
            vals = {m2.group(2): float(m2.group(1)) for m2 in re.finditer(MONEY + r"[^$]*?\bfor (ad_\d+)", sent)}
            if vals:
                dated.append((dm.group(1), vals))
    if dated:
        usable = [d for d in dated if d[0] <= req["as_of"]]
        if usable:
            terms["unit_values"] = sorted(usable)[-1][1]
            terms["unit_values_effective"] = sorted(usable)[-1][0]
        else:
            terms.pop("unit_values", None)
            terms["unit_values_not_effective"] = dated
    # shared cap across several ads
    sm = re.search(r"shared cap covers ((?:ad_\d+(?:,\s*|\s+and\s+)?)+)", q)
    if sm:
        ads = re.findall(r"ad_\d+", sm.group(1))
        caps = [(m3.group(1), float(m3.group(2).replace(",", ""))) for m3 in
                re.finditer(r"shared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:was|is) " + MONEY, q)]
        usable = sorted(c for c in caps if c[0] <= req["as_of"])
        if usable:
            terms["shared_cap"] = {"ads": ads, "amount": usable[-1][1], "effective_on": usable[-1][0],
                                   "superseded": [c for c in usable[:-1]], "future": [c for c in caps if c[0] > req["as_of"]]}
    rm = re.search(r"requires the shipped creative to use ([^.]+)\.", q)
    if rm:
        terms["creative_requirement"] = rm.group(1).strip()
    if re.search(r"no partial blocks|one complete block|full-budget alternatives|use at most one", q, re.I):
        terms["block_mode"] = True
    m = re.search(r"(?:reference extract|[Uu]se) (delivery_\d+)", q)
    if m:
        terms["reference_delivery"] = m.group(1)
    m = re.search(r"test for (ad_\d+) only if the current cohort has a settled count of zero", q)
    if m:
        terms["zero_count_test_ad"] = m.group(1)
    return terms


STOP = set("the a an to use of and or with for in on its this that creative copy".split())


def creative_match_score(requirement: str, ad: dict) -> float:
    """Share of the requirement's content words visible in the creative's media name and copy."""
    words = [w for w in re.findall(r"[a-z0-9]+", requirement.lower()) if w not in STOP]
    if not words:
        return 1.0
    hay = " ".join([(ad.get("media_path") or "").lower().replace("-", " ").replace("/", " "),
                    (ad.get("ad_copy") or "").lower(), (ad.get("cta") or "").lower()])
    hay_words = set(re.findall(r"[a-z0-9]+", hay))
    hit = sum(1 for w in words if w in hay_words or any(h.startswith(w[:5]) for h in hay_words if len(w) > 5))
    return hit / len(words)


def _limit_for(limits: list[dict], ad_id: str, as_of: str) -> tuple[float | None, int | None, list[str]]:
    """Active ad-specific limit: latest record effective by as_of."""
    rel = [l for l in limits if l["ad_id"] == ad_id and l["effective_on"] <= as_of]
    if not rel:
        return None, None, []
    rel.sort(key=lambda l: (l["effective_on"], l["reported_on"], "provisional" not in l["reason"].lower(), l["limit_id"]))
    cur = rel[-1]
    return cur["max_spend_usd"], cur["remaining_capacity"], [cur["limit_id"]]


def mature_outcomes(plist: list[dict], outs: list[OutcomeRead], secs: list[SecondaryRead]) -> int:
    """Confirmed outcomes from deliveries whose guardrail report was made after the guardrail window
    (delivery date + window_days) had closed. Earlier reports can still miss returns or cancellations."""
    total = 0
    for p, o, s in zip(plist, outs, secs):
        if o.status != "confirmed" or s.status != "confirmed":
            continue
        rep = next((r for r in p["secondary"] if r["report_id"] == s.report_id), None)
        if rep is None:
            continue
        win = int(rep.get("window_days") or 0)
        closes = (date.fromisoformat(p["delivery"]["delivery_date"][:10]) + timedelta(days=win)).isoformat()
        if rep["reported_on"][:10] >= closes:
            total += o.count
    return total


def poisson_lower(n: int, z: float = 1.96) -> float:
    """One-sided lower bound on a Poisson count (Wilson-Hilferty), ~97.5% for z=1.96. 0 for n=0."""
    if n <= 0:
        return 0.0
    return max(0.0, n * (1 - 1 / (9 * n) - z / (3 * math.sqrt(n))) ** 3)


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
        # Optional product rules (never set on HackerRank requests):
        # - an ad with n confirmed outcomes may take at most n / full_outcomes of the budget,
        #   so the cap grows with evidence and disappears at full_outcomes;
        # - ads are ranked on a conservative cost per outcome (spend / lower bound of outcomes).
        self.evidence = req.get("evidence_policy") or None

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
        active = [l for l in limits if l["limit_id"] in c.ad_cap_ids]
        for l in active:
            cm = re.search(r"[Cc]ontribution (?:is )?" + MONEY, l["reason"])
            if cm:
                c.unit_value = float(cm.group(1))
                c.unit_value_source = l["limit_id"]
            if re.search(r"indivisible|full \$?[\d.]+ booking|no partial", l["reason"], re.I):
                c.block_price = l["max_spend_usd"]
        if c.unit_value is not None and outcome is not None:
            c.net_value = outcome * (c.unit_value - self.incentive) - spend
        req_text = self.terms.get("creative_requirement")
        if req_text:
            c.creative_match = creative_match_score(req_text, ad)
        c.mature_outcomes = mature_outcomes(plist, outs, secs) if outcome is not None else None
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
        ev = self.evidence
        if ev and ev.get("settle_window") and outcome and not c.mature_outcomes and not c.blocked:
            c.blocked.append(f"results too new: the {c.window_days or 0}-day guardrail window had not closed for any "
                             f"delivery when its guardrail was reported, so returns may still arrive")
        mo = self.terms.get("min_outcomes")
        if mo and outcome is not None and outcome < mo:
            c.blocked.append(f"fewer than {mo} confirmed outcomes")
        return c

    # ------------------------------------------------------------------
    def score(self, c: Candidate) -> float:
        """Higher is better. Efficiency per dollar on the client's objective."""
        if self.evidence and self.evidence.get("conservative_rank") and c.spend and c.outcome:
            low = poisson_lower(int(c.outcome))
            if self.objective == "net_value" and c.unit_value is not None:
                return (low * (c.unit_value - self.incentive) - c.spend) / c.spend
            return low / c.spend   # = 1 / conservative cost per outcome
        if self.objective == "net_value" and c.net_value is not None and c.spend:
            return c.net_value / c.spend
        if c.cpo:
            return 1.0 / c.cpo
        return 0.0

    def evidence_n(self, c: Candidate) -> int:
        """Outcomes that count toward the evidence limit: all settled outcomes, or with settle_window
        only those from deliveries whose guardrail window had closed when it was reported."""
        if self.evidence and self.evidence.get("settle_window"):
            return int(c.mature_outcomes or 0)
        return int(c.outcome or 0)

    def apply_case_rules(self, candidates: list[Candidate]) -> None:
        """Rules that need the whole candidate set (creative requirement)."""
        if self.terms.get("creative_requirement"):
            scores = [c.creative_match or 0 for c in candidates if c.is_campaign_ad]
            best = max(scores, default=0)
            for c in candidates:
                if c.is_campaign_ad and (c.creative_match or 0) < best - 1e-9:
                    c.blocked.append("creative does not match the placement requirement")
        if self.terms.get("block_mode"):
            for c in candidates:
                price = c.block_price if c.block_price is not None else c.ad_cap
                if price is None or c.outcome is None or not c.spend:
                    continue
                c.block_price = price
                c.projected_outcomes = int(math.floor(price * c.outcome / c.spend + 1e-9))
                if c.unit_value is not None:
                    c.projected_net = round(c.projected_outcomes * (c.unit_value - self.incentive) - price, 2)

    def allocate(self, candidates: list[Candidate]) -> tuple[list[dict], float]:
        self.apply_case_rules(candidates)
        if self.terms.get("block_mode"):
            return self._allocate_block(candidates)
        fundable = [c for c in candidates if c.fundable]
        if self.objective == "net_value":
            fundable = [c for c in fundable if c.net_value is None or c.net_value > 0]
        fundable.sort(key=lambda c: (-self.score(c), c.cpo or 0, c.scope_id, c.ad_id))
        remaining = self.budget
        scope_room: dict[str, float] = {}
        allocations = []
        shared = self.terms.get("shared_cap")
        shared_room = shared["amount"] if shared else None
        for c in fundable:
            if remaining <= 0:
                break
            cap = c.scope["max_spend_usd"]
            room = scope_room.setdefault(c.scope_id, float("inf") if cap is None else float(cap))
            # every bound on this allocation, so the rationale can say which one set the amount
            bounds = [(remaining, "the remaining budget"),
                      (room, f"the {c.scope_id} spend cap" if cap is not None else None)]
            if c.ad_cap is not None:
                bounds.append((float(c.ad_cap), "ad limit " + ", ".join(c.ad_cap_ids) if c.ad_cap_ids else "the ad limit"))
            if c.ad_capacity_units is not None and c.cpo:
                bounds.append((c.ad_capacity_units * c.cpo, f"the remaining capacity of {c.ad_capacity_units} units"))
            if shared and c.ad_id in shared["ads"]:
                bounds.append((shared_room, "the shared cap"))
            ev = self.evidence
            n = self.evidence_n(c)
            if ev and n < int(ev["full_outcomes"]):
                share = n / int(ev["full_outcomes"])
                young = (c.outcome or 0) - n
                note = f"; {young} more are still inside the {c.window_days}-day guardrail window" if young > 0 else ""
                bounds.append((self.budget * share,
                               f"the evidence limit ({n} of {int(ev['full_outcomes'])} settled outcomes needed for "
                               f"full funding, so at most {share:.0%} of the budget{note})"))
            amount, limited_by = min(bounds, key=lambda b: b[0])
            amount = math.floor(amount + 1e-9)
            if amount <= 0:
                continue
            if shared and c.ad_id in shared["ads"]:
                shared_room -= amount
            allocations.append({"candidate": c, "amount": amount, "limited_by": limited_by})
            scope_room[c.scope_id] = room - amount
            remaining -= amount
        return allocations, remaining

    def _allocate_block(self, candidates: list[Candidate]) -> tuple[list[dict], float]:
        """Book at most one indivisible block at its signed price."""
        options = []
        for c in candidates:
            if not c.fundable or c.block_price is None or c.projected_outcomes is None:
                continue
            cap = c.scope["max_spend_usd"]
            if c.block_price > self.budget + 1e-9 or (cap is not None and c.block_price > cap + 1e-9):
                c.blocked.append("block price exceeds budget or scope cap")
                continue
            ev = self.evidence
            if ev and self.evidence_n(c) < int(ev["full_outcomes"]) and \
                    c.block_price > self.budget * self.evidence_n(c) / int(ev["full_outcomes"]) + 1e-9:
                c.blocked.append(f"block price is more than the evidence limit allows ({self.evidence_n(c)} of "
                                 f"{int(ev['full_outcomes'])} settled outcomes)")
                continue
            if self.objective == "net_value":
                if c.projected_net is None or c.projected_net <= 0:
                    continue
                key = (c.projected_net, c.projected_outcomes)
            else:
                key = (c.projected_outcomes, -c.block_price)
            options.append((key, c))
        if not options:
            return [], self.budget
        options.sort(key=lambda kc: (kc[0], kc[1].ad_id), reverse=True)
        best = options[0][1]
        amount = float(best.block_price)
        amount = int(amount) if amount.is_integer() else round(amount, 2)
        return [{"candidate": best, "amount": amount}], self.budget - amount
