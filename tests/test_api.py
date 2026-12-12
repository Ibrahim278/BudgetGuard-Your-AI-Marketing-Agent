"""Smoke tests for the web API. Run: python3 -m pytest tests/"""
from fastapi.testclient import TestClient

from api.index import app

client = TestClient(app)


def test_health():
    body = client.get("/api/py/health").json()
    assert body["ok"] and body["clients"] == 30


def test_plan_matches_submission_and_passes_eval():
    res = client.post("/api/py/plan", json={"case_id": "case_36"}).json()
    assert res["evaluation"]["verdict"] == "PASS"
    sub = client.get("/api/py/submission/case_36").json()
    key = lambda a: (a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2))
    assert sorted(map(key, res["plan"]["allocations_json"])) == sorted(map(key, sub["allocations_json"]))


def test_what_if_budget_never_overspends():
    res = client.post("/api/py/plan", json={"case_id": "case_37", "budget_usd": 50}).json()
    total = sum(a["allocation_usd"] for a in res["plan"]["allocations_json"])
    assert total + res["plan"]["unallocated_budget_usd"] <= 50 + 0.01


def test_media_path_traversal_blocked():
    assert client.get("/api/py/media/media/../ads.sqlite").status_code == 404


def test_evaluation_summary():
    body = client.get("/api/py/evaluation").json()
    assert body["cases"] == 500
    assert body["sample_gold"]["alloc_exact"] == body["sample_gold"]["cases"]


def test_explain_is_off_without_opt_in():
    res = client.post("/api/py/explain", json={"case_id": "case_36"})
    assert res.status_code == 503


def test_portfolio_covers_every_client():
    body = client.get("/api/py/portfolio").json()
    assert body["totals"]["clients"] == 30
    for r in body["clients"]:
        assert r["funded_usd"] + r["unallocated_usd"] <= r["budget_usd"] + 0.01


def test_curve_is_monotone_and_saturates():
    body = client.post("/api/py/curve", json={"case_id": "case_37", "points": 12}).json()
    funded = [p["funded_usd"] for p in body["points"]]
    assert funded == sorted(funded)
    assert body["saturation_budget_usd"] is not None


def test_confidence_flags_rate_at_the_limit():
    from server.insights import confidence, wilson
    lo, hi = wilson(70, 875)
    assert lo < 8 < hi
    m = {"qualifying_outcomes": 200, "secondary": {"numerator": 70, "denominator": 875, "operator": "<=", "limit": 8}}
    assert confidence(m)["level"] == "low"


def test_ab_gallery_and_case_search():
    tests = client.get("/api/py/ab-tests").json()
    assert len(tests) > 50 and all(len(t["arms"]) >= 2 for t in tests)
    assert len(client.get("/api/py/cases").json()) == 537
