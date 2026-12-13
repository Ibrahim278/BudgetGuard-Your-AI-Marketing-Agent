"""Workspace tests: accounts, isolation, imports, scenarios, approvals, connections, alerts, exports."""
import json
from datetime import date, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from api.index import app
from spendguard import ask, clients, connectors, db, insights
from spendguard.core import apply_overrides, build_row, demo_context, solve

API = "/api/py"
DAY = (date.today() - timedelta(days=10)).isoformat()
SETTINGS = {"brand": "Acme", "goal": "Spring", "budget_usd": 300, "outcome": "fulfilled order", "limit_metric": "return rate", "limit_pct": 10}
HEAD = "ad_name,date,country,region,spend_usd,outcomes,limit_numerator,limit_denominator,limit_due,max_spend_usd\n"
CSV = HEAD + f"Video,{DAY},US,Boston,100,50,1,50,,100\nStill,{DAY},US,Boston,100,20,1,20,,\nVideo,{DAY},US,Austin,100,60,,60,2020-01-01,\n".replace("2020-01-01", date.today().isoformat())


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("SPENDGUARD_SECRET_KEY", "test-secret")
    db.reset()
    yield
    db.reset()


def sign_up(email="a@example.com", **extra):
    c = TestClient(app)
    r = c.post(f"{API}/auth/signup", json={"name": "Ann", "email": email, "password": "long-enough-pw", **extra})
    assert r.status_code == 200, r.text
    return c


def add_client(c, csv=CSV, **settings):
    rec = c.post(f"{API}/workspace/clients", json={**SETTINGS, **settings}).json()
    r = c.post(f"{API}/workspace/clients/{rec['id']}/import", json={"csv": csv})
    assert r.status_code == 200, r.text
    return rec["id"], rec["campaign_id"]


# -- accounts ------------------------------------------------------------------
def test_sign_in_out_and_lockout():
    c = sign_up()
    assert c.get(f"{API}/me").json()["user"]["role"] == "owner"
    assert "httponly" in c.post(f"{API}/auth/signin", json={"email": "A@example.com", "password": "long-enough-pw"}).headers["set-cookie"].lower()
    old = c.cookies.get("sg_session")
    c.post(f"{API}/auth/signout")
    c.cookies.set("sg_session", old)
    assert c.get(f"{API}/me").json()["user"] is None  # the token is dead, not just forgotten
    d = TestClient(app)
    codes = [d.post(f"{API}/auth/signin", json={"email": "a@example.com", "password": "nope"}).status_code for _ in range(9)]
    assert codes == [401] * 8 + [429]


def test_everything_private_needs_sign_in():
    c = TestClient(app)
    for path in ["team", "workspace/clients", "connections", "alerts", "activity", "scenarios/case_36"]:
        assert c.get(f"{API}/{path}").status_code == 401, path
    assert c.get(f"{API}/cron/daily").status_code == 401


def test_workspaces_cannot_see_each_other():
    a, b = sign_up(), sign_up("b@example.com")
    cid, case = add_client(a)
    s = a.post(f"{API}/scenarios", json={"case_id": case, "name": "x", "overrides": {"budget_usd": 5}}).json()
    conn = a.post(f"{API}/connections", json={"client_id": cid, "provider": "simulated"}).json()
    a.post(f"{API}/activity", json={"case_id": case, "kind": "comment", "note": "hi"})
    for r in [b.get(f"{API}/clients/{case}"), b.post(f"{API}/plan", json={"case_id": case}), b.get(f"{API}/export/{case}.pdf"),
              b.post(f"{API}/compare", json={"case_id": case, "scenarios": [{"name": "x"}]}), b.post(f"{API}/curve", json={"case_id": case}),
              b.put(f"{API}/workspace/clients/{cid}", json=SETTINGS), b.delete(f"{API}/workspace/clients/{cid}"),
              b.post(f"{API}/workspace/clients/{cid}/import", json={"csv": CSV}), b.delete(f"{API}/scenarios/{s['id']}"),
              b.post(f"{API}/connections", json={"client_id": cid, "provider": "simulated"}),
              b.post(f"{API}/connections/{conn['id']}/sync"), b.delete(f"{API}/connections/{conn['id']}"),
              b.post(f"{API}/activity", json={"case_id": case, "kind": "comment", "note": "hi"})]:
        assert r.status_code == 404, r.request.url
    assert b.get(f"{API}/activity").json() == [] and b.get(f"{API}/portfolio").json()["own"] == []
    assert TestClient(app).get(f"{API}/clients/{case}").status_code == 401


