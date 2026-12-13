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
    assert "ad_a" in split(client.post(f"/api/py/uploads/{u['id']}/plan", headers=H, json={}).json())  # off by default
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
