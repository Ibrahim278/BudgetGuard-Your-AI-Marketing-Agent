"""Evaluator for the whole BudgetGuard agent run.

It re-reads the raw dataset with its own SQL (independent of the agent's code
path) and audits every case end to end:

  Evidence   - brief and scopes retrieved, every cited source exists, nothing
               cited was published after as_of, reported metrics match a
               recomputation from the raw records.
  Reasoning  - funded variants have settled primary results and pass the
               secondary limit, comparison findings match the arm records,
               element credit is only claimed for isolated changes, proposed
               tests carry arms / varied / held_fixed / decision rule and
               correct cost arithmetic when prices are given.
  Decision   - allocations reconcile to the budget, stay inside eligible
               scopes, scope caps, ad limits and stated shared caps, fund only
               client ads, and no better qualifying option was skipped.

For sample requests with worked plans it also scores agreement with the gold
allocations. Writes evaluation/evaluation.md (one verdict per case).

Usage:
    python3 code/evaluation/main.py                    # scored run (output.csv)
    python3 code/evaluation/main.py --samples          # also re-run + grade the 37 samples
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
ROOT = CODE.parent
DATA = ROOT / "dataset"


class Raw:
    """Independent raw access to the dataset."""

    def __init__(self, data: Path):
        def load(db, table):
            c = sqlite3.connect(f"file:{data / (db + '.sqlite')}?mode=ro", uri=True)
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(f"select * from {table}")]

        self.scopes = {r["scope_id"]: r for r in load("case_scopes", "case_scopes")}
        self.ads = {r["ad_id"]: r for r in load("ads", "ads")}
        self.dl = {r["delivery_id"]: r for r in load("delivery_report", "delivery_report")}
        self.out = {r["report_id"]: r for r in load("outcome_reports", "outcome_reports")}
        self.sec = {r["report_id"]: r for r in load("secondary_reports", "secondary_reports")}
        self.lim = {r["limit_id"]: r for r in load("ad_limits", "ad_limits")}
        self.ab = load("ab_tests", "ab_tests")
        self.ab_ids = {r["comparison_id"] for r in self.ab}
        self.seg = {r["segment_report_id"]: r for r in load("video_segment_metrics", "video_segment_metrics")}
        self.briefs = {f"campaign_briefs/{p.name}" for p in (data / "campaign_briefs").glob("*.md")}

    def published_on(self, sid: str) -> str | None:
        for tbl in (self.out, self.sec, self.lim):
            if sid in tbl:
                return tbl[sid]["reported_on"]
        if sid in self.seg:
            return self.seg[sid]["reported_on"]
        if sid in self.ab_ids:
            return max(r["reported_on"] for r in self.ab if r["comparison_id"] == sid)
        return None

    def exists(self, sid: str, case_ids: set[str]) -> bool:
        return (sid in self.scopes or sid in self.ads or sid in self.dl or sid in self.out or sid in self.sec
                or sid in self.lim or sid in self.ab_ids or sid in self.seg or sid in self.briefs or sid in case_ids)

    def ad_metrics(self, ad_id: str, scope_id: str, req: dict) -> dict:
        """Recompute spend / settled outcomes / secondary for an ad in a scope at as_of."""
        as_of = req["as_of"]
        dls = [d for d in self.dl.values() if d["ad_id"] == ad_id and d["scope_id"] == scope_id and d["delivery_date"] <= as_of]
        spend, outs, num, den, ok_o, ok_s = 0.0, 0, 0, 0, True, True
        for d in dls:
            spend += d["spend_usd"]
            rel = [r for r in self.out.values() if r["delivery_id"] == d["delivery_id"] and r["stage"] == "outcome"
                   and r["event"] == req["success_event"] and r["reported_on"] <= as_of
                   and not re.search(r"placeholder|dashboard|provisional|operational|rolling|partial", r["measurement_definition"] or "", re.I)]
            rel.sort(key=lambda r: (r["reported_on"], r["report_id"]))
            if not rel or rel[-1]["count"] is None:
                ok_o = False
            else:
                outs += rel[-1]["count"]
            srel = [r for r in self.sec.values() if r["delivery_id"] == d["delivery_id"] and r["metric"] == req["secondary_metric"]
                    and r["reported_on"] <= as_of]
            srel.sort(key=lambda r: (r["reported_on"], r["report_id"]))
            if not srel or srel[-1]["numerator"] is None or not srel[-1]["denominator"]:
                ok_s = False
            else:
                num += srel[-1]["numerator"]
                den += srel[-1]["denominator"]
        rate = 100.0 * num / den if ok_s and den else None
        return {"spend": spend, "outcomes": outs if ok_o and dls else None, "rate": rate, "n": len(dls)}


def passes(rate: float | None, op: str, limit: float) -> bool | None:
    if rate is None:
        return None
    return {"<=": rate <= limit + 1e-9, ">=": rate >= limit - 1e-9, "<": rate < limit, ">": rate > limit}[op]


def stated_shared_cap(req: dict) -> tuple[list[str], float] | None:
    q = req["question"]
    m = re.search(r"shared cap covers ((?:ad_\d+(?:,\s*|\s+and\s+)?)+)", q)
    if not m:
        return None
    caps = sorted((d, float(v)) for d, v in re.findall(r"effective on (\d{4}-\d{2}-\d{2}) (?:was|is) \$(\d+(?:\.\d+)?)", q) if d <= req["as_of"])
    return (re.findall(r"ad_\d+", m.group(1)), caps[-1][1]) if caps else None


# The evaluator's own risk rule, separate from anything the planner enforces: flag any plan that puts
# more than RISK_MAX_SHARE of the budget on one ad backed by fewer than RISK_MIN_OUTCOMES settled outcomes
# (recomputed from raw rows). A warning, never a FAIL. Off for the HackerRank report so it reproduces.
RISK_MIN_OUTCOMES = 30
RISK_MAX_SHARE = 0.5


def cautious_count(n: float) -> float:
    """A deliberately pessimistic outcome count (one-sided 99%), worked out without the planner's formula."""
    return max(0.0, n - 2.33 * math.sqrt(n))


