"""Smoke tests for the web API. Run: python3 -m pytest tests/"""
from fastapi.testclient import TestClient

from api.index import app

client = TestClient(app)


def test_health():
    body = client.get("/api/health").json()
    assert body["ok"] and body["clients"] == 30


def test_plan_matches_submission_and_passes_eval():
    res = client.post("/api/plan", json={"case_id": "case_36"}).json()
    assert res["evaluation"]["verdict"] == "PASS"
    sub = client.get("/api/submission/case_36").json()
    key = lambda a: (a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2))
    assert sorted(map(key, res["plan"]["allocations_json"])) == sorted(map(key, sub["allocations_json"]))


def test_what_if_budget_never_overspends():
    res = client.post("/api/plan", json={"case_id": "case_37", "budget_usd": 50}).json()
    total = sum(a["allocation_usd"] for a in res["plan"]["allocations_json"])
    assert total + res["plan"]["unallocated_budget_usd"] <= 50 + 0.01


def test_media_path_traversal_blocked():
    assert client.get("/api/media/media/../ads.sqlite").status_code == 404
