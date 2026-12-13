"""Team workspaces, plan-change alerts, settling window and the review queue (dev auth, temp SQLite)."""
import copy
import os
import tempfile
from datetime import date

os.environ["SPENDGUARD_DEV_AUTH"] = "on"
os.environ.setdefault("SPENDGUARD_SQLITE", os.path.join(tempfile.mkdtemp(), "w.sqlite"))
os.environ.setdefault("SPENDGUARD_SECRET_KEY", "x7mL0bqv1yTLvo2R3iX7nW8B1nH0F9sZ5cK2uJ4dQeA=")

from fastapi.testclient import TestClient  # noqa: E402

from api.index import app  # noqa: E402
from server import connectors as cx  # noqa: E402
from server import uploads as up  # noqa: E402

client = TestClient(app)
OWNER = {"X-Dev-User": "owner@team.test"}
MATE = {"X-Dev-User": "mate@team.test"}
STRANGER = {"X-Dev-User": "stranger@else.test"}
BRIEF = {"brand": "Team Shoes", "goal": "Sell trainers", "budget_usd": 300, "success_event": "fulfilled order",
         "secondary_metric": "return rate", "secondary_limit_pct": 8}


def _team():
    ws = client.post("/api/py/workspaces", headers=OWNER, json={"name": "Agency"}).json()
    h = {**OWNER, "X-Workspace": ws["id"]}
    inv = client.post("/api/py/workspace/invites", headers=h, json={"role": "member", "email": "mate@team.test"}).json()
    return ws, h, inv


def test_personal_workspace_on_first_call():
    me = client.get("/api/py/me", headers={"X-Dev-User": "solo@team.test"}).json()
    assert me["workspace"]["role"] == "owner" and me["workspace"]["name"] == "solo's workspace"
    assert len(client.get("/api/py/workspaces", headers={"X-Dev-User": "solo@team.test"}).json()["workspaces"]) == 1


def test_invite_join_and_shared_data():
    ws, h, inv = _team()
    assert "token" in inv
    # wrong email can't use it; right one joins once
    assert client.post("/api/py/invites/accept", headers=STRANGER, json={"token": inv["token"]}).status_code == 403
    assert client.post("/api/py/invites/accept", headers=MATE, json={"token": inv["token"]}).json()["role"] == "member"
    mate = {**MATE, "X-Workspace": ws["id"]}
    client.post("/api/py/comments", headers=h, json={"case_id": "case_37", "body": "Team note"})
    assert client.get("/api/py/comments?case_id=case_37", headers=mate).json()[0]["body"] == "Team note"
    # the note stays out of other workspaces, and outsiders can't pick this one
    assert client.get("/api/py/comments?case_id=case_37", headers=STRANGER).json() == []
    assert client.get("/api/py/comments?case_id=case_37", headers={**STRANGER, "X-Workspace": ws["id"]}).status_code == 403
    members = client.get("/api/py/workspace/members", headers=h).json()
    assert {m["email"] for m in members["members"]} == {"owner@team.test", "mate@team.test"}
    # members can't invite; admins can
    assert client.post("/api/py/workspace/invites", headers=mate, json={}).status_code == 403
    mate_id = next(m["user_id"] for m in members["members"] if m["email"] == "mate@team.test")
    assert client.patch(f"/api/py/workspace/members/{mate_id}", headers=h, json={"role": "admin"}).status_code == 200
    assert client.post("/api/py/workspace/invites", headers=mate, json={}).status_code == 200
    # a used link can't be reused
    assert client.post("/api/py/invites/accept", headers={"X-Dev-User": "x@team.test"}, json={"token": inv["token"]}).status_code == 403


def test_open_invite_works_once():
    ws, h, _ = _team()
    tok = client.post("/api/py/workspace/invites", headers=h, json={}).json()["token"]
    assert client.post("/api/py/invites/accept", headers={"X-Dev-User": "a@x.test"}, json={"token": tok}).status_code == 200
    assert client.post("/api/py/invites/accept", headers={"X-Dev-User": "b@x.test"}, json={"token": tok}).status_code == 410