def better_options_passed_over(raw: Raw, req: dict, allocs: list[dict], metrics: list[dict]) -> list[str]:
    """Rebuild every fundable option from raw rows and name any that clearly beats a funded one and had room.

    Options are compared on outcome value per dollar (outcomes per dollar when the goal is cost). Without
    evidence rules the better raw figure wins. With them, an option counts as clearly better only if it has
    the better raw figure on at least as many settled outcomes, or still wins after a pessimistic haircut,
    so a lucky small sample is never called better.
    """
    q, as_of, budget = req["question"], req["as_of"], float(req["budget_usd"] or 0)
    op, limit = req["secondary_operator"], float(req["secondary_limit_pct"])
    net, policy = req["objective"] == "net_value", req.get("evidence_policy")
    block = bool(re.search(r"no partial blocks|one complete block|full-budget alternatives|use at most one", q, re.I))
    floor_m = re.search(r"at least (\d+) (?:confirmed|qualifying|settled)", q, re.I)
    floor = int(floor_m.group(1)) if floor_m else 1
    incentive = float(req.get("incentive_cost_usd") or 0)
    values = [(None, {})]
    for sent in re.split(r"(?<=[.?!])\s+", q):   # "$22 per qualifying unit for ad_09 and $25 for ad_11", perhaps dated
        pairs = {ad: float(v.replace(",", "")) for v, ad in re.findall(r"\$\s?(\d[\d,]*(?:\.\d+)?)[^$.;]*?\bfor (ad_\d+)", sent)}
        day = re.search(r"effective on (\d{4}-\d{2}-\d{2})", sent)
        if pairs and re.search(r"per (?:qualifying )?unit|contribution|value", q, re.I) and (not day or day.group(1) <= as_of):
            values.append((day.group(1) if day else "", pairs))
    per_ad = max(values, key=lambda v: v[0] or "")[1]
    needs_creative = re.search(r"requires the shipped creative to use", q)
    creative_miss = {(m["ad_variant_id"], m["scope"]["scope_id"]) for m in metrics
                     if needs_creative and "creative" in json.dumps(m.get("excluded_because") or "")}
    given: Counter = Counter()
    for a in allocs:
        given[(a["ad_variant_id"], a["scope"]["scope_id"])] += float(a["allocation_usd"])
    in_scope: Counter = Counter()
    for (_, sid), amt in given.items():
        in_scope[sid] += amt
    shared = stated_shared_cap(req)

    options = {}
    for ad, sid in sorted({(d["ad_id"], d["scope_id"]) for d in raw.dl.values() if d["delivery_date"] <= as_of}):
        s, a = raw.scopes.get(sid), raw.ads.get(ad)
        if not s or s["case_id"] != req["case_id"] or s["eligible"] != 1 or not a or a["ad_source"] != "campaign" \
                or a["campaign_id"] != req["campaign_id"] or (ad, sid) in creative_miss:
            continue
        m = raw.ad_metrics(ad, sid, req)
        if not m["outcomes"] or m["outcomes"] < floor or not m["spend"] or not passes(m["rate"], op, limit):
            continue
        lims = [l for l in raw.lim.values() if l["scope_id"] == sid and l["ad_id"] == ad and l["effective_on"] <= as_of and l["reported_on"] <= as_of]
        lim = max(lims, key=lambda l: (l["effective_on"], l["reported_on"], "provisional" not in (l["reason"] or "").lower(), l["limit_id"]), default=None)
        worth = per_ad.get(ad, float(req["outcome_value_usd"]) if req.get("outcome_value_usd") else None)
        stated = re.search(r"contribution (?:is )?\$\s?(\d[\d,]*(?:\.\d+)?)", (lim or {}).get("reason") or "", re.I)
        if stated:
            worth = float(stated.group(1).replace(",", ""))
        if net and worth is None:
            continue
        unit = worth - incentive if net else 1.0
        n, cost = m["outcomes"], m["spend"] / m["outcomes"]
        if net and not block and n * unit <= m["spend"]:
            continue   # loses money: never a better choice
        rooms = [budget] + [float(x) for x in (s["max_spend_usd"], lim and lim["max_spend_usd"]) if x is not None]
        if lim and lim["remaining_capacity"] is not None:
            rooms.append(lim["remaining_capacity"] * cost)
        if policy:
            rooms.append(budget * min(1.0, n / int(policy["full_outcomes"])))
        o = {"n": n, "cost": cost, "per_dollar": n * unit / m["spend"], "rooms": rooms, "scope_cap": s["max_spend_usd"]}
        if block and lim and lim["max_spend_usd"]:
            price = float(lim["max_spend_usd"])
            got = math.floor(price * n / m["spend"] + 1e-9)
            o |= {"price": price, "result": (got * unit - price, got) if net else (got, -price)}
        options[(ad, sid)] = o

    name = lambda k: f"{k[0]} in {k[1]}"  # noqa: E731
    found = []
    for f, amt in given.items():
        mine = options.get(f)
        if not mine or amt <= 0:
            continue   # an option that doesn't qualify at all is caught by the other checks
        for b, o in options.items():
            if b == f:
                continue
            if block:
                if "price" in o and "price" in mine and o["price"] <= min(o["rooms"]) + 1e-9 and o["result"] > mine["result"]:
                    found.append(f"{name(b)} returns more than {name(f)} for the block it would book")
                continue
            if policy:
                clear = o["per_dollar"] > mine["per_dollar"] * (1 + 1e-6) and o["n"] >= mine["n"] or \
                    o["per_dollar"] * cautious_count(o["n"]) / o["n"] > mine["per_dollar"] * (1 + 1e-6)
            else:
                clear = o["per_dollar"] > mine["per_dollar"] * (1 + 1e-6)
            if not clear:
                continue
            # room left for the better option if this money moved to it
            room = min(o["rooms"]) - given[b]
            if o["scope_cap"] is not None:
                room = min(room, float(o["scope_cap"]) - in_scope[b[1]] + (amt if b[1] == f[1] else 0))
            if shared and b[0] in shared[0]:
                used = sum(v for k, v in given.items() if k[0] in shared[0])
                room = min(room, shared[1] - used + (amt if f[0] in shared[0] else 0))
            if room >= 1:
                found.append(f"{name(b)} costs ${o['cost']:.2f} per outcome on {o['n']} and had room for ${min(room, amt):.0f} more, but "
                             f"{name(f)} at ${mine['cost']:.2f} on {mine['n']} got ${amt:.0f}")
    return found


