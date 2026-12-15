"""Smoke tests for the web API. Run: python3 -m pytest tests/"""
from fastapi.testclient import TestClient

from api.index import app

client = TestClient(app)


def test_health():
    body = client.get("/api/py/health").json()
    assert body["ok"] and body["clients"] == 30


def test_health_db_touches_the_database():
    body = client.get("/api/py/health/db").json()
    assert body["ok"] and body["database"] in ("sqlite", "postgresql")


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


def test_ask_rules_parser_without_claude():
    q = "Where should Nike put $300 next week while keeping the eligible air return rate at or below 9%?"
    body = client.post("/api/py/ask", json={"question": q}).json()
    assert body["ask"]["parser"] == "rules"
    assert body["request"]["campaign_id"] == next(c["campaign_id"] for c in client.get("/api/py/clients").json() if c["brand"] == "Nike")
    assert body["overrides"]["budget_usd"] == 300 and body["overrides"]["secondary_limit_pct"] == 9
    total = sum(a["allocation_usd"] for a in body["plan"]["allocations_json"]) + body["plan"]["unallocated_budget_usd"]
    assert abs(total - 300) < 0.01


def test_ask_needs_a_client():
    assert client.post("/api/py/ask", json={"question": "Where should we spend $100?"}).status_code == 422


def test_ask_ignores_per_dollar_units():
    from server.ask import parse_rules
    from api.index import store
    p = parse_rules("How many outcomes per $100 would Samsung get from a $250 budget?", store().briefs)
    assert p["budget_usd"] == 250


def test_dataset_views_are_cacheable():
    assert "s-maxage" in client.get("/api/py/clients").headers.get("cache-control", "")
    assert "cache-control" not in client.post("/api/py/plan", json={"case_id": "case_37"}).headers