def test_invite_joins_once_and_members_cannot_approve():
    a = sign_up()
    token = a.post(f"{API}/team/invite", json={"role": "member"}).json()["path"].split("invite=")[1]
    m = sign_up("m@example.com", invite=token)
    assert len(m.get(f"{API}/team").json()) == 2
    r = TestClient(app).post(f"{API}/auth/signup", json={"name": "X", "email": "x@example.com", "password": "long-enough-pw", "invite": token})
    assert r.status_code == 400
    assert m.post(f"{API}/activity", json={"case_id": "case_36", "kind": "approved"}).status_code == 403
    assert m.post(f"{API}/team/invite", json={}).status_code == 403
    assert m.post(f"{API}/activity", json={"case_id": "case_36", "kind": "comment", "note": "ok"}).status_code == 200


# -- own clients ----------------------------------------------------------------
def test_uploaded_client_goes_through_the_same_agent_and_evaluator():
    c = sign_up()
    cid, case = add_client(c)
    r = c.post(f"{API}/plan", json={"case_id": case}).json()
    split = {(r["ads"][a["ad_variant_id"]]["name"], r["scopes"][a["scope"]["scope_id"]]["region"]): a["allocation_usd"] for a in r["plan"]["allocations_json"]}
    # Boston is capped at $100 and Austin's return rate is still pending
    assert split == {("Video", "Boston"): 100}
    assert r["plan"]["unallocated_budget_usd"] == 200
    assert r["evaluation"]["verdict"] == "PASS", [x for x in r["evaluation"]["checks"] if not x["ok"]]
    # an ad + market update is enough to settle the pending number
    up = c.post(f"{API}/workspace/clients/{cid}/import",
                json={"csv": "ad_name,region,limit_numerator,limit_denominator\nVideo,Austin,2,60\n"}).json()
    assert up["updated"] == 1 and up["results_arrived"] == 1 and up["row_count"] == 3
    r = c.post(f"{API}/plan", json={"case_id": case}).json()
    assert r["plan"]["unallocated_budget_usd"] == 0 and r["evaluation"]["verdict"] == "PASS"
    assert any(a["kind"] == "results_arrived" for a in c.get(f"{API}/alerts").json())
    assert c.get(f"{API}/portfolio").json()["own"][0]["brand"] == "Acme"


def test_import_errors_name_the_row_and_change_nothing():
    c = sign_up()
    cid, _ = add_client(c)
    bad = HEAD + "A,12/01/2026,US,,x,1.5,9,3,,\nB,2026-01-01,US,,5,1,9,3,,\n"
    r = c.post(f"{API}/workspace/clients/{cid}/import", json={"csv": bad})
    assert r.status_code == 422 and len(r.json()["detail"]["problems"]) == 3
    amb = c.post(f"{API}/workspace/clients/{cid}/import", json={"csv": "ad_name,limit_numerator\nVideo,1\n"})
    assert amb.status_code == 422 and "matches 2" in amb.text
    assert c.get(f"{API}/workspace/clients").json()[0]["row_count"] == 3
    for junk in ["", "nope\n1\n", "ad_name,nan\n"]:
        assert c.post(f"{API}/workspace/clients/{cid}/import", json={"csv": junk}).status_code == 422