def evaluate_case(raw: Raw, req: dict, row: dict, trace: dict | None, case_ids: set[str], risk: bool = False) -> dict:
    checks: list[tuple[str, str, bool, str]] = []  # (area, name, ok, detail)

    def chk(area, name, ok, detail=""):
        checks.append((area, name, bool(ok), detail))

    budget = float(req["budget_usd"] or 0)
    try:
        allocs = json.loads(row["allocations_json"])
        metrics = json.loads(row["decision_metrics_json"])
        creative = json.loads(row["creative_recommendations_json"])
        comps = json.loads(row["comparisons_json"])
        refs = json.loads(row["evidence_refs_json"])
        parsed = all(isinstance(x, list) and all(isinstance(o, dict) for o in x) for x in [allocs, metrics, creative, comps, refs])
    except Exception as exc:  # pragma: no cover
        return {"case_id": req["case_id"], "verdict": "FAIL", "checks": [("Format", "json", False, str(exc))]}
    chk("Format", "JSON cells are arrays of objects", parsed)

    # ---------------- Evidence ----------------
    tools = [c["tool"] for c in (trace or {}).get("tool_calls", [])]
    chk("Evidence", "brief retrieved", "get_brief" in tools and any(r["source_id"].startswith("campaign_briefs/") for r in refs))
    case_scopes = {s for s, r in raw.scopes.items() if r["case_id"] == req["case_id"]}
    listed = set()
    for c in (trace or {}).get("tool_calls", []):
        if c["tool"] == "list_case_scopes":
            listed |= set(c["returned"])
    chk("Evidence", "all case scopes inspected", case_scopes <= listed, f"{len(case_scopes)} scopes")
    missing = [r["source_id"] for r in refs if not raw.exists(r["source_id"], case_ids)]
    chk("Evidence", "every cited source exists", not missing, ", ".join(missing[:5]))
    late = [r["source_id"] for r in refs if (raw.published_on(r["source_id"]) or "") > req["as_of"]]
    chk("Evidence", "no evidence published after as_of", not late, ", ".join(late[:5]))
    wrong_scope = [r["source_id"] for r in refs if r["source_id"].startswith("scope_") and raw.scopes[r["source_id"]]["case_id"] not in (req["case_id"], None)]
    chk("Evidence", "cited scopes belong to this request", not wrong_scope, ", ".join(wrong_scope))
    mism = []
    for m in metrics:
        rm = raw.ad_metrics(m["ad_variant_id"], m["scope"]["scope_id"], req)
        if m["primary"]["status"] == "confirmed" and rm["outcomes"] is not None:
            if m.get("qualifying_outcomes") != rm["outcomes"] or abs((m.get("spend_usd") or 0) - rm["spend"]) > 0.01:
                mism.append(f"{m['ad_variant_id']}/{m['scope']['scope_id']} outcomes")
        if m["secondary"]["status"] == "confirmed" and rm["rate"] is not None and abs(m["secondary"]["value"] - rm["rate"]) > 0.01:
            mism.append(f"{m['ad_variant_id']}/{m['scope']['scope_id']} secondary")
    chk("Evidence", "reported metrics match raw recomputation", not mism, ", ".join(mism[:4]))

    # ---------------- Reasoning ----------------
    op, limit = req["secondary_operator"], float(req["secondary_limit_pct"])
    bad = []
    for a in allocs:
        rm = raw.ad_metrics(a["ad_variant_id"], a["scope"]["scope_id"], req)
        if rm["outcomes"] is None or not passes(rm["rate"], op, limit):
            bad.append(a["ad_variant_id"])
    chk("Reasoning", "funded variants have settled results inside the secondary limit", not bad, ", ".join(bad))
    for c in comps:
        if c.get("status") == "analyzed":
            ok = c.get("comparison_id") in raw.ab_ids and c.get("arms") and c.get("varied") is not None
            for ar in c.get("arm_results", []):
                spend = sum(raw.dl[d]["spend_usd"] for d in ar["delivery_ids"])
                ok = ok and abs(spend - (ar["spend_usd"] or 0)) < 0.01
            chk("Reasoning", f"{c.get('comparison_id')} arm figures match records", ok)
            if c.get("isolates_single_element"):
                chk("Reasoning", f"{c.get('comparison_id')} element credit only for an isolated change", len(c.get("varied", [])) == 1)
        elif c.get("status") == "proposed":
            ok = all(c.get(k) for k in ("arms", "varied", "held_fixed", "decision_rule")) and c.get("comparison_id") is None
            chk("Reasoning", "proposed test is fully specified", ok)
            if "estimated_cost_usd" in c:
                unalloc = float(row["unallocated_budget_usd"])
                ok = abs(c["available_for_test_usd"] - unalloc) < 0.01 and c["fits_budget"] == (unalloc + 1e-9 >= c["estimated_cost_usd"])
                chk("Reasoning", "test cost compared with post-rollout balance", ok)
    if re.search(r"\$\d+[^.]*(?:per|each) arm", req["question"]):
        chk("Reasoning", "request gave test prices and plan estimates the test", any("estimated_cost_usd" in c for c in comps))
    ref_ids = {r["source_id"] for r in refs}
    unc = [c.get("source_id") for c in creative if c.get("source_id") and c["source_id"] not in ref_ids]
    chk("Reasoning", "creative recommendations cite retrieved evidence", not unc, ", ".join(unc))

    # ---------------- Decision ----------------
    total = sum(float(a["allocation_usd"]) for a in allocs)
    un = float(row["unallocated_budget_usd"])
    chk("Decision", "allocations reconcile to budget", abs(total + un - budget) < 0.01 and total <= budget + 1e-9, f"{total}+{un} vs {budget}")
    per_scope: Counter = Counter()
    viol = []
    for a in allocs:
        s = raw.scopes.get(a["scope"]["scope_id"])
        ad = raw.ads.get(a["ad_variant_id"])
        per_scope[a["scope"]["scope_id"]] += float(a["allocation_usd"])
        if not s or s["case_id"] != req["case_id"] or s["eligible"] != 1:
            viol.append(f"{a['scope']['scope_id']} not eligible")
        if not ad or ad["ad_source"] != "campaign" or ad["campaign_id"] != req["campaign_id"]:
            viol.append(f"{a['ad_variant_id']} not a client ad")
        lims = [l for l in raw.lim.values() if l["scope_id"] == a["scope"]["scope_id"] and l["ad_id"] == a["ad_variant_id"]
                and l["effective_on"] <= req["as_of"] and l["reported_on"] <= req["as_of"]]
        if lims:
            cur = sorted(lims, key=lambda l: (l["effective_on"], l["reported_on"]))[-1]
            if cur["max_spend_usd"] is not None and float(a["allocation_usd"]) > cur["max_spend_usd"] + 1e-9:
                viol.append(f"{a['ad_variant_id']} over ad limit {cur['limit_id']}")
    for sid, amt in per_scope.items():
        cap = raw.scopes[sid]["max_spend_usd"] if sid in raw.scopes else None
        if cap is not None and amt > cap + 1e-9:
            viol.append(f"{sid} over cap")
    sc = stated_shared_cap(req)
    if sc:
        used = sum(float(a["allocation_usd"]) for a in allocs if a["ad_variant_id"] in sc[0])
        if used > sc[1] + 1e-9:
            viol.append("shared cap exceeded")
    chk("Decision", "eligibility, scope caps, ad limits and shared caps respected", not viol, "; ".join(viol))
    ev = req.get("evidence_policy")
    if ev:  # optional product rule; HackerRank requests never carry it
        thin = []
        for a in allocs:
            rm = raw.ad_metrics(a["ad_variant_id"], a["scope"]["scope_id"], req)
            n = rm["outcomes"] or 0
            if n < int(ev["full_outcomes"]) and float(a["allocation_usd"]) > float(req["budget_usd"]) * n / int(ev["full_outcomes"]) + 1e-9:
                thin.append(f"{a['ad_variant_id']} has {n} settled outcomes but gets {float(a['allocation_usd']):.2f}")
        chk("Decision", f"thin evidence capped (an ad with n settled outcomes gets at most n/{ev['full_outcomes']} of the budget)",
            not thin, "; ".join(thin))
    # no better qualifying option skipped while money is left over
    skipped = []
    if un > 0.5 and not re.search(r"no partial blocks|full-budget alternatives|at most one", req["question"], re.I):
        funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocs}
        for m in metrics:
            key = (m["ad_variant_id"], m["scope"]["scope_id"])
            s = raw.scopes.get(key[1])
            if key in funded or not s or s["eligible"] != 1 or (s["max_spend_usd"] is not None and per_scope[key[1]] >= s["max_spend_usd"] - 0.5):
                continue
            if m["primary"]["status"] == "confirmed" and m["secondary"].get("meets_limit") and not m.get("excluded_because"):
                skipped.append("/".join(key))
    chk("Decision", "no qualifying option with room left unfunded", not skipped, ", ".join(skipped[:3]))
    chk("Decision", "rationale present and cites the limit", bool(row["rationale"].strip()) and (f"{limit:g}%" in row["rationale"] or not allocs))

    # question-specific asks must be answered in the rationale
    intents = [(r"cushion|percentage-point|how close", r"points (inside|outside)"),
               (r"per \$100", r"per \$100"),
               (r"one additional|second (?:return|substitution)|stress|tolerate|one of the currently verified", r"[Ss]tress test|tolerates"),
               (r"apply the proposed creative edit", r"^(?:.*)(Yes:|No:|Not yet:)"),
               (r"engagement target", r"click-through rate"),
               (r"at least \d+ confirmed outcomes", r"Unproven|Fund|Hold")]
    for qpat, apat in intents:
        if re.search(qpat, req["question"], re.I):
            chk("Reasoning", f"rationale answers the '{qpat.split('|')[0]}' ask", re.search(apat, row["rationale"]))
    if risk and budget > 0:
        passed_over = better_options_passed_over(raw, req, allocs, metrics)
        chk("Decision", "no clearly better option with room passed over for a worse one", not passed_over, "; ".join(passed_over[:3]))
        concentrated = []
        for a in allocs:
            amt = float(a["allocation_usd"])
            if amt <= budget * RISK_MAX_SHARE + 1e-9:
                continue
            n = raw.ad_metrics(a["ad_variant_id"], a["scope"]["scope_id"], req)["outcomes"] or 0
            if n < RISK_MIN_OUTCOMES:
                concentrated.append(f"{a['ad_variant_id']} in {a['scope']['scope_id']} gets {amt / budget:.0%} of the budget "
                                    f"on {n} settled outcomes")
        chk("Risk", f"no more than {RISK_MAX_SHARE:.0%} of the budget rests on an ad with under {RISK_MIN_OUTCOMES} settled outcomes",
            not concentrated, "; ".join(concentrated))
    fails = [c for c in checks if not c[2]]
    critical = [c for c in fails if c[0] == "Decision" or c[1].startswith(("funded variants", "no evidence published"))]
    verdict = "FAIL" if critical else ("PASS_WITH_WARNINGS" if fails else "PASS")
    return {"case_id": req["case_id"], "verdict": verdict, "checks": checks}


