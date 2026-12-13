"""Results too new to trust are not funded, and the evaluator notices a worse ad taking the money."""
import json
import os
import tempfile
from datetime import date, timedelta

os.environ["SPENDGUARD_DEV_AUTH"] = "on"
os.environ.setdefault("SPENDGUARD_SQLITE", os.path.join(tempfile.mkdtemp(), "st.sqlite"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import api.index as api  # noqa: E402
from server import connectors as cx  # noqa: E402

client = TestClient(api.app)
H = {"X-Dev-User": "settle@test.dev"}
BRIEF = {"brand": "Settle Shoes", "budget_usd": 1000, "success_event": "order", "secondary_metric": "return rate",
         "secondary_limit_pct": 10, "as_of": "2026-12-01"}
HEAD = "ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,delivery_date,reported_on\n"
NEW = "new,Ohio,Facebook,200,40,0,40,2026-11-30,2026-12-01\n"
OLD = "old,Texas,Facebook,4000,400,200,4000,2026-11-01,2026-11-30\n"


def preview(csv, **brief):
    return client.post("/api/py/uploads/preview", json={"name": "x", "brief": {**BRIEF, **brief}, "csv": HEAD + csv})


def split(res):
    return {a["ad_variant_id"]: a["allocation_usd"] for a in res["plan"]["allocations_json"]}


def test_one_day_old_results_are_not_funded():
    alone = preview(NEW).json()
    assert split(alone) == {} and alone["plan"]["unallocated_budget_usd"] == 1000
    assert alone["settling"]["waiting"][0]["ready_on"] == "2026-12-14" and "pending until Dec 14" in alone["plan"]["rationale"]
    assert split(preview(NEW + OLD).json()) == {"old": 1000}


def test_boundary_and_per_client_period():
    assert split(preview(NEW.replace("2026-11-30", "2026-11-18")).json()) == {}            # 13 days
    assert split(preview(NEW.replace("2026-11-30", "2026-11-17")).json()) == {"new": 1000}  # 14 days
    assert split(preview(NEW, settle_days=1).json()) == {"new": 1000}
    assert preview(NEW, settle_days=91).status_code == 422


def test_newest_rows_are_left_out_when_older_ones_settled():
    res = preview(OLD + "old,Texas,Facebook,100,90,0,90,2026-11-30,2026-12-01\n").json()
    assert split(res) == {"old": 1000} and res["settling"]["waiting"][0]["mode"] == "skipped"
    assert next(v for v in res["evidence"].values() if v["funded"])["settled_outcomes"] == 400


def test_unknown_or_bad_dates_are_not_trusted():
    res = preview("new,Ohio,Facebook,200,40,0,40,,\n").json()
    assert split(res) == {} and res["settling"]["waiting"][0]["ready_on"] is None
    assert preview(NEW.replace("2026-11-30", "30/11/2026")).status_code == 422


def test_range_settles_from_its_last_day():
    head = HEAD.strip() + ",delivery_end_date\n"
    res = client.post("/api/py/uploads/preview", json={"name": "x", "brief": BRIEF, "csv":
                      head + "new,Ohio,Facebook,200,40,0,40,2026-11-01,2026-12-01,2026-11-30\n"}).json()
    assert split(res) == {}


def test_sync_waits_for_the_settling_period():
    conn = client.post("/api/py/connections", headers=H, json={"platform": "simulated", "account_id": "demo", "credentials": {}}).json()
    today = date.today()
    body = {"since": (today - timedelta(days=40)).isoformat(), "until": today.isoformat(), "brief": {**BRIEF, "as_of": None}}
    u = client.post(f"/api/py/connections/{conn['id']}/sync", headers=H, json=body).json()
    assert u["settled_until"] == (today - timedelta(days=14)).isoformat() and u["brief"]["as_of"] == today.isoformat()
    res = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={}).json()
    assert split(res) and not res["settling"]["waiting"] and res["evaluation"]["verdict"] != "FAIL"


def test_undated_old_return_counts_keep_their_age_after_a_sync():
    new = [{"ad_id": "a", "market": "m", "guardrail_denominator": None, "reported_on": "2026-12-13"}]
    merged = cx.merge_protected([{"ad_id": "a", "market": "m", "guardrail_numerator": 1, "guardrail_denominator": 40}], new, "2026-10-01")
    assert merged[0]["guardrail_reported_on"] == "2026-10-01"


@pytest.mark.parametrize("guard", [False, True])
def test_evaluator_fails_a_plan_that_funds_the_worse_ad(guard):
    """Swap the funded ad for a worse qualifying one, budget maths intact."""
    mod, raw = api.evaluator()
    name, caught = "no clearly better option", 0
    for cid, req in list(api.requests_by_id().items())[:80]:
        req = {**req, **({"evidence_policy": api.insights.evidence_policy()} if guard else {})}
        res = api.build_row(api.store(), req)
        row = api.row_to_csv(res["row"])

        def check(r):
            ev = mod.evaluate_case(raw, req, r, res["trace"], {cid}, risk=True)
            return next((c for c in ev["checks"] if c[1].startswith(name)), None), ev["verdict"]
        good, _ = check(row)
        assert good is None or good[2], (cid, good)   # never a false alarm
        allocs = json.loads(row["allocations_json"])
        if len(allocs) != 1 or req["objective"] != "cost_per_outcome":
            continue
        won = allocs[0]
        cost = {(m["ad_variant_id"], m["scope"]["scope_id"]): (m["spend_usd"] / m["qualifying_outcomes"], m["scope"])
                for m in res["row"]["decision_metrics_json"] if m.get("qualifying_outcomes") and not m.get("excluded_because")}
        mine = cost[(won["ad_variant_id"], won["scope"]["scope_id"])][0]
        worse = next((k for k, v in cost.items() if v[0] > mine + 1e-9), None)
        if worse:
            bad, verdict = check({**row, "allocations_json": json.dumps([{**won, "ad_variant_id": worse[0], "scope": cost[worse][1]}])})
            assert not bad[2] and verdict == "FAIL", (cid, worse)
            caught += 1
    assert caught >= 20


def test_date_range_counts_every_delivery_day():
    """A row covering Nov 1-28 is 28 days of delivery, not one."""
    head = HEAD.strip() + ",delivery_end_date\n"
    row = "gift,California,Meta,4180,142,9,142,2026-11-01,2026-12-13,2026-11-28\n"
    res = client.post("/api/py/uploads/preview", json={"name": "x", "brief": {**BRIEF, "as_of": "2026-12-13", "secondary_limit_pct": 8},
                                                         "csv": head + row}).json()
    assert split(res) == {"gift": 1000}
    assert "day of delivery" not in res["plan"]["rationale"] and "days of delivery" not in res["plan"]["rationale"]
    ev = next(v for v in res["evidence"].values() if v["funded"])
    assert (ev["deliveries_from"], ev["deliveries_to"]) == ("2026-11-01", "2026-11-28")
    one = client.post("/api/py/uploads/preview", json={"name": "x", "brief": {**BRIEF, "as_of": "2026-12-13", "secondary_limit_pct": 8},
                                                         "csv": head + row.replace("2026-11-28", "2026-11-01")}).json()
    assert "only 1 day of delivery" in one["plan"]["rationale"]
