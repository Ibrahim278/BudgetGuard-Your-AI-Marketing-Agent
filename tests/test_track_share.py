"""Plan vs. actual, and client links."""
import os
import tempfile

os.environ["SPENDGUARD_DEV_AUTH"] = "on"
os.environ.setdefault("SPENDGUARD_SQLITE", os.path.join(tempfile.mkdtemp(), "t.sqlite"))

from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from datetime import date, timedelta  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from api.index import app  # noqa: E402
from server import db, track  # noqa: E402

client = TestClient(app)
ME, OTHER = {"X-Dev-User": "track@example.com"}, {"X-Dev-User": "stranger@example.com"}
P = "/api/py"
BRIEF = {"brand": "Buds Co", "goal": "Sell earbuds", "budget_usd": 2000, "success_event": "fulfilled order",
         "secondary_metric": "return rate", "secondary_limit_pct": 8, "as_of": "2026-01-31"}
CSV = """ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,max_spend_usd,delivery_date,delivery_end_date,reported_on
gift,California,facebook,1200,80,4,80,900,2026-01-02,2026-01-10,2026-01-30
gift,Texas,facebook,900,50,3,50,700,2026-01-02,2026-01-10,2026-01-30
deal,California,instagram,1000,90,14,90,900,2026-01-02,2026-01-10,2026-01-30
"""


def upload():
    return client.post(f"{P}/uploads", headers=ME, json={"name": "Buds", "brief": BRIEF, "csv": CSV}).json()["id"]


def approve(uid):
    return client.post(f"{P}/reviews", headers=ME, json={"case_id": f"upload:{uid}", "status": "approved", "scenario": {}}).json()


def actuals(review, lines, **over):
    return {"review_id": review["id"], "delivered_from": "2026-02-01", "delivered_to": "2026-02-10", "counted_on": "2026-03-01", "lines": lines, **over}


def test_chance():
    assert track.chance(10, 100, 10, 100) == 1.0
    assert track.chance(0, 0, 5, 10) is None and track.chance(0, 10, 0, 10) is None
    assert abs(track.chance(5, 100, 0, 100) - 2 / 32) < 1e-9
    assert track.chance(60, 900, 80, 1200) > 0.9 > 0.01 > track.chance(20, 900, 80, 1200)
    assert abs(track.chance(2150, 1, 2000, 1) - track.chance(2075, 1, 1925, 1)) < 0.01     # both methods agree


def test_results_are_scored_for_the_money_spent():
    uid = upload()
    rev = approve(uid)
    assert [(x["ad_id"], x["market"], x["allocation_usd"]) for x in rev["snapshot"]["lines"]] == [("gift", "California", 900), ("gift", "Texas", 700)]
    url = f"{P}/uploads/{uid}/results"
    assert client.get(url, headers=ME).json()["plans"][0]["report"] is None
    body = actuals(rev, [{"line": 0, "spend_usd": 600, "outcomes": 41, "guardrail_numerator": 2, "guardrail_denominator": 41},
                         {"line": 1, "spend_usd": 700, "outcomes": 10, "guardrail_numerator": 3, "guardrail_denominator": 10}])
    rep = client.post(url, headers=ME, json=body).json()["report"]
    a, b = rep["lines"]
    assert (a["expected_outcomes"], a["verdict"], a["guardrail_kept"]) == (40.0, "in_line", True)
    assert (b["verdict"], b["guardrail_kept"]) == ("worse", False)
    assert (rep["spend_usd"], rep["outcomes"], rep["guardrail_kept"], rep["guardrail_judged"]) == (1300, 51, 1, 2)
    # counted too soon: the return rate is shown but not judged; the later count replaces this one
    rep = client.post(url, headers=ME, json={**body, "counted_on": "2026-02-12"}).json()["report"]
    assert rep["guardrail_judged"] == 0 and rep["lines"][0]["guardrail_status"] == "too_early"
    rec = client.get(f"{P}/track-record", headers=ME).json()
    assert rec["plans"] == 1 and rec["guardrail_judged"] == 0
    assert client.get(f"{P}/track-record", headers=OTHER).json()["plans"] == 0
    assert client.get(url, headers=OTHER).status_code == 404 == client.post(url, headers=OTHER, json=body).status_code


def test_results_must_be_new_and_complete():
    uid = upload()
    rev = approve(uid)
    ok = [{"line": 0, "spend_usd": 10, "outcomes": 1}]
    tomorrow = (date.today() + timedelta(days=5)).isoformat()
    for body, words in [
        (actuals(rev, ok, delivered_from="2026-01-02"), "before the plan's evidence"),     # the plan's own evidence can't score it
        (actuals(rev, ok, delivered_to="2026-01-31"), "in order"),
        (actuals(rev, ok, counted_on=tomorrow), "future"),
        (actuals(rev, ok * 2), "once"), (actuals(rev, [{"line": 9, "spend_usd": 1, "outcomes": 1}]), "once"),
        (actuals(rev, [{"line": 0, "spend_usd": 0, "outcomes": 3}]), "spent"), (actuals(rev, [{"line": 0, "spend_usd": 0, "outcomes": 0}]), "at least one"),
        (actuals(rev, [{"line": 0, "spend_usd": 5, "outcomes": 3, "guardrail_numerator": 1}]), "both"),
        (actuals(rev, [{"line": 0, "spend_usd": 5, "outcomes": 3, "guardrail_numerator": 4, "guardrail_denominator": 3}]), "larger"),
    ]:
        r = client.post(f"{P}/uploads/{uid}/results", headers=ME, json=body)
        assert r.status_code == 422 and words in r.json()["detail"], (words, r.json())


