"""Plan exports, Google Ads sign-in options and the simulated feed."""
import json
import os
import tempfile

os.environ["SPENDGUARD_DEV_AUTH"] = "on"
os.environ.setdefault("SPENDGUARD_SQLITE", os.path.join(tempfile.mkdtemp(), "e.sqlite"))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.index import app  # noqa: E402
from server import connectors as cx  # noqa: E402
from server import export as ex  # noqa: E402

client = TestClient(app)
BRIEF = {"brand": "Sim Shoes", "goal": "Sell trainers", "budget_usd": 500, "success_event": "order",
         "secondary_metric": "return rate", "secondary_limit_pct": 8}


def test_pdf_and_csv_downloads():
    pdf = client.post("/api/py/export/pdf", json={"case_id": "case_41"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "Cadbury-case_41-plan.pdf" in pdf.headers["content-disposition"]
    csv = client.post("/api/py/export/csv", json={"case_id": "case_41", "budget_usd": 400})
    assert csv.status_code == 200 and csv.text.lstrip("﻿").startswith("case_id,client")
    assert client.post("/api/py/export/xls", json={"case_id": "case_41"}).status_code == 404


def test_csv_blocks_formulas():
    assert ex.safe_cell("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")"
    assert ex.safe_cell("+1") == "'+1" and ex.safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert ex.safe_cell("Shop now") == "Shop now" and ex.safe_cell(-3.5) == -3.5


def test_google_ads_service_account_and_no_developer_token():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    sa = json.dumps({"client_email": "bot@proj.iam.gserviceaccount.com", "private_key": pem, "token_uri": "https://evil.example/token"})
    seen = []

    def fake_http(method, url, headers, body):
        seen.append((url, headers, body))
        return {"access_token": "a"} if "oauth2" in url else [{"results": []}]

    cx.google_ads_rows({"service_account_json": sa}, {"account_id": "1", "since": "2026-11-01", "until": "2026-11-30"}, http=fake_http)
    token_url, _, body = seen[0]
    assert token_url == "https://oauth2.googleapis.com/token" and b"jwt-bearer" in body  # never the key's own token_uri
    assert "developer-token" not in seen[1][1]
    assert cx.missing_credentials("google_ads", {"service_account_json": sa}) == []
    assert cx.missing_credentials("google_ads", {"client_id": "c", "client_secret": "s", "refresh_token": "r"}) == []
    assert cx.missing_credentials("google_ads", {"client_id": "c"})


def test_simulated_feed_needs_no_secret_key(monkeypatch):
    monkeypatch.delenv("SPENDGUARD_SECRET_KEY", raising=False)
    h = {"X-Dev-User": "demo@sim.test"}
    c = client.post("/api/py/connections", headers=h, json={"platform": "simulated", "account_id": "demo-shop", "credentials": {}}).json()
    up = client.post(f"/api/py/connections/{c['id']}/sync", headers=h,
                     json={"since": "2026-11-01", "until": "2026-11-20", "brief": BRIEF, "settle_days": 0}).json()
    assert up["row_count"] if "row_count" in up else up["rows"]
    plan = client.post(f"/api/py/uploads/{up['id']}/plan", headers=h, json={}).json()
    assert plan["plan"]["allocations_json"]
    pdf = client.post(f"/api/py/uploads/{up['id']}/export/pdf", headers=h, json={})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
