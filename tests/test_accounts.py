"""Accounts features with dev auth and a throwaway SQLite database."""
import json
import os
import tempfile

os.environ["SPENDGUARD_DEV_AUTH"] = "on"
os.environ["SPENDGUARD_SQLITE"] = os.path.join(tempfile.mkdtemp(), "t.sqlite")
os.environ["CRON_SECRET"] = "s3cret"
os.environ.setdefault("SPENDGUARD_SECRET_KEY", "x7mL0bqv1yTLvo2R3iX7nW8B1nH0F9sZ5cK2uJ4dQeA=")

from fastapi.testclient import TestClient  # noqa: E402

from api.index import app  # noqa: E402
from server import connectors as cx  # noqa: E402
from server import uploads as up  # noqa: E402

client = TestClient(app)
ME = {"X-Dev-User": "ana@example.com"}
BRIEF = {"brand": "Acme Shoes", "goal": "Sell trainers", "budget_usd": 300, "success_event": "fulfilled order",
         "secondary_metric": "return rate", "secondary_limit_pct": 8}


def test_requires_sign_in():
    assert client.post("/api/py/comments", json={"case_id": "case_37", "body": "hi"}).status_code == 401


def test_review_snapshot_and_history():
    r = client.post("/api/py/reviews", headers=ME, json={"case_id": "case_37", "status": "approved", "comment": "ok", "scenario": {"budget_usd": 200}}).json()
    assert r["snapshot"]["budget_usd"] == "200" and r["user_email"] == "ana@example.com"
    assert client.get("/api/py/reviews?case_id=case_37", headers=ME).json()[0]["status"] == "approved"
    assert len(client.get("/api/py/reviews?mine=true", headers=ME).json()) == 1


def test_comments_thread():
    client.post("/api/py/comments", headers=ME, json={"case_id": "case_41", "body": "Check the London cap"})
    assert client.get("/api/py/comments?case_id=case_41", headers=ME).json()[0]["body"] == "Check the London cap"


def test_upload_preview_plans_with_the_agent_and_evaluator():
    res = client.post("/api/py/uploads/preview", json={"name": "t", "brief": BRIEF, "csv": up.TEMPLATE}).json()
    assert res["plan"]["allocations_json"][0]["ad_variant_id"] == "ad_1"
    assert res["evaluation"]["verdict"] in ("PASS", "PASS_WITH_WARNINGS")
    bad = client.post("/api/py/uploads/preview", json={"name": "t", "brief": BRIEF, "csv": "ad_id,market\nx,y\n"})
    assert bad.status_code == 422 and "missing columns" in bad.json()["detail"]


def test_saved_upload_replans_with_overrides():
    u = client.post("/api/py/uploads", headers=ME, json={"name": "Acme Q4", "brief": BRIEF, "csv": up.TEMPLATE}).json()
    res = client.post(f"/api/py/uploads/{u['id']}/plan", headers=ME, json={"budget_usd": 100}).json()
    assert sum(a["allocation_usd"] for a in res["plan"]["allocations_json"]) <= 100
    assert client.post(f"/api/py/uploads/{u['id']}/plan", headers={"X-Dev-User": "other@example.com"}, json={}).status_code == 404


def test_alerts_and_cron():
    rule = client.post("/api/py/alerts", headers=ME, json={"campaign_id": "campaign_22", "kind": "cushion_below", "threshold": 1}).json()
    listed = client.get("/api/py/alerts", headers=ME).json()
    assert any(a["id"] == rule["id"] and a["firing"] for a in listed)  # CHAGEE sits at its limit
    assert client.get("/api/py/cron/alerts").status_code == 401
    assert client.get("/api/py/cron/alerts", headers={"Authorization": "Bearer s3cret"}).json()["firing"] >= 1


def test_connector_credentials_are_sealed_and_meta_rows_parse():
    c = client.post("/api/py/connections", headers=ME, json={"platform": "meta", "account_id": "123", "credentials": {"access_token": "tok"}}).json()
    assert "secret" not in c and "tok" not in json.dumps(c)

    def fake_http(method, url, headers, body):
        return {"data": [{"ad_id": "9", "ad_name": "Winter promo", "spend": "50.5", "impressions": "1000", "clicks": "20",
                          "region": "Ontario", "publisher_platform": "instagram",
                          "actions": [{"action_type": "offsite_conversion.fb_pixel_purchase", "value": "7"}]}], "paging": {}}

    rows = cx.meta_rows({"access_token": "t"}, {"account_id": "act_1", "since": "2026-11-01", "until": "2026-11-30"}, http=fake_http)
    assert rows[0]["outcomes"] == 7 and rows[0]["market"] == "Ontario" and rows[0]["spend_usd"] == 50.5


def test_google_ads_rows_aggregate():
    calls = []

    def fake_http(method, url, headers, body):
        calls.append(url)
        if "oauth2" in url:
            return {"access_token": "a"}
        return [{"results": [
            {"adGroupAd": {"ad": {"id": "1", "name": "RSA"}}, "campaign": {"name": "Toronto"}, "segments": {"adNetworkType": "SEARCH"},
             "metrics": {"costMicros": "2500000", "conversions": 3, "impressions": "100", "clicks": "9"}},
            {"adGroupAd": {"ad": {"id": "1", "name": "RSA"}}, "campaign": {"name": "Toronto"}, "segments": {"adNetworkType": "SEARCH"},
             "metrics": {"costMicros": "1500000", "conversions": 1, "impressions": "50", "clicks": "4"}}]}]

    rows = cx.google_ads_rows({"developer_token": "d", "client_id": "c", "client_secret": "s", "refresh_token": "r"},
                              {"account_id": "123-456-7890", "since": "2026-11-01", "until": "2026-11-30"}, http=fake_http)
    assert rows == [rows[0]] and rows[0]["spend_usd"] == 4.0 and rows[0]["outcomes"] == 4
    assert "customers/1234567890/googleAds:searchStream" in calls[1]
