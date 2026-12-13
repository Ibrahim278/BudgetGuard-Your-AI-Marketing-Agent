"""Builds the output.csv row (JSON columns + rationale) for one request."""
from __future__ import annotations

import json
import math
import re
from typing import Any

from .analysis import (add_days, analyze_comparison, best_segment, breakdown_notes, days_between, fmt_date,
                       ms_to_ts, reference_review, scope_label, sentences)
from .metrics import _r2
from .planner import Candidate, Planner
from .tools import DataStore, Tools, Trace

def delivery_days(deliveries: list[dict]) -> int:
    """Distinct days with delivery. An uploaded row can cover a date range (delivery_end_date); dataset rows are one day each."""
    days: set[str] = set()
    for d in deliveries:
        start = d["delivery_date"]
        end = d.get("delivery_end_date") or start
        n = days_between(start, end) if end > start else 0
        days.update(add_days(start, i) for i in range(min(n, 3660) + 1))
    return len(days)


TEST_WORDS = re.compile(
    r"(propos\w* [^.]*\btest|design (?:a |the )?(?:test|comparison)|recommend (?:a |one )?[^.]*\b(?:test|comparison)|"
    r"\bA/B test|follow-up|creative edit|\bopening|timestamp|\bidea\b|revise the next creative|testable sentence|"
    r"draft creative|new creative|test the second variant|\bexperiment\b|test next|next test|next edit|test a single|"
    r"(?:clean|controlled|useful) comparison|test was|what should happen to the test)", re.I)