def test_settling_window_and_protected_merge():
    assert cx.settled_until("2026-12-12", 3, today=date(2026, 12, 13)) == "2026-12-10"
    assert cx.settled_until("2026-11-30", 3, today=date(2026, 12, 13)) == "2026-11-30"
    old = [{"ad_id": "a", "market": "m", "guardrail_numerator": 2, "guardrail_denominator": 40}]
    new = cx.merge_protected(old, [{"ad_id": "a", "market": "m", "outcomes": 9, "guardrail_numerator": None, "guardrail_denominator": None}])
    assert new[0]["guardrail_denominator"] == 40 and new[0]["outcomes"] == 9


def test_new_evidence_changes_approved_plan(monkeypatch):
    h = {"X-Dev-User": "evidence@team.test"}
    rows = up.parse_csv(up.TEMPLATE)
    feed = {"rows": copy.deepcopy(rows)}
    monkeypatch.setitem(cx.FETCHERS, "meta", lambda creds, settings: copy.deepcopy(feed["rows"]))
    conn = client.post("/api/py/connections", headers=h, json={"platform": "meta", "account_id": "1234", "credentials": {"access_token": "t"}}).json()
    synced = client.post(f"/api/py/connections/{conn['id']}/sync", headers=h,
                         json={"since": "2026-11-01", "until": "2026-11-20", "brief": BRIEF, "settle_days": 0}).json()
    case = "upload:" + synced["id"]
    assert client.post("/api/py/reviews", headers=h, json={"case_id": case, "status": "approved", "scenario": {}}).status_code == 200
    rule = client.post("/api/py/alerts", headers=h, json={"campaign_id": case, "kind": "plan_changed"}).json()
    assert not next(a for a in client.get("/api/py/alerts", headers=h).json() if a["id"] == rule["id"])["firing"]
    # the platform now reports the funded ad converting far worse: the plan moves
    funded = client.post(f"/api/py/uploads/{synced['id']}/plan", headers=h, json={}).json()["plan"]["allocations_json"][0]["ad_variant_id"]
    for r in feed["rows"]:
        if r["ad_id"] == funded:
            r["outcomes"] = 0
    client.post(f"/api/py/connections/{conn['id']}/sync", headers=h,
                json={"since": "2026-11-01", "until": "2026-11-20", "upload_id": synced["id"], "settle_days": 0})
    alert = next(a for a in client.get("/api/py/alerts", headers=h).json() if a["id"] == rule["id"])
    assert alert["firing"] and "change the plan approved" in alert["message"]
    # demo clients don't take plan-change alerts
    assert client.post("/api/py/alerts", headers=h, json={"campaign_id": "campaign_22", "kind": "plan_changed"}).status_code == 422


def test_review_queue():
    h = {"X-Dev-User": "queue@team.test"}
    q = client.get("/api/py/review-queue", headers=h).json()
    first = q["items"][0]
    assert q["awaiting"] == len(q["items"]) and first["kind"] == "client"
    client.post("/api/py/reviews", headers=h, json={"case_id": first["case_id"], "status": "approved", "scenario": {}})
    q2 = client.get("/api/py/review-queue", headers=h).json()
    assert q2["awaiting"] == q["awaiting"] - 1
    assert next(i for i in q2["items"] if i["case_id"] == first["case_id"])["review"]["status"] == "approved"


def test_simultaneous_first_requests_share_one_workspace():
    """The account page sends several requests at once on first sign-in."""
    from concurrent.futures import ThreadPoolExecutor

    from server import workspaces as ws
    user = {"id": "dev:race@example.com", "email": "race@example.com"}
    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(lambda _: ws._personal(user), range(8)))
    assert len({w["id"] for w in made}) == 1
    mine = client.get("/api/py/workspaces", headers={"X-Dev-User": "race@example.com"}).json()["workspaces"]
    assert [w["id"] for w in mine] == [made[0]["id"]]
