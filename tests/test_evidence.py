"""Thin-evidence rule: a 6-outcome star ad can't take most of a budget when the rule is on."""
import os
import tempfile

os.environ["SPENDGUARD_DEV_AUTH"] = "on"
os.environ.setdefault("SPENDGUARD_SQLITE", os.path.join(tempfile.mkdtemp(), "ev.sqlite"))

from fastapi.testclient import TestClient  # noqa: E402

from api.index import app  # noqa: E402

client = TestClient(app)
H = {"X-Dev-User": "audit@test.dev"}
BRIEF = {"brand": "Audit Shoes", "goal": "Sell trainers", "budget_usd": 1000, "success_event": "order",
         "secondary_metric": "return rate", "secondary_limit_pct": 10}
# ad_a: 6 orders at $5 each, 0/6 returns. ad_b: 400 orders at $10 each, 200/4000 returns.
CSV = ("ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,reported_on,delivery_date\n"
       "ad_a,California,Facebook,30,6,0,6,2026-11-20,2026-11-10\n"
       "ad_b,New York,Facebook,4000,400,200,4000,2026-11-20,2026-11-10\n")


def split(res):
    return {a["ad_variant_id"]: a["allocation_usd"] for a in res["plan"]["allocations_json"]}


def test_thin_ad_takes_everything_without_the_rule():
    u = client.post("/api/py/uploads", headers=H, json={"name": "audit", "brief": BRIEF, "csv": CSV}).json()
    off = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={"evidence_guard": False}).json()
    assert split(off).get("ad_a") == 1000


def test_rule_caps_thin_ad_and_evaluator_checks_it():
    u = client.post("/api/py/uploads", headers=H, json={"name": "audit2", "brief": BRIEF, "csv": CSV}).json()
    assert "ad_a" not in split(client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={}).json())  # on by default for uploads
    res = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={"evidence_guard": True}).json()
    s = split(res)
    # conservative ranking puts the 400-order ad first; the 6-order ad could take at most 6/30 = 20% anyway
    assert s.get("ad_b") == 1000 and not s.get("ad_a")
    check = next(c for c in res["evaluation"]["checks"] if c["name"].startswith("thin evidence capped"))
    assert check["ok"]


def test_demo_cases_unchanged_unless_asked():
    base = client.post("/api/py/plan", json={"case_id": "case_33"}).json()
    guarded = client.post("/api/py/plan", json={"case_id": "case_33", "evidence_guard": True}).json()
    assert "evidence_guard" not in base["overrides"] and guarded["overrides"]["evidence_guard"] is True
    assert sum(a["allocation_usd"] for a in guarded["plan"]["allocations_json"]) <= sum(a["allocation_usd"] for a in base["plan"]["allocations_json"])



def test_cap_grows_with_settled_outcomes():
    """Only the thin ad qualifies: it gets n/30 of the budget, more as outcomes settle."""
    def plan_for(n):
        csv = ("ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,reported_on,delivery_date\n"
               f"ad_a,California,Facebook,{5 * n},{n},0,{n},2026-11-20,2026-11-10\n")
        u = client.post("/api/py/uploads", headers=H, json={"name": f"n{n}", "brief": BRIEF, "csv": csv}).json()
        return client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={"evidence_guard": True}).json()
    six, fifteen, forty = plan_for(6), plan_for(15), plan_for(40)
    assert split(six)["ad_a"] == 200 and split(fifteen)["ad_a"] == 500 and split(forty)["ad_a"] == 1000
    assert "evidence limit" in six["plan"]["rationale"]
    assert next(c for c in six["evaluation"]["checks"] if c["name"].startswith("thin evidence capped"))["ok"]


def test_poisson_lower_bound():
    import importlib
    planner = importlib.import_module("agent.planner")
    assert planner.poisson_lower(0) == 0 and 1 < planner.poisson_lower(6) < 3 and 350 < planner.poisson_lower(400) < 400


def test_evaluator_flags_thin_concentration_on_its_own():
    """Without the planner rule, the evaluator's own risk check still warns about the 6-order ad."""
    u = client.post("/api/py/uploads", headers=H, json={"name": "risk", "brief": BRIEF, "csv": CSV}).json()
    off = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={"evidence_guard": False}).json()
    risk = next(c for c in off["evaluation"]["checks"] if c["area"] == "Risk")
    assert not risk["ok"] and "6 settled outcomes" in risk["detail"] and off["evaluation"]["verdict"] == "PASS_WITH_WARNINGS"
    on = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={"evidence_guard": True}).json()
    assert next(c for c in on["evaluation"]["checks"] if c["area"] == "Risk")["ok"]


def test_evidence_beside_each_dollar_and_stale_guardrail_fails_loudly():
    """Outcomes restated weeks after the guardrail report: the plan FAILs on your own data."""
    csv = ("ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,reported_on,delivery_date\n"
           "ad_b,New York,Facebook,4000,400,200,4000,2026-11-20,2026-11-10\n")
    u = client.post("/api/py/uploads", headers=H, json={"name": "fresh", "brief": BRIEF, "csv": csv}).json()
    res = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={}).json()
    ev = next(v for v in res["evidence"].values() if v["funded"])
    assert ev["settled_outcomes"] == 400 and ev["cutoff"] and ev["guardrail_reported_on"] and ev["fresh"]
    assert res["evaluation"]["verdict"] != "FAIL"

    from server import evidence
    stale = {"x|s": {"funded": True, "fresh": False, "issues": ["guardrail data is 30 days older"]}}
    assert evidence.stale_funded(stale) == ["x in s: guardrail data is 30 days older"]