def test_client_link_shows_a_frozen_plan_and_takes_one_decision():
    uid = upload()
    s = client.post(f"{P}/uploads/{uid}/shares", headers=ME, json={"budget_usd": 1000}).json()
    tok = {"token": s["token"]}
    assert "token" not in client.get(f"{P}/uploads/{uid}/shares", headers=ME).json()[0]
    r = client.post(f"{P}/shared/view", json=tok)
    assert r.headers["cache-control"] == "no-store" and "track@example.com" not in r.text and "token_hash" not in r.text
    plan = r.json()["plan"]
    assert plan["brand"] == "Buds Co" and float(plan["budget_usd"]) == 1000 and sum(x["allocation_usd"] for x in plan["lines"]) <= 1000
    db.patch("uploads", uid, brief={**client.get(f"{P}/uploads", headers=ME).json()[0]["brief"], "brand": "Changed"})
    assert client.post(f"{P}/shared/view", json=tok).json()["plan"] == plan
    body = {**tok, "status": "approved", "name": " Dana  Lee ", "comment": "Go"}
    with ThreadPoolExecutor(4) as ex:
        codes = sorted(x.status_code for x in ex.map(lambda _: client.post(f"{P}/shared/decision", json=body), range(4)))
    assert codes == [200, 409, 409, 409]
    (rev,) = client.get(f"{P}/reviews?case_id=upload:{uid}", headers=ME).json()
    assert rev["user_email"] == "Dana Lee (client link)" and rev["status"] == "approved" and rev["snapshot"]["lines"] == plan["lines"]
    assert client.get(f"{P}/uploads/{uid}/results", headers=ME).json()["plans"][0]["review_id"] == rev["id"]


def test_client_links_can_be_view_only_expire_and_be_switched_off():
    uid = upload()
    make = lambda **b: client.post(f"{P}/uploads/{uid}/shares", headers=ME, json=b).json()  # noqa: E731
    view = lambda t: client.post(f"{P}/shared/view", json={"token": t}).status_code  # noqa: E731
    ro = make(can_decide=False)
    assert view(ro["token"]) == 200
    assert client.post(f"{P}/shared/decision", json={"token": ro["token"], "status": "approved", "name": "X"}).status_code == 403
    old = make()
    db.patch("shares", old["id"], expires_at=db.now() - timedelta(minutes=1))
    assert view(old["token"]) == 404 == view("x" * 43)
    assert client.post(f"{P}/shared/decision", json={"token": old["token"], "status": "approved", "name": "X"}).status_code == 404
    assert client.delete(f"{P}/shares/{ro['id']}", headers=OTHER).json() == {"deleted": False} and view(ro["token"]) == 200
    assert client.delete(f"{P}/shares/{ro['id']}", headers=ME).json() == {"deleted": True} and view(ro["token"]) == 404
    assert client.post(f"{P}/uploads/{uid}/shares", headers=OTHER, json={}).status_code == 404
    last = make()
    client.delete(f"{P}/uploads/{uid}", headers=OTHER)
    assert view(last["token"]) == 200
    client.delete(f"{P}/uploads/{uid}", headers=ME)
    assert view(last["token"]) == 404


def test_people_see_ad_names_and_clients_get_plain_words():
    head = CSV.splitlines()[0]
    csv = (head + ",channel,ad_name\nGift_Pro_3,California,Meta,1200,80,4,80,900,2026-01-02,2026-01-10,2026-01-30,Feed,\n"
           "deal,Texas,Meta,1000,90,14,90,900,2026-01-02,2026-01-10,2026-01-30,Reels,Deal – save 20%\n")
    res = client.post(f"{P}/uploads/preview", json={"name": "x", "brief": BRIEF, "csv": csv}).json()
    assert res["evaluation"]["verdict"] == "PASS" and res["plan"]["allocations_json"][0]["ad_variant_id"] == "Gift_Pro_3"
    assert {k: a["ad_name"] for k, a in res["ads"].items()} == {"Gift_Pro_3": "Gift Pro 3", "deal": "Deal – save 20%"}
    assert "Fund Gift Pro 3 in California" in res["plan"]["rationale"] and "Deal – save 20%" in res["plan"]["rationale"]
    assert not any("Gift_Pro_3" in r["detail"] for r in res["plan"]["evidence_refs_json"])
    uid = client.post(f"{P}/uploads", headers=ME, json={"name": "x", "brief": BRIEF, "csv": csv}).json()["id"]
    tok = client.post(f"{P}/uploads/{uid}/shares", headers=ME, json={}).json()["token"]
    plan = client.post(f"{P}/shared/view", json={"token": tok}).json()["plan"]
    assert (plan["lines"][0]["ad_name"], plan["lines"][0]["placement"]) == ("Gift Pro 3", "Feed") and "rationale" not in plan
    assert plan["summary"] == [
        "We recommend putting $900 into Gift Pro 3 in California.",
        "So far it has brought in 80 fulfilled orders at $15 each, with a return rate of 5.0%. The agreed limit is at or below 8%.",
        "We left out Deal – save 20% in Texas because its return rate is 15.6%, outside the limit.",
        "$1,100 is held back, because nothing else has enough evidence or room to spend it well.",
        "We'll check the return rate again before suggesting a bigger budget."]


def test_client_summary_when_nothing_is_funded():
    csv = CSV.splitlines()[0] + "\ndeal,Texas,Meta,1000,90,14,90,900,2026-01-02,2026-01-10,2026-01-30\n"
    uid = client.post(f"{P}/uploads", headers=ME, json={"name": "x", "brief": BRIEF, "csv": csv}).json()["id"]
    tok = client.post(f"{P}/uploads/{uid}/shares", headers=ME, json={}).json()["token"]
    said = client.post(f"{P}/shared/view", json={"token": tok}).json()["plan"]["summary"]
    assert said[0].startswith("We recommend not spending") and len(said) == 2