def test_reimporting_the_same_file_does_not_duplicate():
    rows, _, _ = clients.merge_rows([], clients.parse_csv(CSV), False)
    again, counts, arrived = clients.merge_rows(rows, clients.parse_csv(CSV), False)
    assert again == rows and counts == {"added": 0, "updated": 3} and not arrived


def test_template_imports_and_higher_is_better_limits_work():
    c = sign_up()
    _, case = add_client(c, csv=clients.TEMPLATE, limit_metric="on time rate", limit_operator=">=", limit_pct=90, as_of="2026-12-12")
    r = c.post(f"{API}/plan", json={"case_id": case}).json()
    assert r["plan"]["allocations_json"] == [] and r["evaluation"]["verdict"] == "PASS"


def test_empty_client_has_an_empty_plan():
    c = sign_up()
    rec = c.post(f"{API}/workspace/clients", json=SETTINGS).json()
    r = c.post(f"{API}/plan", json={"case_id": rec["campaign_id"]})
    assert r.status_code == 200 and r.json()["plan"]["unallocated_budget_usd"] == 300
    assert c.post(f"{API}/curve", json={"case_id": rec["campaign_id"]}).status_code == 200
    assert c.get(f"{API}/portfolio").status_code == 200


# -- insights ---------------------------------------------------------------------
def test_every_demo_request_supports_every_insight():
    ctx = demo_context()
    for req in ctx.requests.values():
        sol = solve(ctx, req)
        row = build_row(ctx.store, req)["row"]
        assert sum(a["amount"] for a in sol.allocations) == pytest.approx(sum(a["allocation_usd"] for a in row["allocations_json"]))
        curve = insights.budget_curve(ctx, req)
        at = next(p for p in curve["points"] if p["budget"] == curve["budget"])
        assert at["funded"] == pytest.approx(sol.planner.budget - sol.unallocated, abs=0.01)
        assert at["result"] == pytest.approx(insights.projected(sol, sol.allocations))
        for c in insights.confidence(sol):
            assert c["rate_low"] <= c["rate_high"] and c["cost_low"] <= c["cost_high"]
        insights.pending_results(ctx, sol)


def test_confidence_knows_small_samples():
    lo, hi = insights.wilson(1, 25)
    assert 0.6 < lo < 0.8 and 19 < hi < 20  # textbook Wilson interval
    lo, hi = insights.poisson_interval(10)
    assert lo == pytest.approx(4.8, abs=.05) and hi == pytest.approx(18.39, abs=.05)
    c = sign_up()
    _, case = add_client(c)
    conf = {(x["ad_name"], x["market"]): x for x in c.post(f"{API}/plan", json={"case_id": case}).json()["confidence"]}
    assert conf[("Video", "Boston")]["level"] == "low"  # 1 of 50 could still be above 10%
    big = HEAD + f"Video,{DAY},US,Boston,9000,5000,100,5000,,\n"
    _, case = add_client(c, csv=big)
    assert c.post(f"{API}/plan", json={"case_id": case}).json()["confidence"][0]["level"] == "high"


def test_compare_explains_each_change():
    c = TestClient(app)
    r = c.post(f"{API}/compare", json={"case_id": "case_36", "scenarios": [
        {"name": "Base"}, {"name": "No money", "overrides": {"budget_usd": 0}}, {"name": "Early", "overrides": {"as_of": "2020-01-01"}}]}).json()
    base, none, early = r["scenarios"]
    assert base["changes"] == [] and base["funded_usd"] > 0
    assert none["changes"] and all(x["after"] == 0 and x["reason"] for x in none["changes"])
    assert early["changes"][0]["reason"] == "no results visible at this cutoff"