def _money(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"${x:,.0f}" if abs(x - round(x)) < 1e-9 else f"${x:,.2f}"


def _num(x: float | None) -> Any:
    if x is None:
        return None
    x = round(float(x), 2)
    return int(x) if x.is_integer() else x


def _event_words(event: str) -> str:
    return event.replace("_", " ")


def _metric_words(metric: str) -> str:
    w = metric.replace("_", " ")
    return w[0].upper() + w[1:]


class PlanBuilder:
    def __init__(self, store: DataStore, req: dict):
        self.req = req
        self.trace = Trace(req["case_id"])
        self.t = Tools(store, self.trace, req["as_of"])
        self.p = Planner(self.t, req)
        self.op = req["secondary_operator"]
        self.limit = float(req["secondary_limit_pct"])
        self.refs: list[dict] = []
        self._ref_ids: set[str] = set()

    def ref(self, source_id: str | None, detail: str) -> None:
        if source_id and source_id not in self._ref_ids:
            self._ref_ids.add(source_id)
            self.refs.append({"source_id": source_id, "detail": detail})

    # ------------------------------------------------------------------
    def build(self) -> dict[str, Any]:
        req = self.req
        g = self.p.gather()
        cands: list[Candidate] = g["candidates"]
        allocs, remaining = self.p.allocate(cands)
        remaining = round(self.p.budget - sum(a["amount"] for a in allocs), 2)
        self.scopes = g["scopes"]
        self.cands = cands
        self.allocs = allocs
        self.remaining = remaining
        self.brief = g["brief"]

        self.ref(req["case_id"], self._case_detail())
        if self.brief:
            self.ref(self.brief["file"], f"{self.brief['brand']} brief: {self.brief['primary_metric']}")

        metrics = self._decision_metrics()
        comparisons, creative = self._comparisons_and_creative()
        self._creative_out = creative
        self._allocation_refs()
        rationale = self._rationale(comparisons)
        allocations_json = [{"ad_variant_id": a["candidate"].ad_id, "scope": {"scope_id": a["candidate"].scope_id},
                             "allocation_usd": _num(a["amount"])} for a in allocs]
        row = {
            "case_id": req["case_id"],
            "allocations_json": allocations_json,
            "unallocated_budget_usd": _num(remaining),
            "decision_metrics_json": metrics,
            "creative_recommendations_json": creative,
            "comparisons_json": comparisons,
            "evidence_refs_json": self.refs,
            "rationale": rationale,
        }
        self.trace.log("final_plan", {"budget": self.p.budget}, [a["ad_variant_id"] for a in allocations_json],
                       note=f"unallocated {remaining}")
        return {"row": row, "trace": self._trace_dict(), "llm_context": self._llm_context()}

    def _llm_context(self) -> dict:
        """What the optional model layer may see: the request, the computed plan and the creatives' text."""
        ads = {}
        for rec in getattr(self, "_creative_out", []) or []:
            a = self.t.s.ads.get(rec.get("ad_variant_id")) or {}
            if a:
                ads[a["ad_id"]] = {"copy": a.get("ad_copy"), "cta": a.get("cta"), "brand": a.get("brand"),
                                   "media_path": a.get("media_path")}
        req_text = self.p.terms.get("creative_requirement")
        visual = None
        if req_text and self.allocs:
            fc = self.allocs[0]["candidate"]
            a = self.t.s.ads.get(fc.ad_id) or {}
            if a.get("media_path"):
                visual = {"ad_id": fc.ad_id, "requirement": req_text,
                          "media_abs": str(self.t.s.root / a["media_path"])}
        return {"question": self.req["question"], "objective": self.req["objective"],
                "brand": self.brief["brand"] if self.brief else None,
                "primary": self._primary_phrase(),
                "guardrail": f"{self.req['secondary_metric'].replace('_', ' ')} {self._op_words()} {self.limit:g}%",
                "budget_usd": self.p.budget, "funded_ads": [a["candidate"].ad_id for a in self.allocs],
                "creative_ads": ads, "visual_check": visual}

    # ------------------------------------------------------------------
    def _case_detail(self) -> str:
        r = self.req
        obj = {"cost_per_outcome": "Lower cost per", "max_confirmed_outcomes": "Maximize confirmed",
               "net_value": "Maximize net value from"}.get(r["objective"], r["objective"])
        return (f"{obj} {_event_words(r['success_event'])}. Budget {_money(self.p.budget)}, evidence cutoff "
                f"{fmt_date(r['as_of'])}, {r['secondary_metric']} {self.op} {self.limit:g}%.")

    def _primary(self, c: Candidate) -> dict:
        obj = self.req["objective"]
        status = c.outcome_status
        if obj == "net_value":
            val = _num(c.net_value) if c.net_value is not None else None
            unit = "USD"
        elif obj == "max_confirmed_outcomes":
            val, unit = c.outcome, "count"
        else:
            val, unit = (_num(c.cpo) if c.cpo else None), "USD"
            if status == "confirmed" and c.outcome == 0:
                status = "unavailable"
        if val is None and status == "confirmed":
            status = "unavailable"
        return {"name": obj, "value": val, "unit": unit, "status": status}

    def _secondary(self, c: Candidate) -> dict:
        return {"name": self.req["secondary_metric"], "value": _num(c.secondary_rate), "unit": "percent",
                "numerator": c.secondary_num, "denominator": c.secondary_den, "status": c.secondary_status,
                "operator": self.op, "limit": _num(self.limit), "meets_limit": c.meets_limit}

    def _decision_metrics(self) -> list[dict]:
        out = []
        funded = {(a["candidate"].ad_id, a["candidate"].scope_id) for a in self.allocs}
        for c in self.cands:
            relevant = (c.scope["eligible"] == 1 and c.is_campaign_ad) or (c.ad_id, c.scope_id) in funded
            if not relevant:
                continue
            m = {"ad_variant_id": c.ad_id, "scope": {"scope_id": c.scope_id}, "spend_usd": _num(c.spend),
                 "qualifying_outcomes": c.outcome, "primary": self._primary(c), "secondary": self._secondary(c)}
            if c.projected_outcomes is not None:
                m["forecast"] = {"basis": "block price x historical outcomes per historical dollar, rounded down",
                                 "block_price_usd": _num(c.block_price), "projected_outcomes": c.projected_outcomes,
                                 "projected_net_value_usd": _num(c.projected_net), "status": "projected"}
            if c.unit_value is not None and self.req["objective"] == "net_value":
                m["unit_value_usd"] = _num(c.unit_value)
            if c.blocked:
                m["excluded_because"] = c.blocked
            out.append(m)
            self._candidate_refs(c)
        return out

    def _candidate_refs(self, c: Candidate) -> None:
        s = c.scope
        cap = "no stated cap" if s["max_spend_usd"] is None else f"spend cap {_money(s['max_spend_usd'])}"
        self.ref(c.scope_id, f"{'Eligible' if s['eligible'] else 'Ineligible'} placement: {scope_label(s)}, "
                             f"audience '{s['audience']}', {cap}.")
        for rid in c.outcome_reports:
            if c.outcome_status == "confirmed":
                self.ref(rid, f"{c.ad_id} in {s.get('region')}: {c.outcome} qualifying outcomes on {_money(c.spend)} spend.")
            else:
                self.ref(rid, f"{c.ad_id} in {s.get('region')}: qualifying outcome count {c.outcome_status} at cutoff.")
        for rid in c.secondary_reports:
            if c.secondary_status == "confirmed":
                self.ref(rid, f"{_metric_words(self.req['secondary_metric'])} {c.secondary_num} of {c.secondary_den}"
                              f" ({_r2(c.secondary_rate)}%) over {c.window_days} days for {c.ad_id}.")
            elif c.secondary_status == "pending":
                self.ref(rid, f"{_metric_words(self.req['secondary_metric'])} for {c.ad_id} is pending; expected "
                              f"{fmt_date(c.secondary_settles)}.")
            else:
                self.ref(rid, f"{_metric_words(self.req['secondary_metric'])} for {c.ad_id} has no usable value.")

    def _allocation_refs(self) -> None:
        for a in self.allocs:
            c = a["candidate"]
            for d in c.deliveries:
                self.ref(d["delivery_id"], f"{c.ad_id} ran in {c.scope.get('region')} on {fmt_date(d['delivery_date'])}: "
                                           f"{_money(float(d['spend_usd']))} spend, {d['impressions']:,} impressions, {d['clicks']:,} clicks.")
            for lid in c.ad_cap_ids:
                lim = next((l for l in self.t.s.limits_by_scope.get(c.scope_id, []) if l["limit_id"] == lid), None)
                if lim:
                    cap = f"{_money(lim['max_spend_usd'])} spend" if lim["max_spend_usd"] is not None else f"{lim['remaining_capacity']} units"
                    self.ref(lid, f"Active ad limit for {c.ad_id}: {cap} (effective {fmt_date(lim['effective_on'])}). {lim['reason'][:160]}")
            self.ref(c.ad_id, f"Creative: “{sentences(self.t.s.ads.get(c.ad_id, {}).get('ad_copy') or '')[:1] and sentences(self.t.s.ads[c.ad_id]['ad_copy'])[0]}” CTA {self.t.s.ads.get(c.ad_id, {}).get('cta')}.")

    # ------------------------------------------------------------------
    def _comparisons_and_creative(self) -> tuple[list[dict], list[dict]]:
        q = self.req["question"]
        comps: list[dict] = []
        creative: list[dict] = []
        dids = [d["delivery_id"] for c in self.cands for d in c.deliveries]
        self.analyzed = []
        for comp in self.t.get_ab_tests(dids):
            a = analyze_comparison(self.t, comp, self.req)
            self.analyzed.append(a)
            comps.append(self._analyzed_json(a))
            self.ref(a["comparison_id"], f"Completed comparison reported {fmt_date(a['reported_on'])}; varied: {', '.join(a['varied'])}; "
                                         f"{'isolates one element' if a['isolated'] else 'changes more than one element, so credit applies to the full ad'}.")
            for arm in a["arms"]:
                for did in arm["deliveries"]:
                    d = self.t.s.deliveries[did]
                    self.ref(did, f"{arm['arm_id']} delivery: {d['ad_id']} spent {_money(float(d['spend_usd']))} on {fmt_date(d['delivery_date'])}.")

        # reference / peer benchmark
        self.reference = None
        rd = self.p.terms.get("reference_delivery")
        if rd:
            self.reference = reference_review(self.t, rd, self.req, self.scopes)
            ref = self.reference
            counts = (f"{ref['clicks']:,} clicks on {ref['impressions']:,} impressions; "
                      if ref.get("impressions") else "")
            self.ref(rd, f"Reference extract: {ref.get('brand')} {ref.get('ad_id')} ({ref.get('ad_source')}); {counts}"
                         f"{'usable benchmark' if ref['usable'] else 'not a usable benchmark: ' + '; '.join(ref['reasons'][:3])}.")
            for sid in ref["source_ids"][1:]:
                self.ref(sid, f"Report attached to reference extract {rd}.")
        peer_ads = self._peer_ads()

        wants_test = bool(TEST_WORDS.search(q))
        zero_ad = self.p.terms.get("zero_count_test_ad")
        if zero_ad:
            # only markets this request can fund; another market's count says nothing about this cohort
            zc = [c for c in self.cands if c.ad_id == zero_ad and c.outcome_status == "confirmed" and c.scope.get("eligible") == 1]
            wants_test = any(c.outcome == 0 for c in zc)
            self.zero_rule = {"ad": zero_ad, "settled_zero": wants_test,
                              "status": zc[0].outcome if zc else "not settled"}
        else:
            self.zero_rule = None
        req_text = self.p.terms.get("creative_requirement")
        if req_text and self.allocs:
            fc = self.allocs[0]["candidate"]
            fad = self.t.inspect_creative(fc.ad_id)
            creative.append({"ad_variant_id": fc.ad_id, "element": "approved creative", "reference": fad.get("media_path"),
                             "proposed_change": f"Keep as delivered: the {req_text} must stay visible, with the current copy and CTA \u201c{fad.get('cta')}\u201d.",
                             "reason": "The placement review requires it; variants without it are excluded.", "source_id": fc.ad_id})
            self.ref(fc.ad_id, f"{fc.ad_id} media {fad.get('media_path')} matches the placement requirement '{req_text}'.")
        base = self._test_base_candidate()
        if base is None or not wants_test:
            return comps, creative

        # creative recommendation + proposed test
        rec, varied, arms = self._creative_idea(base, peer_ads)
        if rec:
            creative.append(rec)
        region = base.scope.get("region")
        held = [f"{region} audience", "placement", "offer", "CTA", "delivery dates", "spend per arm"]
        if varied and "CTA" in varied[0]:
            held.remove("CTA")
        test = {
            "status": "proposed", "comparison_id": None, "arms": arms, "varied": varied, "held_fixed": held,
            "decision_rule": (f"Switch if the edit lowers {self._primary_phrase()} and "
                              f"{self.req['secondary_metric'].replace('_', ' ')} stays {self._op_words()} {self.limit:g}% "
                              f"after both arms settle; otherwise keep the current version."),
        }
        arm_cost = self.p.terms.get("test_arm_cost")
        if arm_cost:
            fee = self.p.terms.get("test_fee", 0.0)
            est = 2 * arm_cost + fee
            test["estimated_cost_usd"] = _num(est)
            test["cost_breakdown"] = {"per_arm_usd": _num(arm_cost), "arms": 2, "one_time_fee_usd": _num(fee)}
            test["available_for_test_usd"] = _num(self.remaining)
            if base.cpo:
                exp = int(arm_cost // base.cpo)
                test["expected_outcomes_per_arm"] = exp
                test["readout_note"] = (f"At the current {_money(base.cpo)} per outcome, each {_money(arm_cost)} arm should yield about {exp} "
                                        f"{_event_words(self.req['success_event'])}; "
                                        + ("treat a difference of one or two as noise." if exp < 20 else "enough to read a clear difference."))
            test["fits_budget"] = bool(self.remaining + 1e-9 >= est)
            if not test["fits_budget"]:
                test["shortfall_usd"] = _num(est - self.remaining)
                test["affordable_per_arm_usd"] = _num(max(self.remaining - fee, 0) / 2)
        if not arm_cost and base.cpo:
            # no price in the brief: size each arm to read a difference, from the observed cost per outcome
            target = 20
            per_arm = math.ceil(target * base.cpo)
            lag = self._settle_lag(base)
            test["sizing"] = {"min_outcomes_per_arm": target, "per_arm_usd": per_arm,
                              "basis": f"{target} outcomes at the observed {_money(base.cpo)} per outcome",
                              "readout_after_days": 1 + lag,
                              "covered_by_unallocated": bool(self.remaining + 1e-9 >= 2 * per_arm)}
        review = self._review_date()
        if review:
            lag = self._settle_lag(base)
            ready = add_days(self.req["as_of"], 1 + lag)
            test["timing"] = {"delivery_days": 1, "reporting_days": lag, "earliest_readout": ready, "review_date": review}
            test["fits_deadline"] = ready <= review
        comps.append(test)
        return comps, creative

    def _analyzed_json(self, a: dict) -> dict:
        arms_txt = []
        for arm in a["arms"]:
            sec = (f"{arm['secondary_num']} of {arm['secondary_den']} ({arm['secondary_rate']}%, "
                   f"{'meets' if arm['meets_limit'] else 'misses'} the {self.limit:g}% limit)"
                   if arm["secondary_rate"] is not None else "secondary result pending")
            out = (f"{arm['outcomes']} outcomes on {_money(arm['spend'])} ({_money(arm['cpo'])} each)"
                   if arm["outcomes"] is not None else f"outcomes pending on {_money(arm['spend'])}")
            pooled = f" pooled across {', '.join(arm['deliveries'])}" if len(arm["deliveries"]) > 1 else ""
            arms_txt.append(f"{arm['arm_id']} ({', '.join(arm['ads'])}{pooled}): {out}; {self.req['secondary_metric']} {sec}")
        credit = ("The design isolates this single change, so the difference can be credited to it."
                  if a["isolated"] else
                  "More than one element differs between the served ads, so the result supports the full ad only, not a single element.")
        win = None
        scored = [x for x in a["arms"] if x["cpo"] is not None]
        if scored:
            passing = [x for x in scored if x["meets_limit"]]
            pool = passing or scored
            win = min(pool, key=lambda x: x["cpo"]) if self.req["objective"] != "max_confirmed_outcomes" else max(pool, key=lambda x: x["outcomes"])
        finding = "; ".join(arms_txt) + ". " + credit
        if win:
            finding += f" Best arm inside the limit: {win['arm_id']} ({', '.join(win['ads'])})." if win.get("meets_limit") else " No arm clears the secondary limit."
        return {
            "status": "analyzed", "comparison_id": a["comparison_id"], "arms": [x["arm_id"] for x in a["arms"]],
            "varied": a["varied"], "held_fixed": a["held_fixed"], "finding": finding,
            "arm_results": [{"arm_id": x["arm_id"], "ad_variant_ids": x["ads"], "delivery_ids": x["deliveries"],
                             "spend_usd": _num(x["spend"]), "qualifying_outcomes": x["outcomes"],
                             "cost_per_outcome": x["cpo"], "secondary_value": x["secondary_rate"],
                             "secondary_numerator": x["secondary_num"], "secondary_denominator": x["secondary_den"],
                             "meets_limit": x["meets_limit"], "pending": x["pending"]} for x in a["arms"]],
            "isolates_single_element": a["isolated"], "randomized": a["randomized"],
        }

    def _peer_ads(self) -> list[dict]:
        names = []
        for a in self.t.s.ads.values():
            if a["ad_source"] == "peer" and a["campaign_id"] == self.req["campaign_id"] and a["brand"] and a["brand"] in self.req["question"]:
                names.append(self.t.inspect_creative(a["ad_id"]))
        if self.reference and self.reference.get("ad_id"):
            ra = self.t.s.ads.get(self.reference["ad_id"])
            if ra and ra["ad_source"] == "peer" and all(ra["ad_id"] != x["ad_id"] for x in names):
                names.append(self.t.inspect_creative(ra["ad_id"]))
        return names

    def _test_base_candidate(self) -> Candidate | None:
        if self.zero_rule and self.zero_rule["settled_zero"]:
            zs = [c for c in self.cands if c.ad_id == self.zero_rule["ad"] and c.scope["eligible"] == 1]
            if zs:
                return zs[0]
        if self.allocs:
            return self.allocs[0]["candidate"]
        zero_ad = self.p.terms.get("zero_count_test_ad")
        pool = [c for c in self.cands if c.is_campaign_ad and (not zero_ad or c.ad_id == zero_ad)]
        pool.sort(key=lambda c: (c.scope["eligible"] != 1, c.cpo is None, c.cpo or 0))
        return pool[0] if pool else None

    def _creative_idea(self, base: Candidate, peer_ads: list[dict]) -> tuple[dict | None, list[str], list[str]]:
        ad = self.t.inspect_creative(base.ad_id)
        q = self.req["question"]
        # 1) video: move the strongest-responding segment to the opening
        seg = best_segment(self.t, [d["delivery_id"] for d in base.deliveries])
        if seg and seg["segment"]["segment_start_ms"] > seg["opening"]["segment_start_ms"]:
            s = seg["segment"]
            ref = f"{ms_to_ts(s['segment_start_ms'])}–{ms_to_ts(s['segment_end_ms'])}"
            self.ref(s["segment_report_id"], f"{base.ad_id} segment {ref}: {s['cta_clicks']} CTA clicks from "
                                             f"{s['playbacks_at_start']} playbacks ({seg['rate']:.2f} per 100) vs "
                                             f"{seg['opening_rate']:.2f} per 100 in the opening window.")
            self.ref(seg["opening"]["segment_report_id"], f"Opening window {ms_to_ts(seg['opening']['segment_start_ms'])}–"
                                                          f"{ms_to_ts(seg['opening']['segment_end_ms'])} of the delivered {base.ad_id} video.")
            rec = {"ad_variant_id": base.ad_id, "element": "video opening", "reference": ref,
                   "proposed_change": f"Cut a version that opens on the {ref} moment of the linked video and keep the rest of the edit.",
                   "reason": f"That window drew {seg['rate']:.2f} CTA clicks per 100 playbacks versus {seg['opening_rate']:.2f} in the opening. "
                             "Fund the cut only if qualifying outcomes confirm it.",
                   "source_id": s["segment_report_id"]}
            rec["brief"] = self._brief(base, ad, f"move the {ref} footage to the first seconds", ["rest of the edit", "copy", "CTA", "offer", "audience"])
            return rec, ["opening scene"], [f"current {base.ad_id} opening", f"{base.ad_id} opening on {ref}"]
        # 2) a draft creative question stated in the request
        topic = self._test_topic()
        dq = re.search(r"draft creative question is [‘'\"]([^’'\"]+)[’'\"]", q)
        if not dq and topic:
            copy_lines = sentences(ad.get("ad_copy") or "")
            rec = {"ad_variant_id": base.ad_id, "element": topic, "reference": copy_lines[0] if copy_lines else None,
                   "proposed_change": f"Make one variant of {base.ad_id} that changes only the {topic}; keep media, offer, CTA and audience as delivered.",
                   "reason": f"The request asks whether the {topic} moves {_event_words(self.req['success_event'])}; a single-change arm isolates it.",
                   "source_id": base.ad_id}
            self.ref(base.ad_id, f"Current {base.ad_id} copy opens with \u201c{copy_lines[0] if copy_lines else ''}\u201d; CTA {ad.get('cta')}.")
            rec["brief"] = self._brief(base, ad, f"the {topic}", ["media", "offer", "CTA", "audience", "placement"])
            return rec, [topic], [f"current {base.ad_id}", f"{base.ad_id} with the {topic} change"]
        copy_lines = sentences(ad.get("ad_copy") or "")
        if dq:
            question = dq.group(1).rstrip("?")
            rec = {"ad_variant_id": base.ad_id, "element": "creative order", "reference": copy_lines[0] if copy_lines else None,
                   "proposed_change": f"Build a single-change variant that answers: {question}.",
                   "reason": "The client's draft question; test it against the funded version once approved.", "source_id": base.ad_id}
            rec["brief"] = self._brief(base, ad, question, ["media", "offer", "CTA", "audience"])
            return rec, [question], [f"current {base.ad_id}", f"{base.ad_id} with the change"]
        # 3) peer creative idea
        if peer_ads:
            peer = peer_ads[0]
            line = (sentences(peer.get("ad_copy") or "") or [""])[0]
            self.ref(peer["ad_id"], f"Peer creative from {peer['brand']}: “{line}” (CTA {peer.get('cta')}).")
            rec = {"ad_variant_id": base.ad_id, "element": "opening line",
                   "reference": line, "proposed_change": f"Test an opening line that borrows the peer's angle (“{line[:90]}”) using only claims the client can offer.",
                   "reason": f"Idea only: {peer['brand']} results are not a like-for-like benchmark for this client's qualifying outcome.",
                   "source_id": peer["ad_id"]}
            rec["brief"] = self._brief(base, ad, "opening line of the copy", ["media", "offer", "CTA", "audience", "claims the client can support"])
            return rec, ["opening line"], [f"current {base.ad_id} copy", f"{base.ad_id} with peer-inspired opening line"]
        # 4) single copy-line edit on the funded ad
        first = copy_lines[0] if copy_lines else None
        rec = {"ad_variant_id": base.ad_id, "element": "opening line of the copy", "reference": first,
               "proposed_change": f"Test one clearer first line that states the qualifying step ({_event_words(self.req['success_event'])}) up front; keep media and CTA unchanged.",
               "reason": "One controlled copy change is the cleanest way to learn what moves the qualifying outcome.",
               "source_id": base.ad_id}
        self.ref(base.ad_id, f"Current copy opens with “{first}”.")
        rec["brief"] = self._brief(base, ad, "first line of the copy", ["media", "offer", "CTA", "audience"])
        return rec, ["opening line of the copy"], [f"current {base.ad_id} copy", f"{base.ad_id} with a revised first line"]

    def _brief(self, base: Candidate, ad: dict, change: str, keep: list[str]) -> dict:
        """A production brief for the creative edit, built only from the delivered ad and its evidence."""
        m = ad.get("media") or {}
        fmt = None
        if m.get("type") == "video":
            dur = m.get("duration_s")
            fmt = f"video{f' {dur:g}s' if isinstance(dur, (int, float)) else ''}"
        elif m.get("type"):
            fmt = m["type"]
        if m.get("width") and m.get("height"):
            fmt = f"{fmt or 'media'} {m['width']}x{m['height']} ({m.get('orientation', '')})".replace(" ()", "")
        lines = sentences(ad.get("ad_copy") or "")
        brief = {"base_ad": base.ad_id, "media_file": ad.get("media_path"), "format": fmt,
                 "current_opening_line": lines[0] if lines else None, "current_cta": ad.get("cta"),
                 "change_only": change, "keep_unchanged": keep,
                 "success_check": f"{self._primary_phrase()}, "
                                  f"read only after outcomes settle",
                 "guardrail": f"{self.req['secondary_metric'].replace('_', ' ')} {self._op_words()} {self.limit:g}%"}
        if base.cpo:
            brief["baseline_cost_per_outcome_usd"] = _num(round(base.cpo, 2))
        return {k: v for k, v in brief.items() if v is not None}

    def _test_topic(self) -> str | None:
        q = self.req["question"]
        pats = [r"(text-only) A/B test for the ([\w -]+?)\.", r"test that gives buyers (a [\w -]+?) earlier",
                r"whether (a [\w -]+?) helps", r"test(?:s)? whether (a [\w -]+?) makes", r"surfaces (the [\w -]+?) before",
                r"test of the (sentence about [\w -]+?)(?: and|\.)", r"(opening line)", r"(model-check opening)"]
        for pt in pats:
            m = re.search(pt, q, re.I)
            if m:
                return " ".join(g for g in m.groups() if g).strip()
        return None

    # ------------------------------------------------------------------
    def _answers(self, comparisons: list[dict]) -> list[str]:
        """Direct answers to the recurring question types, computed from the evidence."""
        q = self.req["question"]
        out: list[str] = []
        lim = self.limit
        sec = self.req["secondary_metric"].replace("_", " ")
        funded = [a["candidate"] for a in self.allocs]
        # cushion to the limit
        if re.search(r"cushion|percentage-point|how close|gap", q, re.I):
            for c in funded:
                if c.secondary_rate is not None:
                    gap = (lim - c.secondary_rate) if self.op in ("<=", "<") else (c.secondary_rate - lim)
                    out.append(f"{c.ad_id} in {c.scope.get('region')} sits at {_r2(c.secondary_rate)}%, {abs(_r2(gap))} points "
                               f"{'inside' if gap >= 0 else 'outside'} the {lim:g}% limit.")
        # one-more-failure stress test / tolerable failures
        if re.search(r"one additional|second (?:return|substitution|failure|cancel)|stress|tolerate|largest number of|one of the currently verified|were reversed", q, re.I):
            for c in funded or [x for x in self.cands if x.scope["eligible"] == 1 and x.secondary_den][:1]:
                if c.secondary_num is None or not c.secondary_den:
                    continue
                n, d = c.secondary_num, c.secondary_den
                if self.op in ("<=", "<"):
                    worse = 100.0 * (n + 1) / d
                    tol = int(lim * d // 100) if self.op == "<=" else int((lim * d - 1e-9) // 100)
                    out.append(f"Stress test for {c.ad_id}: {n + 1} of {d} would be {worse:.2f}%, which "
                               f"{'still meets' if worse <= lim + 1e-9 else 'breaks'} the {lim:g}% limit; the cohort tolerates at most {tol} of {d}.")
                else:
                    worse = 100.0 * (n - 1) / d
                    out.append(f"Stress test for {c.ad_id}: one fewer success gives {n - 1} of {d} = {worse:.2f}%, which "
                               f"{'still meets' if worse >= lim - 1e-9 else 'falls below'} the {lim:g}% floor.")
                if c.unit_value is not None and re.search(r"reversed|dollar impact", q, re.I):
                    out.append(f"Reversing one credited order for {c.ad_id} costs {_money(c.unit_value - self.p.incentive)} of net value.")
        # per $100 / per dollar
        if re.search(r"per \$100", q):
            for c in sorted(funded, key=lambda c: -(c.outcome or 0) / (c.spend or 1)):
                out.append(f"{c.ad_id} in {c.scope.get('region')}: {100.0 * c.outcome / c.spend:.2f} outcomes per $100 of observed spend.")
        if re.search(r"per dollar", q, re.I) and self.req["objective"] == "net_value":
            for c in sorted(funded, key=lambda c: -(c.net_value or 0) / (c.spend or 1)):
                out.append(f"{c.ad_id} in {c.scope.get('region')}: {_money(c.net_value / c.spend)} net contribution per observed ad dollar.")
        # conversion rates from funnel to outcome
        if re.search(r"share of .*(?:starts|reached)|attendance rate|reached delivery", q, re.I):
            for c in funded:
                if c.funnel and c.outcome is not None:
                    k, v = max(c.funnel.items(), key=lambda kv: kv[1])
                    out.append(f"{c.ad_id} in {c.scope.get('region')}: {c.outcome} of {v} {k.replace('_', ' ')} ({100.0 * c.outcome / v:.2f}%) reached the qualifying outcome.")
        # combined figure across funded cohorts
        if re.search(r"combined|one cost-per|single figure", q, re.I) and len(funded) > 1:
            sp = sum(c.spend for c in funded)
            oc = sum(c.outcome or 0 for c in funded)
            nn = sum(c.secondary_num or 0 for c in funded)
            dd = sum(c.secondary_den or 0 for c in funded)
            out.append(f"Combined across the funded cohorts: {oc} outcomes on {_money(sp)} ({_money(sp / oc) if oc else 'n/a'} each), "
                       f"{sec} {nn} of {dd}{f' ({100.0 * nn / dd:.2f}%)' if dd else ''}.")
        # spare room if more money arrives
        if re.search(r"another dollar|still have room|could still expand|new money|absorb the unused|reopen", q, re.I):
            used: dict[str, float] = {}
            for a in self.allocs:
                used[a["candidate"].scope_id] = used.get(a["candidate"].scope_id, 0) + a["amount"]
            for c in funded:
                cap = c.scope["max_spend_usd"]
                lim_ad = c.ad_cap
                room = min(x for x in [cap - used[c.scope_id] if cap is not None else float("inf"),
                                        lim_ad - used[c.scope_id] if lim_ad is not None else float("inf")])
                out.append(f"{c.ad_id} in {c.scope.get('region')} {'is at its cap' if room <= 0 else f'could take {_money(room)} more'}.")
            closed = [c for c in self.cands if c.is_campaign_ad and c.scope["eligible"] == 1 and c.cpo and
                      ("scope has no spend room" in c.blocked or "ad-specific limit is $0" in c.blocked)]
            for c in sorted(closed, key=lambda c: c.cpo)[:1]:
                out.append(f"Ask to reopen {c.ad_id} in {c.scope.get('region')}: it cost {_money(c.cpo)} per outcome historically but has no room today.")
        # "can we commit the money today?"
        if re.search(r"commit[^.?]*today|spend[^.?]*today", q, re.I):
            spent = sum(a["amount"] for a in self.allocs)
            dl = self.req.get("decision_deadline")
            when = f" before the {fmt_date(dl)} deadline" if dl else ""
            if spent and self.remaining <= 0:
                out.append(f"Yes: commit all {_money(spent)} today{when}.")
            elif spent:
                out.append(f"Partly: commit {_money(spent)} today{when} and hold {_money(self.remaining)}.")
            else:
                out.append(f"No: hold the full {_money(self.p.budget)} today; nothing qualifies yet.")
        # which reported counts back the plan
        if re.search(r"which reported counts|which counts|which (?:reports|numbers) support", q, re.I):
            for c in funded:
                if c.outcome_reports and c.outcome_status == "confirmed":
                    out.append(f"{c.ad_id} rests on {', '.join(c.outcome_reports)}: {c.outcome} confirmed outcomes at the cutoff.")
        # minimum-outcome rule
        mo = self.p.terms.get("min_outcomes")
        if mo:
            for c in funded:
                if c.outcome is not None and c.outcome >= mo:
                    out.append(f"{c.ad_id} has {c.outcome} confirmed outcomes, which clears the {mo}-outcome rule.")
            unproven = sorted({c.ad_id for c in self.cands if c.is_campaign_ad and c.scope["eligible"] == 1 and c.outcome is not None and c.outcome < mo})
            if unproven:
                out.append(f"Unproven under the {mo}-outcome rule: {', '.join(unproven)}; they get no money today.")
        # A/B report questions
        for a in getattr(self, "analyzed", []):
            arms = a["arms"]
            if len(arms) < 2:
                continue
            ctrl, trt = arms[0], arms[-1]
            if ctrl["cpo"] and trt["cpo"]:
                change = 100.0 * (ctrl["cpo"] - trt["cpo"]) / ctrl["cpo"]
                lift = (100.0 * (trt["outcomes"] - ctrl["outcomes"]) / ctrl["outcomes"]) if ctrl["outcomes"] else None
                what = a["varied"][0] if a["isolated"] else " + ".join(a["varied"])
                claim = (f"{a['comparison_id']}: the {what} moved cost per outcome from {_money(ctrl['cpo'])} to {_money(trt['cpo'])} "
                         f"({abs(change):.1f}% {'cheaper' if change >= 0 else 'more expensive'})" + (f" and outcomes {lift:+.1f}%" if lift is not None else "") +
                         (" with spend held equal" if abs(ctrl["spend"] - trt["spend"]) < 0.01 else "") + ".")
                if not a["isolated"]:
                    claim += " Several elements changed, so only the full treatment ad can take the credit."
                out.append(claim)
            if re.search(r"apply the proposed creative edit|before the next flight|can we claim|carry(?:ied)? forward", q, re.I):
                ready = trt["meets_limit"] and trt["cpo"] is not None and (ctrl["cpo"] is None or trt["cpo"] <= ctrl["cpo"])
                if trt["pending"]:
                    out.append(f"Not yet: the treatment arm still has {', '.join(trt['pending'][:2])} at the cutoff, so the edit cannot go into the next flight on this evidence.")
                elif ready:
                    repeat = sorted({scope_label(c.scope) for c in self.cands if c.is_campaign_ad and c.scope["eligible"] == 1
                                     and any(ad in ctrl["ads"] + trt["ads"] for ad in [c.ad_id]) and not ("scope not eligible" in c.blocked)})
                    out.append(f"Yes: the treatment cleared the {lim:g}% limit and was cheaper" +
                               (f"; repeat it where it is eligible: {', '.join(repeat)}." if repeat else "."))
                else:
                    out.append("No: the treatment did not beat the control inside the secondary limit.")
        # peer engagement target
        if self.reference and re.search(r"engagement target|benchmark", q, re.I):
            r = self.reference
            if r.get("impressions"):
                ctr = 100.0 * r["clicks"] / r["impressions"]
                own = [c for c in funded if c.impressions]
                own_txt = "; ".join(f"{c.ad_id} {100.0 * c.clicks / c.impressions:.2f}%" for c in own)
                out.append(f"{r['delivery_id']} shows a {ctr:.2f}% click-through rate" + (f" versus {own_txt} for the funded client ad" if own_txt else "") +
                           f", but it is {'usable' if r['usable'] else 'not usable'} as a target: " +
                           ("; ".join(x.rstrip(".") for x in r["reasons"][:3]) if r["reasons"] else "same goal, audience and window") + ".")
        # placement review: what to keep visible
        req_text = self.p.terms.get("creative_requirement")
        if req_text and funded:
            out.append(f"Keep the approved {req_text} visible in {funded[0].ad_id}; other variants do not match the placement requirement.")
        return out

    def _ranked_behind(self, funded: set) -> list[str]:
        """Options that pass every check but lost on the primary metric: say why they get nothing."""
        if not self.allocs or self.req["objective"] == "net_value":
            return []
        best = min((a["candidate"] for a in self.allocs if a["candidate"].cpo), key=lambda c: c.cpo, default=None)
        out = []
        behind = [c for c in self.cands if c.is_campaign_ad and c.fundable and (c.ad_id, c.scope_id) not in funded
                  and c.cpo and best and c.cpo > best.cpo]
        for c in sorted(behind, key=lambda c: c.cpo)[:2]:
            out.append(f"{c.ad_id} in {scope_label(c.scope)} also passes but costs {_money(c.cpo)} per outcome against "
                       f"{_money(best.cpo)} for {best.ad_id}, so it ranks behind.")
        return out

    def _room_breakdown(self) -> str | None:
        """Among the scopes the ads ran in, the one dimension that separates a funded scope from one with no room."""
        from .analysis import DIMENSIONS
        funded = {a["candidate"].scope_id: a["candidate"].scope for a in self.allocs}
        others = {c.scope_id: c.scope for c in self.cands if c.scope_id not in funded and c.scope["eligible"] == 1
                  and c.blocked and "no spend room" in " ".join(map(str, c.blocked))}
        best = None
        for f in funded.values():
            for o in others.values():
                diff = [k for k in DIMENSIONS if k != "audience" and (f.get(k) or "") != (o.get(k) or "")]
                if diff and (best is None or len(diff) < len(best[2])):
                    best = (f, o, diff)
        if not best or len(best[2]) > 2:
            return None
        f, o, diff = best
        what = " and ".join(diff)
        fv = " ".join(str(f.get(k)) for k in diff)
        ov = " ".join(str(o.get(k)) for k in diff)
        cap = o["max_spend_usd"]
        return (f"The breakdown that matters is {what}: {fv} ({f['scope_id']}) has room, while {ov} "
                f"({o['scope_id']}) has {'a $0 cap' if cap == 0 else 'no room left'}, so the same ads cannot be bought there.")

    def _what_would_change(self) -> list[str]:
        """The evidence that would move money: the funded ads' margin and the pending options."""
        out = []
        for a in self.allocs[:2]:
            c = a["candidate"]
            if c.secondary_num is None or not c.secondary_den or self.op not in ("<=", "<"):
                continue
            n, d = c.secondary_num, c.secondary_den
            tol = int(self.limit * d // 100) if self.op == "<=" else int((self.limit * d - 1e-9) // 100)
            span = f" from {c.window_days} days of reports" if c.window_days else ""
            ddays = delivery_days(c.deliveries)
            if ddays and ddays <= 3:
                span += f", and only {ddays} day{'s' if ddays > 1 else ''} of delivery"
            lead = "What would change the plan: " if not out else "Likewise, "
            out.append(f"{lead}{c.ad_id} stays funded while its {self.req['secondary_metric'].replace('_', ' ')} "
                       f"holds at {tol} of {d} or fewer (now {n}{span}); recheck before scaling, since a larger spend may not repeat "
                       f"the observed cost per outcome.")
        pending = [c for c in self.cands if c.is_campaign_ad and c.scope["eligible"] == 1 and c.secondary_settles
                   and c.blocked and str(c.blocked[0]).startswith("secondary metric pending")]
        for c in sorted(pending, key=lambda c: c.secondary_settles)[:1]:
            out.append(f"Revisit {c.ad_id} in {c.scope.get('region')} once its pending report settles on {fmt_date(c.secondary_settles)}; "
                       f"if it lands inside the limit it can take the held money.")
        return out

    def _review_date(self) -> str | None:
        q = self.req["question"]
        m = re.search(r"(?:review|readout|result)[^.]*?(\d{4}-\d{2}-\d{2})", q) or \
            re.search(r"test slot is (?:on )?([A-Z][a-z]+ \d{1,2})", q)
        if m and re.match(r"\d{4}", m.group(1)):
            if "effective" in q[max(0, m.start(1) - 40):m.start(1)]:
                return None
            return m.group(1)
        return None

    def _settle_lag(self, c: Candidate) -> int:
        lags = []
        for d in c.deliveries:
            for r in self.t.s.secondary_by_delivery.get(d["delivery_id"], []) + self.t.s.outcomes_by_delivery.get(d["delivery_id"], []):
                if r["reported_on"] <= self.req["as_of"]:
                    lags.append(days_between(d["delivery_date"], r["reported_on"]))
        return max(lags) if lags else (c.window_days or 7)

    def _primary_phrase(self) -> str:
        e = _event_words(self.req["success_event"])
        return {"cost_per_outcome": f"cost per {e}", "max_confirmed_outcomes": f"confirmed {e} per dollar",
                "net_value": f"net contribution per dollar from {e}"}.get(self.req["objective"], e)

    def _op_words(self) -> str:
        return {"<=": "at or below", ">=": "at or above", "<": "below", ">": "above"}.get(self.op, self.op)

    # ------------------------------------------------------------------
    def _rationale(self, comparisons: list[dict]) -> str:
        parts = self._answers(comparisons)
        lim = f"{self.limit:g}%"
        sec = self.req["secondary_metric"].replace("_", " ")
        for a in self.allocs:
            c = a["candidate"]
            if self.p.terms.get("block_mode") and c.projected_outcomes is not None:
                extra = f", projecting {c.projected_outcomes} outcomes" + (f" and {_money(c.projected_net)} net value" if c.projected_net is not None else "")
                parts.append(f"Book {c.ad_id} in {c.scope.get('region')} as one {_money(a['amount'])} block{extra}; {sec} {c.secondary_num} of {c.secondary_den} ({_r2(c.secondary_rate)}%) is {self._op_words()} {lim}.")
                continue
            metric = (f"{_money(c.cpo)} per outcome" if self.req["objective"] != "net_value"
                      else f"{_money(c.net_value)} net on {_money(c.spend)}")
            set_by = f"; the amount is set by {a['limited_by']}" if a.get("limited_by") else ""
            parts.append(f"Fund {c.ad_id} in {c.scope.get('region')} with {_money(a['amount'])} ({metric}; {sec} "
                         f"{c.secondary_num}/{c.secondary_den} = {_r2(c.secondary_rate)}% vs {self.op} {lim}{set_by}).")
        # strongest rejected alternative
        funded = {(a["candidate"].ad_id, a["candidate"].scope_id) for a in self.allocs}
        rejected = [c for c in self.cands if c.is_campaign_ad and c.scope["eligible"] == 1 and (c.ad_id, c.scope_id) not in funded and c.blocked]
        rejected.sort(key=lambda c: (c.cpo is None, c.cpo or 0))
        for c in rejected[:2]:
            why = c.blocked[0]
            if why == "misses secondary limit":
                why = f"misses the limit at {_r2(c.secondary_rate)}%"
            elif why.startswith("secondary metric pending"):
                why = f"its {sec} is pending until {fmt_date(c.secondary_settles)}"
            parts.append(f"Skip {c.ad_id} in {scope_label(c.scope)}: {why}.")
        parts += self._ranked_behind(funded)
        if self.p.terms.get("shared_cap"):
            sc = self.p.terms["shared_cap"]
            parts.append(f"The shared cap for {' and '.join(sc['ads'])} is {_money(sc['amount'])} (effective {fmt_date(sc['effective_on'])}).")
        if self.reference:
            r = self.reference
            parts.append(f"{r['delivery_id']} is {'a usable' if r['usable'] else 'not a usable'} benchmark" +
                         (f" ({r['reasons'][0]})." if r["reasons"] else "."))
        room_note = self._room_breakdown() if re.search(r"breakdown", self.req["question"], re.I) else None
        notes = [] if room_note else breakdown_notes(self.scopes)
        if room_note:
            parts.append(room_note)
        if notes and re.search(r"breakdown|audience|bookable|eligible", self.req["question"], re.I):
            seen = {c.scope_id for c in self.cands}
            notes.sort(key=lambda n: -((n["eligible"]["scope_id"] in seen) + (n["ineligible"]["scope_id"] in seen)))
            n = notes[0]
            for sc in (n["eligible"], n["ineligible"]):
                self.ref(sc["scope_id"], f"{'Eligible' if sc['eligible'] else 'Ineligible'} placement: {scope_label(sc)}.")
            parts.append(f"The breakdown that matters is {n['dimension']}: {n['eligible'].get(n['dimension'])} is eligible, {n['ineligible'].get(n['dimension'])} is not.")
        for comp in comparisons:
            if comp["status"] == "analyzed":
                parts.append(f"{comp['comparison_id']} {'isolates ' + comp['varied'][0] if comp['isolates_single_element'] else 'changed ' + ', '.join(comp['varied']) + ', so only the full ad gets credit'}.")
            elif comp["status"] == "proposed" and "sizing" in comp:
                z = comp["sizing"]
                parts.append(f"Size the proposed test at about {_money(z['per_arm_usd'])} per arm ({z['basis']}) and read it "
                             f"{z['readout_after_days']} days after launch, once outcomes settle.")
            elif comp["status"] == "proposed" and "fits_budget" in comp:
                parts.append(f"The proposed test costs {_money(comp['estimated_cost_usd'])} against {_money(comp['available_for_test_usd'])} left, so it "
                             f"{'fits' if comp['fits_budget'] else 'does not fit'} the budget.")
        if re.search(r"disagree|deck|ranks|credits|install chart|looks stronger|highest|most installs|volume", self.req["question"], re.I):
            elig = [c for c in self.cands if c.is_campaign_ad and c.funnel]
            if elig:
                fk = max(elig[0].funnel, key=lambda k: elig[0].funnel[k])
                lead_f = max(elig, key=lambda c: c.funnel.get(fk, 0))
                with_out = [c for c in elig if c.outcome is not None]
                if with_out and max(with_out, key=lambda c: c.outcome) is not lead_f:
                    lead_o = max(with_out, key=lambda c: c.outcome)
                    parts.append(f"On {fk.replace('_', ' ')} the leader is {lead_f.ad_id} in {lead_f.scope.get('region')} "
                                 f"({lead_f.funnel.get(fk)}), but the plan is judged on settled {_event_words(self.req['success_event'])}: "
                                 f"that cohort has {lead_f.outcome if lead_f.outcome is not None else 'no settled'} versus "
                                 f"{lead_o.outcome} for {lead_o.ad_id} in {lead_o.scope.get('region')} ({scope_label(lead_o.scope)}), and only eligible scopes passing the limit can be funded.")
        if self.zero_rule:
            z = self.zero_rule
            parts.append(f"{z['ad']} settled count is {z['status']}, so the follow-up test is {'recommended' if z['settled_zero'] else 'not triggered'}.")
        if self.remaining > 0:
            parts.append(f"Leave {_money(self.remaining)} unallocated: no further placement has eligible room backed by settled evidence inside the limit.")
        parts += self._what_would_change()
        if not self.allocs:
            parts.insert(0, "Hold the budget.")
        return " ".join(dict.fromkeys(parts))

    def _trace_dict(self) -> dict:
        return {"case_id": self.req["case_id"], "as_of": self.req["as_of"], "terms": self.p.terms,
                "tool_calls": self.trace.calls,
                "candidates": [{"ad_id": c.ad_id, "scope_id": c.scope_id, "spend": c.spend, "outcomes": c.outcome,
                                "outcome_status": c.outcome_status, "cpo": _num(c.cpo), "net_value": _num(c.net_value),
                                "secondary": [c.secondary_num, c.secondary_den], "secondary_status": c.secondary_status,
                                "meets_limit": c.meets_limit, "ad_cap": c.ad_cap, "ad_cap_ids": c.ad_cap_ids,
                                "projected_outcomes": c.projected_outcomes, "projected_net": c.projected_net,
                                "blocked": c.blocked} for c in self.cands]}


def build_row(store: DataStore, req: dict) -> dict:
    return PlanBuilder(store, req).build()


def row_to_csv(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        out[k] = json.dumps(v, ensure_ascii=False, separators=(",", ":")) if k.endswith("_json") else v
    return out