def gold_agreement(pred_path: Path, gold_path: Path) -> dict:
    gold = {r["case_id"]: r for r in csv.DictReader(open(gold_path, encoding="utf-8"))}
    pred = {r["case_id"]: r for r in csv.DictReader(open(pred_path, encoding="utf-8"))}
    res = {"cases": 0, "alloc_exact": 0, "unalloc_exact": 0, "funded_set_exact": 0, "detail": {}}
    for cid, g in gold.items():
        p = pred.get(cid)
        if not p:
            continue
        res["cases"] += 1
        ga = sorted((a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2)) for a in json.loads(g["allocations_json"]))
        pa = sorted((a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2)) for a in json.loads(p["allocations_json"]))
        res["alloc_exact"] += ga == pa
        res["funded_set_exact"] += [x[:2] for x in ga] == [x[:2] for x in pa]
        res["unalloc_exact"] += abs(float(g["unallocated_budget_usd"]) - float(p["unallocated_budget_usd"])) < 0.01
        gc = {c["comparison_id"] for c in json.loads(g["comparisons_json"]) if c.get("status") == "analyzed"}
        pc = {c["comparison_id"] for c in json.loads(p["comparisons_json"]) if c.get("status") == "analyzed"}
        gp = any(c.get("status") == "proposed" for c in json.loads(g["comparisons_json"]))
        pp = any(c.get("status") == "proposed" for c in json.loads(p["comparisons_json"]))
        res["detail"][cid] = {"alloc": ga == pa, "analyzed_match": gc == pc, "proposed_match": gp == pp}
    res["analyzed_match"] = sum(d["analyzed_match"] for d in res["detail"].values())
    res["proposed_match"] = sum(d["proposed_match"] for d in res["detail"].values())
    return res