def test_portfolio_uses_newest_request():
    body = TestClient(app).get(f"{API}/portfolio").json()
    assert len(body["demo"]) == 30 and body["own"] == []
    reqs = demo_context().requests.values()
    for row in body["demo"]:
        assert row["as_of"] == max(r["as_of"] for r in reqs if r["campaign_id"] == row["campaign_id"])
        assert row["funded_usd"] + row["unallocated_usd"] == pytest.approx(row["budget_usd"])


# -- questions ----------------------------------------------------------------------
REQ = {"budget_usd": "200", "secondary_limit_pct": "8", "secondary_operator": "<=", "secondary_metric": "return_rate", "as_of": "2026-12-10"}


@pytest.mark.parametrize("text,want", [
    ("What if returns must stay under 6%?", {"secondary_limit_pct": 6}),
    ("What if the budget was $1,500?", {"budget_usd": 1500}),
    ("raise the budget by $50", {"budget_usd": 250}),
    ("raise the budget to $500", {"budget_usd": 500}),
    ("cut the budget by 20% and keep returns below 5%", {"budget_usd": 160, "secondary_limit_pct": 5}),
    ("double the budget", {"budget_usd": 400}),
    ("spend $2k with data up to December 5", {"budget_usd": 2000, "as_of": "2026-12-05"}),
    ("tighten the limit by 2 points", {"secondary_limit_pct": 6}),
    ("use evidence as of 2026-12-01", {"as_of": "2026-12-01"}),
])
def test_rules_read_common_questions(text, want):
    assert ask.interpret(text, REQ)["overrides"] == want


def test_unreadable_or_silly_questions_are_refused():
    c = TestClient(app)
    for text in ["which ad is best?", "limit of 400%", "budget of $99,000,000", "as of 2026-02-31"]:
        assert c.post(f"{API}/ask", json={"case_id": "case_36", "text": text}).status_code == 422, text


def test_claude_answers_are_checked():
    class Fake:
        enabled = True

        def __init__(self, **kw):
            self.out = {"understood": True, "budget_usd": None, "secondary_limit_pct": None, "as_of": None, "summary": "", **kw}

        def json_call(self, *a, **k):
            return self.out

    assert ask.interpret("a bit more cash", REQ, Fake(budget_usd=240))["interpreter"] == "claude"
    with pytest.raises(ask.NotUnderstood):
        ask.interpret("x", REQ, Fake(secondary_limit_pct=900))
    with pytest.raises(ask.NotUnderstood):
        ask.interpret("x", REQ, Fake(understood=False, summary="No."))


# -- approvals, scenarios, alerts ------------------------------------------------------
def test_approval_records_the_server_plan_and_flags_changes():
    c = sign_up()
    cid, case = add_client(c)
    stale = c.post(f"{API}/activity", json={"case_id": case, "kind": "approved", "seen_split": [["ad_1", "scope_1", 5]]})
    assert stale.status_code == 409
    a = c.post(f"{API}/activity", json={"case_id": case, "kind": "approved"}).json()
    assert a["snapshot"]["allocations"][0]["amount"] == 100
    assert c.post(f"{API}/activity", json={"case_id": case, "kind": "rejected"}).status_code == 422
    c.post(f"{API}/workspace/clients/{cid}/import", json={"csv": "ad_name,region,limit_numerator,limit_denominator\nVideo,Austin,2,60\n"})
    changed = [x for x in c.get(f"{API}/alerts").json() if x["kind"] == "plan_changed"]
    assert len(changed) == 1
    assert c.post(f"{API}/alerts/check").json()["new"] == 0  # the same condition isn't raised twice
    c.post(f"{API}/alerts/read")
    assert c.get(f"{API}/me").json()["unread_alerts"] == 0


def test_scenarios_save_and_delete():
    c = sign_up()
    s = c.post(f"{API}/scenarios", json={"case_id": "case_36", "name": "Half", "overrides": {"budget_usd": 60}}).json()
    assert c.get(f"{API}/scenarios/case_36").json()[0]["overrides"] == {"budget_usd": 60}
    assert c.delete(f"{API}/scenarios/{s['id']}").status_code == 200
    assert c.post(f"{API}/scenarios", json={"case_id": "nope", "name": "x", "overrides": {}}).status_code == 404


