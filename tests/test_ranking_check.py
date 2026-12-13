"""The evaluator's ranking check: money on a worse ad while a better qualifying ad had room is a FAIL.

Mutation test: in the submitted plans, move one funded amount to a worse-ranked ad that still passes
every other rule (client ad, eligible market, settled results inside the guardrail). Before this check
the evaluator passed about 87% of these swaps."""
import copy
import csv
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
_spec = importlib.util.spec_from_file_location("spendguard_eval", ROOT / "code" / "evaluation" / "main.py")
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)
RAW = E.Raw(E.DATA)


def _mutations(limit_cases: int):
    reqs = {r["case_id"]: r for r in csv.DictReader(open(E.DATA / "marketing_requests.csv", encoding="utf-8"))}
    rows = list(csv.DictReader(open(ROOT / "output.csv", encoding="utf-8")))[:limit_cases]
    for row in rows:
        req = reqs[row["case_id"]]
        allocs, mets = json.loads(row["allocations_json"]), json.loads(row["decision_metrics_json"])
        funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocs}
        for i, a in enumerate(allocs):
            fr = RAW.ad_metrics(a["ad_variant_id"], a["scope"]["scope_id"], req)
            if not fr["outcomes"]:
                continue
            for m in mets:
                key = (m["ad_variant_id"], m["scope"]["scope_id"])
                s, ad = RAW.scopes.get(key[1]), RAW.ads.get(key[0])
                rm = RAW.ad_metrics(*key, req)
                if key in funded or m.get("excluded_because") or not s or s["eligible"] != 1 or not ad \
                        or ad["ad_source"] != "campaign" or not rm["outcomes"] \
                        or not E.passes(rm["rate"], req["secondary_operator"], float(req["secondary_limit_pct"])) \
                        or rm["spend"] / rm["outcomes"] <= fr["spend"] / fr["outcomes"] + 1e-9:
                    continue
                mut = copy.deepcopy(allocs)
                mut[i]["ad_variant_id"], mut[i]["scope"] = key[0], {"scope_id": key[1]}
                yield req, dict(row, allocations_json=json.dumps(mut))
                break


def test_submitted_plans_pass_the_ranking_check():
    reqs = {r["case_id"]: r for r in csv.DictReader(open(E.DATA / "marketing_requests.csv", encoding="utf-8"))}
    for row in list(csv.DictReader(open(ROOT / "output.csv", encoding="utf-8")))[:500]:
        allocs, mets = json.loads(row["allocations_json"]), json.loads(row["decision_metrics_json"])
        per_scope = E.Counter()
        for a in allocs:
            per_scope[a["scope"]["scope_id"]] += float(a["allocation_usd"])
        assert E.ranking_violations(RAW, reqs[row["case_id"]], allocs, mets, per_scope) == [], row["case_id"]


def test_swapping_in_a_worse_ad_fails():
    results = [E.evaluate_case(RAW, req, row, None, set())["checks"] for req, row in _mutations(500)]
    assert len(results) > 50
    caught = [any(c[1].startswith("no worse-ranked") and not c[2] for c in checks) for checks in results]
    assert sum(caught) == len(caught)