def load_traces(path: Path) -> dict:
    if not path.exists():
        return {}
    return {json.loads(l)["case_id"]: json.loads(l) for l in open(path, encoding="utf-8")}


def run_eval(requests: Path, output: Path, traces: Path, risk: bool = False) -> list[dict]:
    raw = Raw(DATA)
    reqs = list(csv.DictReader(open(requests, encoding="utf-8")))
    rows = {r["case_id"]: r for r in csv.DictReader(open(output, encoding="utf-8"))}
    tr = load_traces(traces)
    case_ids = {r["case_id"] for r in reqs}
    results = []
    for req in reqs:
        row = rows.get(req["case_id"])
        if row is None:
            results.append({"case_id": req["case_id"], "verdict": "FAIL", "checks": [("Format", "row present", False, "missing")]})
            continue
        results.append(evaluate_case(raw, req, row, tr.get(req["case_id"]), case_ids, risk=risk))
    return results


def contract_checks(output: Path, requests: Path) -> list[tuple[str, bool]]:
    header = open(output, encoding="utf-8").readline().strip()
    exp = "case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale"
    rows = list(csv.DictReader(open(output, encoding="utf-8")))
    reqs = [r["case_id"] for r in csv.DictReader(open(requests, encoding="utf-8"))]
    data = open(output, "rb").read()
    return [("header matches contract", header == exp),
            (f"{len(rows)} rows for {len(reqs)} requests, same case_ids", sorted(r["case_id"] for r in rows) == sorted(reqs)),
            ("UTF-8 with LF line endings", b"\r\n" not in data),
            ("JSON cells compact single-line", all("\n" not in r[k] for r in rows for k in r if k.endswith("_json")))]