# -- exports --------------------------------------------------------------------------
def test_exports():
    c = TestClient(app)
    pdf = c.get(f"{API}/export/case_36.pdf")
    assert pdf.content.startswith(b"%PDF") and pdf.content.count(b"/Type /Page\n") == 1
    csv_ = c.get(f"{API}/export/case_36.csv?budget_usd=50")
    assert "Unallocated" in csv_.text and "attachment" in csv_.headers["content-disposition"]
    assert c.get(f"{API}/export/case_36.exe").status_code == 404


def test_csv_export_neutralises_formulas():
    c = sign_up()
    _, case = add_client(c, csv=HEAD + f"=HYPERLINK(1),{DAY},US,,100,50,1,50,,\n", brand="+Acme")
    text = c.get(f"{API}/export/{case}.csv").text
    assert "'=HYPERLINK" in text and "'+Acme" in text


def test_pdf_handles_long_and_non_latin_text():
    c = sign_up()
    _, case = add_client(c, csv=HEAD + f"<b>Ünï & 広告 {'x' * 300},{DAY},US,,100,50,1,50,,\n", question="Why? " * 300)
    r = c.get(f"{API}/export/{case}.pdf")
    assert r.status_code == 200 and r.content.count(b"/Type /Page\n") == 1


# -- ad platforms ---------------------------------------------------------------------
def fake(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_meta_pages_and_counts_the_chosen_action():
    seen = []

    def handler(req):
        seen.append(req)
        page2 = "after" in req.url.params
        row = {"ad_id": "9", "ad_name": "Video", "adset_name": "Set", "country": "US", "account_currency": "USD", "impressions": "100",
               "clicks": "10", "spend": "12.50", "actions": [{"action_type": "purchase", "value": "3"}, {"action_type": "link_click", "value": "10"}]}
        return httpx.Response(200, json={"data": [row], "paging": {"cursors": {"after": "x"}, **({} if page2 else {"next": "https://evil.test"})}})

    cfg = connectors.clean_config("meta", {"account_id": "act_12-3", "action_type": "purchase"}, "tok")
    rows = connectors.fetch("meta", cfg, "tok", fake(handler))
    assert len(rows) == 1 and rows[0]["spend_usd"] == 25 and rows[0]["outcomes"] == 6
    assert all(r.url.host == "graph.facebook.com" and "tok" not in str(r.url) for r in seen) and len(seen) == 2
    assert rows[0]["date"] == (date.today() - timedelta(days=7)).isoformat()


def test_google_signs_in_with_a_service_account_only_at_google():
    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    key = json.dumps({"client_email": "x@y.iam", "private_key": pem, "token_uri": "https://evil.test/token"})
    hosts = []

    def handler(req):
        hosts.append(req.url.host)
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "abc"})
        assert req.headers["authorization"] == "Bearer abc" and req.headers["login-customer-id"] == "999"
        return httpx.Response(200, json={"results": [{
            "customer": {"currencyCode": "USD"}, "campaign": {"name": "Brand"}, "adGroup": {"name": "Core"},
            "adGroupAd": {"ad": {"id": "5"}}, "segments": {"adNetworkType": "SEARCH"},
            "metrics": {"impressions": "50", "clicks": "5", "costMicros": "2500000", "conversions": 1.6}}]})

    cfg = connectors.clean_config("google", {"account_id": "123-456", "manager_id": "9-99"}, key)
    rows = connectors.fetch("google", cfg, key, fake(handler))
    assert rows[0]["spend_usd"] == 2.5 and rows[0]["outcomes"] == 2 and hosts == ["oauth2.googleapis.com", "googleads.googleapis.com"]