def test_demo_case_shows_evidence_and_warns_on_stale_guardrail():
    res = client.post("/api/py/plan", json={"case_id": "case_126"}).json()
    funded = [v for v in res["evidence"].values() if v["funded"]]
    assert funded and all("cutoff" in v and "settled_outcomes" in v for v in funded)
    check = next(c for c in res["evaluation"]["checks"] if c["name"].startswith("guardrail data covers"))
    assert not check["ok"] and res["evaluation"]["verdict"] == "PASS_WITH_WARNINGS"


def test_sync_refresh_with_old_returns_fails_loudly(monkeypatch):
    import copy

    from server import connectors as cx
    monkeypatch.setenv("SPENDGUARD_SECRET_KEY", "x7mL0bqv1yTLvo2R3iX7nW8B1nH0F9sZ5cK2uJ4dQeA=")
    h = {"X-Dev-User": "fresh@test.dev"}
    csv = ("ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,reported_on,delivery_date\n"
           "ad_b,New York,Facebook,4000,400,200,4000,2026-11-01,2026-10-25\n")
    u = client.post("/api/py/uploads", headers=h, json={"name": "acct", "brief": BRIEF, "csv": csv}).json()
    assert client.post(f"/api/py/uploads/{u['id']}/plan", headers=h, json={}).json()["evaluation"]["verdict"] != "FAIL"
    # a month later the platform restates orders; returns still come from the old CSV
    new = [{"ad_id": "ad_b", "ad_copy": "", "cta": "", "market": "New York", "country": "", "platform": "Facebook", "audience": "",
            "channel": "", "os": "", "language": "", "spend_usd": 6000.0, "outcomes": 600, "impressions": 0, "clicks": 0,
            "max_spend_usd": None, "guardrail_numerator": None, "guardrail_denominator": None,
            "delivery_date": "2026-10-25", "reported_on": "2026-12-01"}]
    monkeypatch.setitem(cx.FETCHERS, "meta", lambda creds, settings: copy.deepcopy(new))
    conn = client.post("/api/py/connections", headers=h, json={"platform": "meta", "account_id": "999", "credentials": {"access_token": "t"}}).json()
    client.post(f"/api/py/connections/{conn['id']}/sync", headers=h,
                json={"since": "2026-10-01", "until": "2026-12-01", "upload_id": u["id"], "settle_days": 0})
    res = client.post(f"/api/py/uploads/{u['id']}/plan", headers=h, json={}).json()
    assert res["evaluation"]["verdict"] == "FAIL"
    check = next(c for c in res["evaluation"]["checks"] if c["name"].startswith("guardrail data covers"))
    assert "30 days older" in check["detail"]


def test_replay_harness_runs_and_scores():
    import importlib.util
    import pathlib
    spec = importlib.util.spec_from_file_location("replay", pathlib.Path("code/evaluation/replay.py"))
    rp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rp)
    import csv
    reqs = list(csv.DictReader(open("dataset/marketing_requests.csv", encoding="utf-8")))[:10]
    res = rp.replay(rp.DataStore(rp.ROOT / "dataset"), reqs, [0, 14], None)
    s0, s14 = rp.summarize(res[0]), rp.summarize(res[14], res[0])
    assert s0["plans"] == 10 and s0["breach_pct"] is not None and 0 <= s14["held_back_pct"] <= 100


def test_one_day_old_results_are_held_back_until_returns_can_arrive():
    """40 orders and 0 returns from yesterday: the 7-day return window hasn't closed, so nothing is funded yet."""
    brief = dict(BRIEF, as_of="2026-11-21")
    csv = ("ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,reported_on,delivery_date\n"
           "ad_new,California,Facebook,200,40,0,40,2026-11-21,2026-11-20\n")
    u = client.post("/api/py/uploads", headers=H, json={"name": "fresh", "brief": brief, "csv": csv}).json()
    res = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={}).json()
    assert not split(res) and res["plan"]["unallocated_budget_usd"] == 1000
    m = res["plan"]["decision_metrics_json"][0]
    assert m["outcomes_past_guardrail_window"] == 0 and any("results too new" in r for r in m["excluded_because"])
    off = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={"evidence_guard": False}).json()
    assert split(off) == {"ad_new": 1000}   # the old behaviour, still available with the rules off


def test_cap_counts_only_outcomes_past_the_window():
    """Old deliveries count, yesterday's don't: 15 matured of 55 orders -> at most 15/30 of the budget."""
    brief = dict(BRIEF, as_of="2026-11-21")
    csv = ("ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,reported_on,delivery_date\n"
           "ad_a,California,Facebook,75,15,0,15,2026-11-21,2026-11-01\n"
           "ad_a,California,Facebook,200,40,0,40,2026-11-21,2026-11-20\n")
    u = client.post("/api/py/uploads", headers=H, json={"name": "mixed", "brief": brief, "csv": csv}).json()
    res = client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={}).json()
    assert split(res) == {"ad_a": 500}
    assert "40 more are still inside the 7-day guardrail window" in res["plan"]["rationale"]
    assert next(c for c in res["evaluation"]["checks"] if c["name"].startswith("thin evidence capped"))["ok"]
    assert res["evidence"]["ad_a|scope_1"]["outcomes_past_window"] == 15