def write_report(results: list[dict], contract: list, gold: dict | None, sample_results: list[dict] | None, path: Path,
                 judge_lines: list[str] | None = None) -> None:
    v = Counter(r["verdict"] for r in results)
    fails = Counter((c[0], c[1]) for r in results for c in r["checks"] if not c[2])
    lines = ["# BudgetGuard evaluation report", "",
             "Generated by `python3 code/evaluation/main.py --samples` against the scored run in `output.csv` "
             "(500 requests) and the agent traces in `code/traces/`. The evaluator re-reads the raw SQLite files "
             "with its own queries, so a bug in the agent's metric code shows up as a mismatch here.", "",
             "## Summary", "", f"- Cases evaluated: {len(results)}",
             f"- PASS: {v.get('PASS', 0)}  |  PASS_WITH_WARNINGS: {v.get('PASS_WITH_WARNINGS', 0)}  |  FAIL: {v.get('FAIL', 0)}", "",
             "### Output contract", ""]
    lines += [f"- [{'x' if ok else ' '}] {name}" for name, ok in contract]
    lines += ["", "### Checks", "",
              "| Area | Check | What it verifies |", "| --- | --- | --- |",
              "| Evidence | brief retrieved | Trace shows `get_brief` and the brief is cited |",
              "| Evidence | all case scopes inspected | Every scope for the `case_id` was listed before deciding |",
              "| Evidence | every cited source exists | Each `source_id` resolves to a dataset record |",
              "| Evidence | no evidence published after as_of | No cited report, limit, segment or test is dated after the cutoff |",
              "| Evidence | metrics match raw recomputation | Spend, settled outcomes and secondary rates recomputed from raw rows |",
              "| Reasoning | funded variants inside the secondary limit | Each funded ad/scope has settled outcomes and passes the limit |",
              "| Reasoning | comparison arm figures | A/B arm spend matches the assigned deliveries; element credit only when isolated |",
              "| Reasoning | proposed tests specified | Arms, varied, held fixed, decision rule; test cost vs post-rollout balance |",
              "| Reasoning | creative recs cite evidence | Every creative `source_id` is in the evidence list |",
              "| Reasoning | question-specific asks answered | Cushion, per-$100, stress test, edit readiness, peer target and minimum-outcome asks appear in the rationale |",
              "| Decision | reconciles to budget | allocations + unallocated = budget |",
              "| Decision | eligibility and caps | Eligible client scopes, scope caps, active ad limits, stated shared caps |",
              "| Decision | no qualifying option skipped | Money left over only when no passing option has room |",
              "", "Verdict rule: any Decision failure, a funded variant outside the limit, or post-cutoff evidence is a FAIL; other failed checks give PASS_WITH_WARNINGS.", ""]
    if fails:
        lines += ["### Most common failed checks", ""] + [f"- {a} / {n}: {k}" for (a, n), k in fails.most_common(10)] + [""]
    if gold:
        lines += ["## Agreement with the worked sample plans", "",
                  f"- Sample cases: {gold['cases']}",
                  f"- Exact allocation match (ad, scope, amount): {gold['alloc_exact']}/{gold['cases']}",
                  f"- Unallocated budget match: {gold['unalloc_exact']}/{gold['cases']}",
                  f"- Same completed comparisons analyzed: {gold['analyzed_match']}/{gold['cases']}",
                  f"- Proposed-test presence matches: {gold['proposed_match']}/{gold['cases']}", ""]
        sv = Counter(r["verdict"] for r in sample_results or [])
        lines += [f"- Evaluator verdicts on the sample run: PASS {sv.get('PASS', 0)}, PASS_WITH_WARNINGS {sv.get('PASS_WITH_WARNINGS', 0)}, FAIL {sv.get('FAIL', 0)}", ""]
    lines += judge_lines or []
    lines += ["## Verdict per scored case", "", "| case_id | verdict | evidence | reasoning | decision | notes |", "| --- | --- | --- | --- | --- | --- |"]
    for r in results:
        area = {}
        for a in ("Evidence", "Reasoning", "Decision"):
            cs = [c for c in r["checks"] if c[0] == a]
            area[a] = f"{sum(c[2] for c in cs)}/{len(cs)}"
        notes = "; ".join(f"{c[1]}{(' (' + c[3] + ')') if c[3] else ''}" for c in r["checks"] if not c[2]) or "all checks passed"
        lines.append(f"| {r['case_id']} | {r['verdict']} | {area['Evidence']} | {area['Reasoning']} | {area['Decision']} | {notes.replace('|', '/')} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", default=str(DATA / "marketing_requests.csv"))
    ap.add_argument("--output", default=str(ROOT / "output.csv"))
    ap.add_argument("--traces", default=str(CODE / "traces" / "marketing_requests_traces.jsonl"))
    ap.add_argument("--risk", action="store_true", help="also run the evaluator's own thin-evidence risk check (warnings)")
    ap.add_argument("--samples", action="store_true", help="also run the agent on the sample requests and grade against gold")
    ap.add_argument("--report", default=str(HERE / "evaluation.md"))
    ap.add_argument("--judge", choices=["auto", "on", "off"], default="auto",
                    help="Claude judge for the written plan (auto: only when credentials are present)")
    ap.add_argument("--judge-every", type=int, default=10, help="grade every Nth case_id")
    a = ap.parse_args()
    results = run_eval(Path(a.requests), Path(a.output), Path(a.traces), risk=a.risk)
    contract = contract_checks(Path(a.output), Path(a.requests))
    gold = sample_results = None
    if a.samples:
        sample_out = HERE / "sample_run_output.csv"
        subprocess.run([sys.executable, str(CODE / "main.py"), "--requests", str(DATA / "sample_marketing_requests.csv"),
                        "--out", str(sample_out)], check=True, capture_output=True)
        gold = gold_agreement(sample_out, DATA / "sample_output.csv")
        sample_results = run_eval(DATA / "sample_marketing_requests.csv", sample_out, CODE / "traces" / "sample_marketing_requests_traces.jsonl")
    from judge import judge_cases, judge_section
    from agent.llm import LLM
    jl = LLM(mode=a.judge, cache_dir=CODE / "traces" / "llm_cache")
    graded = []
    if jl.enabled:
        reqs = {r["case_id"]: r for r in csv.DictReader(open(a.requests, encoding="utf-8"))}
        rows = {r["case_id"]: r for r in csv.DictReader(open(a.output, encoding="utf-8"))}
        graded = judge_cases(jl, reqs, rows, a.judge_every)
    write_report(results, contract, gold, sample_results, Path(a.report), judge_section(jl, graded))
    v = Counter(r["verdict"] for r in results)
    print(json.dumps({"verdicts": v, "contract": contract, "gold": {k: gold[k] for k in gold if k != "detail"} if gold else None}, default=str))


if __name__ == "__main__":
    main()