def test_platform_errors_are_reported_without_the_credential():
    cfg = connectors.clean_config("meta", {"account_id": "1", "action_type": "purchase"}, "tok")
    with pytest.raises(connectors.ConnectorError, match="expired"):
        connectors.fetch("meta", cfg, "tok", fake(lambda r: httpx.Response(400, json={"error": {"message": "Token expired"}})))
    euro = {"data": [{"ad_id": "1", "ad_name": "a", "account_currency": "EUR"}]}
    with pytest.raises(connectors.ConnectorError, match="USD only"):
        connectors.fetch("meta", cfg, "tok", fake(lambda r: httpx.Response(200, json=euro)))


def test_sync_keeps_uploaded_limit_numbers_and_never_returns_the_secret(monkeypatch):
    c = sign_up()
    rec = c.post(f"{API}/workspace/clients", json=SETTINGS).json()
    conn = c.post(f"{API}/connections", json={"client_id": rec["id"], "provider": "simulated"}).json()
    assert conn["last_ok"], conn
    c.post(f"{API}/workspace/clients/{rec['id']}/import", json={"csv": "ad_name,country,limit_numerator,limit_denominator\nSimulated video,US,1,50\n"})
    plan = lambda: c.post(f"{API}/plan", json={"case_id": rec["campaign_id"]}).json()  # noqa: E731
    assert plan()["plan"]["unallocated_budget_usd"] == 0
    again = c.post(f"{API}/connections/{conn['id']}/sync").json()
    assert "4 updated" in again["last_result"] and plan()["plan"]["unallocated_budget_usd"] == 0

    monkeypatch.setattr(connectors, "fetch", lambda *a, **k: (_ for _ in ()).throw(connectors.ConnectorError("Token expired")))
    r = c.post(f"{API}/connections", json={"client_id": rec["id"], "provider": "meta", "config": {"account_id": "1", "action_type": "purchase"}, "secret": "SEKRIT"})
    assert r.status_code == 200 and r.json()["last_ok"] is False and "SEKRIT" not in r.text + c.get(f"{API}/connections").text
    with db.session_scope() as s:
        stored = s.get(db.Connection, r.json()["id"]).secret
        assert "SEKRIT" not in stored and connectors.decrypt(stored) == "SEKRIT"


def test_daily_job_needs_its_secret(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3")
    c = sign_up()
    rec = c.post(f"{API}/workspace/clients", json=SETTINGS).json()
    c.post(f"{API}/connections", json={"client_id": rec["id"], "provider": "simulated"})
    assert c.get(f"{API}/cron/daily", headers={"Authorization": "Bearer no"}).status_code == 401
    assert c.get(f"{API}/cron/daily", headers={"Authorization": "Bearer s3"}).json()["synced"] == 1


def test_overrides_keep_the_original_request():
    base = demo_context().requests["case_36"]
    req, used = apply_overrides(base, {"budget_usd": 1234567.89})
    assert req["budget_usd"] == "1234567.89" and base["budget_usd"] == "125" and used == {"budget_usd": 1234567.89}


def test_serverless_without_a_database_says_so(monkeypatch):
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setenv("VERCEL", "1")
    db.reset()
    c = TestClient(app)
    assert c.get(f"{API}/portfolio").status_code == 200  # the demo still works
    r = c.post(f"{API}/auth/signup", json={"name": "A", "email": "a@example.com", "password": "long-enough-pw"})
    assert r.status_code == 503 and "DATABASE_URL" in r.json()["detail"]


def test_room_left_is_comparable_across_limit_directions():
    assert insights.limit_room("<=", 8) == 8 and insights.limit_room(">=", 90) == 10
    rows = TestClient(app).get(f"{API}/portfolio").json()["demo"]
    linkedin = next(r for r in rows if r["brand"] == "LinkedIn")["closest"]
    assert linkedin["operator"] == ">=" and linkedin["room_share"] == pytest.approx(linkedin["gap_points"] / 10)
