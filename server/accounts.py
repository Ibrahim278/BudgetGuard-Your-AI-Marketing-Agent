"""Routes that need a signed-in user: reviews, comments, history, uploads, alerts, connectors."""

import hashlib
import os
import secrets
from datetime import date, timedelta
from typing import Any, Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field

from . import alerts as al
from . import columns as cols
from . import connectors as cx
from . import db
from . import export as ex
from . import track
from . import uploads as up
from .auth import accounts_enabled, supabase_url
from .workspaces import current_member


UPLOAD = "upload:"


def make_router(plan_request: Callable[[dict, dict | None], dict], portfolio: Callable[[], dict],
                plan_upload: Callable[[dict, list[dict], dict], dict]) -> APIRouter:
    r = APIRouter(prefix="/api/py")

    @r.get("/me")
    def me(user: dict = Depends(current_member)) -> dict:
        return {"user": {k: user[k] for k in ("id", "email")},
                "workspace": {"id": user["workspace_id"], "name": user["workspace"], "role": user["role"]}}

    @r.get("/features")
    def features() -> dict:
        return {"accounts": accounts_enabled(), "auth_provider": "supabase" if supabase_url() else ("dev" if accounts_enabled() else None),
                "connectors": cx.connectors_enabled(), "database": "postgres" if db.database_url().startswith("postgresql") else "sqlite"}

    # -- reviews and comments ----------------------------------------------
    class ReviewIn(BaseModel):
        case_id: str
        status: str = Field(pattern="^(approved|rejected|changes_requested)$")
        comment: str | None = Field(None, max_length=4000)
        scenario: dict = Field(default_factory=dict)

    def _snapshot(res: dict, campaign_id: str) -> dict:
        return {"campaign_id": campaign_id, "brand": (res.get("client") or {}).get("brand"),
                "allocations": res["plan"]["allocations_json"], "unallocated_usd": res["plan"]["unallocated_budget_usd"],
                "verdict": res["evaluation"]["verdict"], "budget_usd": res["request"]["budget_usd"],
                "secondary_limit_pct": res["request"]["secondary_limit_pct"], "as_of": res["request"]["as_of"],
                # what the plan expected, for comparing with what really happened
                "secondary_metric": res["request"]["secondary_metric"], "secondary_operator": res["request"]["secondary_operator"],
                "success_event": res["request"]["success_event"], "settle_days": (res.get("settling") or {}).get("days"),
                "lines": track.plan_lines(res)}

    def _replan(case_id: str, scenario: dict, workspace_id: str) -> tuple[dict, str]:
        """Plan a demo request or a saved upload ("upload:<id>") with a review's scenario."""
        if case_id.startswith(UPLOAD):
            u = db.get("uploads", case_id[len(UPLOAD):], workspace_id=workspace_id)
            if not u:
                raise HTTPException(404, "upload not found")
            over = {k: v for k, v in scenario.items() if k in ("budget_usd", "secondary_limit_pct", "evidence_guard") and v is not None}
            return plan_upload(u["brief"], u["rows"], over), case_id
        res = plan_request({"case_id": case_id, **{k: v for k, v in scenario.items() if k in ("budget_usd", "secondary_limit_pct", "as_of", "evidence_guard") and v is not None}}, None)
        return res, res["request"]["campaign_id"]

    @r.post("/reviews")
    def add_review(body: ReviewIn, user: dict = Depends(current_member)) -> dict:
        res, campaign = _replan(body.case_id, body.scenario, user["workspace_id"])
        return db.add("reviews", user, case_id=body.case_id, status=body.status, comment=body.comment, scenario=body.scenario,
                      snapshot=_snapshot(res, campaign))

    @r.get("/reviews")
    def list_reviews(case_id: str | None = None, mine: bool = False, user: dict = Depends(current_member)) -> list[dict]:
        where = {"case_id": case_id} if case_id else {}
        return db.list_rows("reviews", workspace_id=user["workspace_id"], user_id=user["id"] if mine else None, **where)

    class CommentIn(BaseModel):
        case_id: str
        body: str = Field(min_length=1, max_length=4000)

    @r.post("/comments")
    def add_comment(body: CommentIn, user: dict = Depends(current_member)) -> dict:
        return db.add("comments", user, case_id=body.case_id, body=body.body)

    @r.get("/comments")
    def list_comments(case_id: str, user: dict = Depends(current_member)) -> list[dict]:
        return db.list_rows("comments", workspace_id=user["workspace_id"], case_id=case_id)

    # -- uploads ---------------------------------------------------------------
    class UploadIn(BaseModel):
        name: str = Field(min_length=1, max_length=200)
        brief: dict
        csv: str = Field(min_length=10, max_length=2_000_000)

    @r.get("/uploads/template")
    def template() -> dict:
        return {"csv": up.TEMPLATE, "required": up.REQUIRED, "optional": up.OPTIONAL}

    class ColumnsIn(BaseModel):
        csv: str = Field(min_length=3, max_length=5_000_000)

    class ConvertIn(ColumnsIn):
        mapping: dict[str, str | None]
        constants: dict[str, str | None] = Field(default_factory=dict)
        date_order: str = Field("", pattern="^(mdy|dmy|ambiguous|)$")

    class ReturnsIn(BaseModel):
        csv: str = Field(min_length=10, max_length=2_000_000)        # results already in the upload format
        returns_csv: str = Field(min_length=3, max_length=5_000_000)
        counted_on: date

    def _or_422(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except up.UploadError as e:
            raise HTTPException(422, str(e)) from e

    # These read a file and answer; nothing is stored, so no sign-in is needed.
    @r.post("/uploads/columns")
    def match_columns(body: ColumnsIn) -> dict:
        return _or_422(lambda: cols.inspect(body.csv))

    @r.post("/uploads/convert")
    def convert_columns(body: ConvertIn) -> dict:
        return _or_422(lambda: cols.convert(body.csv, {k: v for k, v in body.mapping.items() if v},
                                            {k: v for k, v in body.constants.items() if v}, body.date_order))

    @r.post("/uploads/returns")
    def add_returns(body: ReturnsIn) -> dict:
        return _or_422(lambda: cols.add_returns(up.parse_csv(body.csv), body.returns_csv, body.counted_on.isoformat()))

    @r.post("/uploads/preview")
    def preview(body: UploadIn) -> dict:
        """Plan uploaded data without saving it (no sign-in needed)."""
        try:
            brief, rows = up.validate_brief(body.brief), up.parse_csv(body.csv)
        except up.UploadError as e:
            raise HTTPException(422, str(e)) from e
        return plan_upload(brief, rows, {})

    @r.post("/uploads")
    def save_upload(body: UploadIn, user: dict = Depends(current_member)) -> dict:
        try:
            brief, rows = up.validate_brief(body.brief), up.parse_csv(body.csv)
        except up.UploadError as e:
            raise HTTPException(422, str(e)) from e
        return db.add("uploads", user, name=body.name, brief=brief, rows=rows, source="csv")

    @r.get("/uploads")
    def my_uploads(user: dict = Depends(current_member)) -> list[dict]:
        return [{k: v for k, v in u.items() if k != "rows"} | {"row_count": len(u["rows"])} for u in db.list_rows("uploads", workspace_id=user["workspace_id"])]

    class UploadPlanIn(BaseModel):
        budget_usd: float | None = Field(None, ge=0)
        secondary_limit_pct: float | None = Field(None, ge=0, le=100)
        evidence_guard: bool = True

    @r.post("/uploads/{upload_id}/plan")
    def plan_saved(upload_id: str, body: UploadPlanIn, user: dict = Depends(current_member)) -> dict:
        u = db.get("uploads", upload_id, workspace_id=user["workspace_id"])
        if not u:
            raise HTTPException(404, "upload not found")
        return plan_upload(u["brief"], u["rows"], body.model_dump(exclude_none=True)) | {"upload": {k: u[k] for k in ("id", "name", "source", "created_at")}}

    @r.post("/uploads/{upload_id}/export/{fmt}")
    def export_saved(upload_id: str, fmt: str, body: UploadPlanIn, user: dict = Depends(current_member)) -> Response:
        res = plan_saved(upload_id, body, user)
        approved = next((v for v in db.list_rows("reviews", workspace_id=user["workspace_id"], case_id=UPLOAD + upload_id)
                         if v["status"] == "approved"), None)
        note = f"approved by {approved['user_email']} on {str(approved['created_at'])[:10]}" if approved else None
        return ex.response(res, fmt, note)

    @r.delete("/uploads/{upload_id}")
    def delete_upload(upload_id: str, user: dict = Depends(current_member)) -> dict:
        db.delete_case(UPLOAD + upload_id, user["workspace_id"])
        return {"deleted": db.delete("uploads", upload_id, workspace_id=user["workspace_id"])}

    # -- plan vs. actual -----------------------------------------------------------
    def _approved(case_id: str, ws: str) -> list[dict]:
        return [v for v in db.list_rows("reviews", workspace_id=ws, case_id=case_id, limit=1000) if v["status"] == "approved"]

    def _own_upload(upload_id: str, user: dict) -> dict:
        u = db.get("uploads", upload_id, workspace_id=user["workspace_id"])
        if not u:
            raise HTTPException(404, "upload not found")
        return u

    class ActualLine(BaseModel):
        line: int = Field(ge=0)
        spend_usd: float = Field(ge=0, le=1e9, allow_inf_nan=False)
        outcomes: int = Field(ge=0, le=10**9)
        guardrail_numerator: int | None = Field(None, ge=0, le=10**9)
        guardrail_denominator: int | None = Field(None, ge=0, le=10**9)

    class ActualsIn(BaseModel):
        review_id: str
        delivered_from: date
        delivered_to: date
        counted_on: date
        lines: list[ActualLine] = Field(min_length=1, max_length=500)

    @r.get("/uploads/{upload_id}/results")
    def get_results(upload_id: str, user: dict = Depends(current_member)) -> dict:
        """Approved plans for this upload that can be scored, each with its latest real results."""
        _own_upload(upload_id, user)
        case_id = UPLOAD + upload_id
        latest: dict[str, dict] = {}
        for x in db.list_rows("results", workspace_id=user["workspace_id"], case_id=case_id, limit=1000):
            latest.setdefault(x["review_id"], x)
        out, older = [], 0
        for v in _approved(case_id, user["workspace_id"]):
            snap = v["snapshot"] or {}
            if "lines" not in snap:            # approved before expectations were saved
                older += 1
                continue
            if not snap["lines"]:
                continue
            res = latest.get(v["id"])
            out.append({"review_id": v["id"], "approved_by": v["user_email"], "approved_at": v["created_at"], "snapshot": snap,
                        "result": res and {k: res[k] for k in ("delivered_from", "delivered_to", "counted_on", "lines", "created_at", "user_email")},
                        "report": track.compare(snap, res) if res else None})
        return {"plans": out, "approved_before_tracking": older}

    @r.post("/uploads/{upload_id}/results")
    def save_results(upload_id: str, body: ActualsIn, user: dict = Depends(current_member)) -> dict:
        _own_upload(upload_id, user)
        case_id = UPLOAD + upload_id
        v = next((v for v in _approved(case_id, user["workspace_id"]) if v["id"] == body.review_id), None)
        if not v or not (v["snapshot"] or {}).get("lines"):
            raise HTTPException(404, "approved plan not found")
        snap = v["snapshot"]
        if not body.delivered_from <= body.delivered_to <= body.counted_on:
            raise HTTPException(422, "Dates should run in order: first day, last day, then the day you counted")
        if body.counted_on > date.today() + timedelta(days=1):       # a day of slack for time zones
            raise HTTPException(422, "The day you counted can't be in the future")
        if body.delivered_from.isoformat() < snap["as_of"]:
            raise HTTPException(422, f"These results start before the plan's evidence ended on {snap['as_of']}. Enter only what ran after it.")
        seen = [x.line for x in body.lines]
        if len(set(seen)) != len(seen) or max(seen) >= len(snap["lines"]):
            raise HTTPException(422, "Enter each funded ad once")
        for x in body.lines:
            name = snap["lines"][x.line]["ad_id"]
            if (x.guardrail_numerator is None) != (x.guardrail_denominator is None):
                raise HTTPException(422, f"{name}: the guardrail needs both numbers")
            if (x.guardrail_numerator or 0) > (x.guardrail_denominator or 0):
                raise HTTPException(422, f"{name}: the guardrail count is larger than the total it comes from")
            if x.outcomes and not x.spend_usd:
                raise HTTPException(422, f"{name}: enter what was spent to get those outcomes")
        if not any(x.spend_usd for x in body.lines):
            raise HTTPException(422, "Enter spend for at least one ad")
        row = db.add("results", user, case_id=case_id, review_id=v["id"], delivered_from=body.delivered_from.isoformat(),
                     delivered_to=body.delivered_to.isoformat(), counted_on=body.counted_on.isoformat(), lines=[x.model_dump() for x in body.lines])
        return {"report": track.compare(snap, row)}

    @r.get("/track-record")
    def track_record(user: dict = Depends(current_member)) -> dict:
        """Every approved plan in this workspace that has real results, scored the same way."""
        ws = user["workspace_id"]
        approved = {v["id"]: v for v in db.list_rows("reviews", workspace_id=ws, status="approved", limit=2000)}
        items, seen = [], set()
        for x in db.list_rows("results", workspace_id=ws, limit=2000):     # newest first: later counts replace earlier ones
            v = approved.get(x["review_id"])
            if x["review_id"] in seen or not v:
                continue
            seen.add(x["review_id"])
            rep = track.compare(v["snapshot"], x)
            items.append({"case_id": x["case_id"], "brand": v["snapshot"].get("brand"), "success_event": v["snapshot"].get("success_event"),
                          "approved_at": v["created_at"], "delivered_from": x["delivered_from"], "delivered_to": x["delivered_to"],
                          **{k: rep[k] for k in ("spend_usd", "outcomes", "expected_outcomes", "verdict", "guardrail_kept", "guardrail_judged")}})
        return {"items": items, "plans": len(items), "spend_usd": round(sum(i["spend_usd"] for i in items), 2),
                "verdicts": {k: sum(1 for i in items if i["verdict"] == k) for k in ("better", "in_line", "worse", "unknown")},
                "guardrail_kept": sum(i["guardrail_kept"] for i in items), "guardrail_judged": sum(i["guardrail_judged"] for i in items)}

    # -- client links --------------------------------------------------------------
    class ShareIn(UploadPlanIn):
        days: int = Field(30, ge=1, le=90)
        can_decide: bool = True

    def _public(row: dict) -> dict:
        return {k: row[k] for k in ("id", "created_at", "expires_at", "decided_at", "decision", "user_email")} | {"can_decide": row["can_decide"] == "y"}

    @r.post("/uploads/{upload_id}/shares")
    def share(upload_id: str, body: ShareIn, user: dict = Depends(current_member)) -> dict:
        """Freeze the plan as it is now and return a private link's token, once. Only its hash is stored."""
        u = _own_upload(upload_id, user)
        scenario = body.model_dump(include={"budget_usd", "secondary_limit_pct", "evidence_guard"}, exclude_none=True)
        res = plan_upload(u["brief"], u["rows"], scenario)
        if res["evaluation"]["verdict"] == "FAIL":
            raise HTTPException(409, "This plan fails the evaluator's checks. Fix that before sharing it with a client.")
        snap = _snapshot(res, UPLOAD + upload_id)
        view = {**{k: snap[k] for k in ("brand", "budget_usd", "unallocated_usd", "as_of", "secondary_metric", "secondary_operator",
                                        "secondary_limit_pct", "success_event", "lines", "settle_days")},
                "goal": u["brief"].get("goal"), "summary": track.client_summary(res, snap["lines"]), "expected_outcomes": res["expected"]["expected_outcomes"],
                "waiting": [{k: w[k] for k in ("ad_id", "ad_name", "market", "mode", "ready_on")} for w in (res.get("settling") or {}).get("waiting", [])]}
        token = secrets.token_urlsafe(32)
        row = db.add("shares", user, case_id=UPLOAD + upload_id, token_hash=hashlib.sha256(token.encode()).hexdigest(), scenario=scenario,
                     snapshot=snap, view=view, can_decide="y" if body.can_decide else "n", expires_at=db.now() + timedelta(days=body.days))
        return {**_public(row), "token": token}

    @r.get("/uploads/{upload_id}/shares")
    def list_shares(upload_id: str, user: dict = Depends(current_member)) -> list[dict]:
        _own_upload(upload_id, user)
        return [_public(s) for s in db.list_rows("shares", workspace_id=user["workspace_id"], case_id=UPLOAD + upload_id)]

    @r.delete("/shares/{share_id}")
    def revoke_share(share_id: str, user: dict = Depends(current_member)) -> dict:
        return {"deleted": db.delete("shares", share_id, workspace_id=user["workspace_id"])}

    # The token comes in the body, and after # in the web link, so it stays out of server logs.
    class TokenIn(BaseModel):
        token: str = Field(min_length=20, max_length=100)

    class DecisionIn(TokenIn):
        status: str = Field(pattern="^(approved|changes_requested)$")
        name: str = Field(min_length=1, max_length=80)
        comment: str | None = Field(None, max_length=4000)

    def _open(token: str) -> dict:
        s = db.find_share(hashlib.sha256(token.encode()).hexdigest())
        if not s:
            raise HTTPException(404, "This link has expired or was switched off. Ask for a new one.")
        return s

    def _client_view(s: dict) -> dict:
        return {"plan": s["view"], "can_decide": s["can_decide"] == "y", "expires_at": s["expires_at"], "decision": s["decision"], "decided_at": s["decided_at"]}

    @r.post("/shared/view")
    def shared_view(body: TokenIn, response: Response) -> dict:
        response.headers["Cache-Control"] = "no-store"
        return _client_view(_open(body.token))

    @r.post("/shared/decision")
    def shared_decision(body: DecisionIn, response: Response) -> dict:
        response.headers["Cache-Control"] = "no-store"
        s, name = _open(body.token), " ".join(body.name.split())
        if s["can_decide"] != "y":
            raise HTTPException(403, "This link is for viewing only")
        if not name:
            raise HTTPException(422, "Enter your name")
        if not db.decide_share(s["token_hash"], {"status": body.status, "name": name, "comment": (body.comment or "").strip() or None}):
            raise HTTPException(409, "A decision was already recorded for this plan")
        return _client_view(_open(body.token))

    # -- alerts ------------------------------------------------------------------
    class AlertIn(BaseModel):
        campaign_id: str
        kind: str = Field(pattern="^(cushion_below|held_back_above|pending_results|plan_changed)$")
        threshold: float | None = None
        webhook_url: str | None = Field(None, pattern=r"^https://")

    def _rows_by_client() -> dict[str, dict]:
        return {row["campaign_id"]: row for row in portfolio()["clients"]}

    def _plan_changed(rule: dict) -> tuple[bool, str]:
        """Compare the latest approved plan for this upload with a plan on its current data."""
        ws = rule.get("workspace_id")
        approved = [v for v in db.list_rows("reviews", workspace_id=ws, case_id=rule["campaign_id"]) if v["status"] == "approved"]
        if not approved:
            return False, "No approved plan yet. Approve one on the upload's page to watch it."
        last = approved[0]
        try:
            res, _ = _replan(last["case_id"], last.get("scenario") or {}, ws)
        except HTTPException:
            return False, "The upload behind this alert was deleted."
        diff = al.plan_diff(last["snapshot"] or {}, {"allocations": res["plan"]["allocations_json"],
                                                      "unallocated_usd": res["plan"]["unallocated_budget_usd"]})
        brand = (last["snapshot"] or {}).get("brand") or "Upload"
        when = str(last["created_at"])[:10]
        if not diff:
            return False, f"{brand}: the plan approved on {when} still matches the latest results."
        more = " ..." if len(diff) > 6 else ""
        return True, f"{brand}: new results change the plan approved on {when}: " + "; ".join(diff[:6]) + more

    def _evaluate(rule: dict, rows: dict) -> tuple[bool, str]:
        if rule["kind"] == "plan_changed":
            return _plan_changed(rule)
        row = rows.get(rule["campaign_id"])
        return al.evaluate(rule, row) if row else (False, "client not found")

    @r.post("/alerts")
    def add_alert(body: AlertIn, user: dict = Depends(current_member)) -> dict:
        if body.kind == "plan_changed":
            cid = body.campaign_id
            if not (cid.startswith(UPLOAD) and db.get("uploads", cid[len(UPLOAD):], workspace_id=user["workspace_id"])):
                raise HTTPException(422, "Plan-change alerts watch your own data: pick a saved upload or synced account")
        elif body.campaign_id not in _rows_by_client():
            raise HTTPException(404, "unknown client")
        return db.add("alert_rules", user, **body.model_dump())

    @r.get("/alerts")
    def my_alerts(user: dict = Depends(current_member)) -> list[dict]:
        rows = _rows_by_client()
        out = []
        for rule in db.list_rows("alert_rules", workspace_id=user["workspace_id"]):
            firing, msg = _evaluate(rule, rows)
            out.append({**rule, "firing": firing, "message": msg, "label": al.KINDS[rule["kind"]].format(t=rule.get("threshold") or 0)})
        return out

    @r.delete("/alerts/{rule_id}")
    def delete_alert(rule_id: str, user: dict = Depends(current_member)) -> dict:
        return {"deleted": db.delete("alert_rules", rule_id, workspace_id=user["workspace_id"])}

    @r.get("/cron/alerts")
    def cron_alerts(authorization: str | None = Header(None)) -> dict:
        """Vercel Cron: evaluate every rule and post newly firing ones to their webhook."""
        secret = os.environ.get("CRON_SECRET")
        if not secret or authorization != f"Bearer {secret}":
            raise HTTPException(401, "cron secret required")
        rows = _rows_by_client()
        sent = fired = 0
        for rule in db.list_rows("alert_rules", limit=10_000):
            if rule["kind"] != "plan_changed" and rule["campaign_id"] not in rows:
                continue
            firing, msg = _evaluate(rule, rows)
            was = (rule.get("last_state") or {}).get("firing")
            if firing:
                fired += 1
            if firing and not was and rule.get("webhook_url"):
                sent += al.notify(rule["webhook_url"], f"BudgetGuard alert · {msg}")
            db.patch("alert_rules", rule["id"], last_state={"firing": firing, "message": msg},
                     **({"last_fired_at": db.now()} if firing and not was else {}))
        return {"firing": fired, "notified": sent}

    # -- ad platform connectors ------------------------------------------------------
    class ConnectionIn(BaseModel):
        platform: str = Field(pattern="^(meta|google_ads|simulated)$")
        account_id: str = Field(min_length=3, max_length=64)
        credentials: dict
        settings: dict = Field(default_factory=dict)

    @r.post("/connections")
    def add_connection(body: ConnectionIn, user: dict = Depends(current_member)) -> dict:
        missing = cx.missing_credentials(body.platform, body.credentials)
        if missing:
            raise HTTPException(422, f"missing credentials: {', '.join(missing)}")
        try:
            # the simulated feed has no secrets, so it works without SPENDGUARD_SECRET_KEY
            sealed = "" if body.platform == "simulated" else cx.seal(body.credentials)
        except cx.ConnectorError as e:
            raise HTTPException(503, str(e)) from e
        return db.add("connections", user, platform=body.platform, account_id=body.account_id, secret=sealed, settings=body.settings)

    @r.get("/connections")
    def my_connections(user: dict = Depends(current_member)) -> list[dict]:
        return db.list_rows("connections", workspace_id=user["workspace_id"])

    @r.delete("/connections/{conn_id}")
    def delete_connection(conn_id: str, user: dict = Depends(current_member)) -> dict:
        return {"deleted": db.delete("connections", conn_id, workspace_id=user["workspace_id"])}

    class SyncIn(BaseModel):
        since: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
        until: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
        brief: dict | None = None
        outcome_action: str | None = None
        upload_id: str | None = None          # refresh this saved upload instead of making a new one
        settle_days: int | None = Field(None, ge=0, le=90)

    @r.post("/connections/{conn_id}/sync")
    def sync(conn_id: str, body: SyncIn, user: dict = Depends(current_member)) -> dict:
        """Pull results for a date range and save them as an upload, ready to plan."""
        c = db.get("connections", conn_id, workspace_id=user["workspace_id"], with_secret=True)
        if not c:
            raise HTTPException(404, "connection not found")
        target = None
        if body.upload_id:
            target = db.get("uploads", body.upload_id, workspace_id=user["workspace_id"])
            if not target:
                raise HTTPException(404, "upload not found")
        # one settling period for both: which days to read, and how long returns get to arrive
        base = body.brief or (target or {}).get("brief") or {}
        settle = next((int(v) for v in (body.settle_days, (c.get("settings") or {}).get("settle_days"), base.get("settle_days"))
                       if v is not None), up.SETTLE_DAYS)
        today = date.today().isoformat()
        until = cx.settled_until(body.until, settle)
        if until < body.since:
            raise HTTPException(422, f"Every day in that range is still settling; the last settled day is {until}")
        try:
            brief = up.validate_brief({**base, "as_of": today, "settle_days": settle})
            settings: dict[str, Any] = {**(c.get("settings") or {}), "account_id": c["account_id"], "since": body.since, "until": until, "read_on": today}
            if body.outcome_action:
                settings["outcome_action"] = body.outcome_action
            rows = cx.FETCHERS[c["platform"]](cx.unseal(c["secret"]) if c["secret"] else {}, settings)
        except up.UploadError as e:
            raise HTTPException(422, str(e)) from e
        except cx.ConnectorError as e:
            raise HTTPException(502, str(e)) from e
        if not rows:
            raise HTTPException(422, "the platform returned no ad results for that date range")
        db.patch("connections", conn_id, last_sync_at=db.now())
        info = {"settled_until": until, "skipped_settling_days": body.until != until}
        if target:
            old_day = str((target.get("brief") or {}).get("as_of") or "")
            rows = cx.merge_protected(target["rows"], rows, old_day if "" < old_day < "2100" else str(target["created_at"])[:10])
            db.patch("uploads", target["id"], rows=rows, brief=brief)
            return {**{k: v for k, v in target.items() if k != "rows"}, "brief": brief, "row_count": len(rows), **info}
        name = f"{c['platform']} {c['account_id']} {body.since}..{until}"
        return {**db.add("uploads", user, name=name, brief=brief, rows=rows, source=c["platform"]), **info}

    # -- review queue -------------------------------------------------------------
    @r.get("/review-queue")
    def review_queue(user: dict = Depends(current_member)) -> dict:
        """Every client's latest plan and saved upload, with this workspace's latest decision on each."""
        latest: dict[str, dict] = {}
        for v in db.list_rows("reviews", workspace_id=user["workspace_id"], limit=2000):
            latest.setdefault(v["case_id"], v)

        def decision(case_id: str) -> dict | None:
            v = latest.get(case_id)
            return {k: v[k] for k in ("status", "user_email", "created_at", "comment")} if v else None

        out = [{**row, "kind": "client", "review": decision(row["case_id"])} for row in portfolio()["clients"]]
        for u in db.list_rows("uploads", workspace_id=user["workspace_id"]):
            out.append({"kind": "upload", "upload_id": u["id"], "case_id": UPLOAD + u["id"], "brand": u["brief"].get("brand") or u["name"],
                        "name": u["name"], "source": u["source"], "budget_usd": u["brief"].get("budget_usd"),
                        "review": decision(UPLOAD + u["id"])})
        return {"items": out, "awaiting": sum(1 for i in out if not i["review"])}

    return r
