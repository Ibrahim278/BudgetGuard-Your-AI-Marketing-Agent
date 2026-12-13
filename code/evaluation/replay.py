"""Replay harness: plan past weeks with data as it stood, then score against what settled later.

For every request, the planner runs again with the evidence cutoff moved back by 0, 7, 14
and 28 days, seeing only the reports that existed then. Each plan is then scored against
"settled truth": every report in the dataset, whenever it arrived, for the deliveries that
existed at the request's real cutoff. Nothing reported after a replay cutoff can influence
that plan, so those later reports are held out.

Scores per plan (dollar-weighted over funded amounts):
- breach: money on an ad whose settled guardrail misses the client's limit, or whose settled
  outcomes are zero or still unconfirmed;
- changed later: plans where a funded ad's outcomes or guardrail rate changed after the cutoff;
- shortfall: settled outcomes bought per dollar, compared with the plan made at the real cutoff
  (only for earlier cutoffs: how much planning early costs);
- held back: share of the budget left unallocated.

Usage:
    python3 code/evaluation/replay.py                       # 500 scored + 37 sample requests
    python3 code/evaluation/replay.py --lags 0,14 --limit 100
Writes code/evaluation/replay.md. No model calls.
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
ROOT = CODE.parent
sys.path.insert(0, str(CODE))

from agent.metrics import meets, read_outcome, read_secondary  # noqa: E402
from agent.report import build_row  # noqa: E402
from agent.tools import DataStore  # noqa: E402

FULL_OUTCOMES = 30


def shift(day: str, days: int) -> str:
    return (date.fromisoformat(day) - timedelta(days=days)).isoformat()


def settled_truth(store: DataStore, req: dict) -> dict[tuple[str, str], dict]:
    """Final numbers for every campaign ad in every eligible scope of the request, using all reports."""
    out = {}
    event, metric, op, limit = req["success_event"], req["secondary_metric"], req["secondary_operator"], float(req["secondary_limit_pct"])
    for sc in store.scopes_by_case.get(req["case_id"], []):
        if sc["eligible"] != 1:
            continue
        by_ad: dict[str, list[dict]] = {}
        for d in store.deliveries_by_scope.get(sc["scope_id"], []):
            if d["delivery_date"] <= req["as_of"]:
                by_ad.setdefault(d["ad_id"], []).append(d)
        for ad_id, dels in by_ad.items():
            ad = store.ads.get(ad_id, {})
            if ad.get("ad_source") != "campaign" or ad.get("campaign_id") != req["campaign_id"]:
                continue
            outs = [read_outcome(store.outcomes_by_delivery.get(d["delivery_id"], []), event) for d in dels]
            secs = [read_secondary(store.secondary_by_delivery.get(d["delivery_id"], []), metric) for d in dels]
            spend = sum(float(d["spend_usd"]) for d in dels)
            n = sum(o.count for o in outs) if all(o.status == "confirmed" for o in outs) else None
            if all(s.status == "confirmed" for s in secs) and secs:
                num, den = sum(s.numerator for s in secs), sum(s.denominator for s in secs)
                rate = 100.0 * num / den if den else None
            else:
                rate = None
            ok = bool(n) and rate is not None and bool(meets(rate, op, limit))
            out[(ad_id, sc["scope_id"])] = {"outcomes": n, "spend": spend, "rate": rate, "ok": ok,
                                            "cpo": spend / n if n else None}
    return out


def score(plan: dict, truth: dict, req: dict) -> dict:
    budget = float(req["budget_usd"] or 0)
    allocs = [(a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"])) for a in plan["allocations_json"]]
    seen = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in plan["decision_metrics_json"]}
    funded = sum(x[2] for x in allocs)
    breach = sum(amt for ad, sid, amt in allocs if not (truth.get((ad, sid)) or {}).get("ok"))
    changed = False
    for ad, sid, _ in allocs:
        t, m = truth.get((ad, sid)) or {}, seen.get((ad, sid)) or {}
        sec = (m.get("secondary") or {}).get("value")
        if t.get("outcomes") != m.get("qualifying_outcomes") or (t.get("rate") is not None and sec is not None and abs(t["rate"] - sec) > 0.01):
            changed = True
    # settled outcomes the plan buys if each funded ad converts at its settled cost per outcome
    bought = sum(amt / truth[(ad, sid)]["cpo"] for ad, sid, amt in allocs
                 if (truth.get((ad, sid)) or {}).get("ok") and truth[(ad, sid)]["cpo"])
    thin = sum(amt for ad, sid, amt in allocs if ((truth.get((ad, sid)) or {}).get("outcomes") or 0) < FULL_OUTCOMES)
    return {"budget": budget, "funded": funded, "breach": breach, "changed": changed, "bought": bought, "thin": thin,
            "held_back": budget - funded if budget else 0.0}


def replay(store: DataStore, reqs: list[dict], lags: list[int], policy: dict | None) -> dict[int, list[dict]]:
    results: dict[int, list[dict]] = {lag: [] for lag in lags}
    for req in reqs:
        truth = settled_truth(store, req)
        for lag in lags:
            r = {**req, "as_of": shift(req["as_of"], lag)}
            if policy:
                r["evidence_policy"] = policy
            try:
                row = build_row(store, r)["row"]
            except Exception as exc:  # noqa: BLE001 - a replayed date can be before a case has any data
                results[lag].append({"case_id": req["case_id"], "error": str(exc)})
                continue
            results[lag].append({"case_id": req["case_id"], **score(row, truth, req)})
    return results


def summarize(rows: list[dict], base: list[dict] | None = None) -> dict:
    ok = [r for r in rows if "error" not in r]
    budget = sum(r["budget"] for r in ok) or 1.0
    funded = sum(r["funded"] for r in ok)
    shortfall = None
    if base is not None:
        b = {r["case_id"]: r for r in base if "error" not in r}
        ref = sum(b[r["case_id"]]["bought"] for r in ok if r["case_id"] in b)
        shortfall = 100 * (1 - sum(r["bought"] for r in ok if r["case_id"] in b) / ref) if ref else None
    return {"plans": len(ok), "errors": len(rows) - len(ok),
            "breach_pct": 100 * sum(r["breach"] for r in ok) / funded if funded else None,
            "plans_with_breach": sum(1 for r in ok if r["breach"] > 0.5),
            "changed": sum(1 for r in ok if r["changed"]),
            "shortfall_pct": shortfall,
            "thin_pct": 100 * sum(r["thin"] for r in ok) / funded if funded else None,
            "held_back_pct": 100 * sum(r["held_back"] for r in ok) / budget}


def report(sets: dict[str, dict[str, dict[int, list[dict]]]], lags: list[int]) -> str:
    lines = ["# Replay: past cutoffs scored against what settled later", "",
             "Generated by `python3 code/evaluation/replay.py`. Each request is re-planned with its evidence cutoff moved back,",
             "seeing only reports that existed then, and scored against every report in the dataset for the deliveries that",
             "existed at the real cutoff. Reports after a replay cutoff are held out from that plan.", "",
             "- **Breach**: share of funded dollars on ads whose settled guardrail misses the limit, or whose settled outcomes are zero or unconfirmed.",
             "- **Changed later**: plans where a funded ad's outcome count or guardrail rate changed after the cutoff.",
             "- **Shortfall**: settled outcomes bought per dollar versus the plan made at the real cutoff (earlier cutoffs only).",
             f"- **Thin**: share of funded dollars on ads with fewer than {FULL_OUTCOMES} settled outcomes.", "",
             "**Limits.** The dataset has few reports after each cutoff, so at lag 0 the settled truth is close to what the planner saw;",
             "the larger lags are the real out-of-time test. The 37 sample requests were used to build the planner and are shown",
             "separately; the 500 scored requests have no answer key, so this replay is the only accuracy measure for them.", ""]
    for name, by_policy in sets.items():
        lines += [f"## {name}", "", "| Evidence rules | Cutoff moved back | Plans | Breach $ | Plans with breach | Changed later | Shortfall | Thin $ | Held back |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        def fmt(v):
            return "n/a" if v is None else f"{v:.1f}%"
        for pol, by_lag in by_policy.items():
            for lag in lags:
                s = summarize(by_lag[lag], by_lag[0] if lag and 0 in by_lag else None)
                lines.append(f"| {pol} | {lag} days | {s['plans']} | {fmt(s['breach_pct'])} | {s['plans_with_breach']} | "
                             f"{s['changed']} | {fmt(s['shortfall_pct'])} | {fmt(s['thin_pct'])} | {fmt(s['held_back_pct'])} |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lags", default="0,7,14,28")
    ap.add_argument("--limit", type=int, default=0, help="only the first N requests of each set")
    ap.add_argument("--out", default=str(HERE / "replay.md"))
    a = ap.parse_args()
    lags = [int(x) for x in a.lags.split(",")]
    store = DataStore(ROOT / "dataset")
    sets = {}
    for name, path in (("Scored requests (500, no answer key)", ROOT / "dataset" / "marketing_requests.csv"),
                       ("Sample requests (37, used to build the planner)", ROOT / "dataset" / "sample_marketing_requests.csv")):
        reqs = list(csv.DictReader(open(path, encoding="utf-8")))
        if a.limit:
            reqs = reqs[: a.limit]
        sets[name] = {"off (as submitted)": replay(store, reqs, lags, None),
                      "on (cap, conservative ranking, settle window)": replay(store, reqs, lags, {"full_outcomes": FULL_OUTCOMES, "conservative_rank": True, "settle_window": True})}
    text = report(sets, lags)
    Path(a.out).write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
