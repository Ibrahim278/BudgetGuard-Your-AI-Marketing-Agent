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
    assert s["ad_a"] == 200 and s["ad_b"] == 800
    assert "thin-evidence limit" in res["plan"]["rationale"]
    check = next(c for c in res["evaluation"]["checks"] if c["name"].startswith("thin evidence capped"))
    assert check["ok"]


def test_demo_cases_unchanged_unless_asked():
    base = client.post("/api/py/plan", json={"case_id": "case_33"}).json()
    guarded = client.post("/api/py/plan", json={"case_id": "case_33", "evidence_guard": True}).json()
    assert "evidence_guard" not in base["overrides"] and guarded["overrides"]["evidence_guard"] is True
    assert sum(a["allocation_usd"] for a in guarded["plan"]["allocations_json"]) <= sum(a["allocation_usd"] for a in base["plan"]["allocations_json"])
