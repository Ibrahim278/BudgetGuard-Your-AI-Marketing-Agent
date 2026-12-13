"""Routes that need a signed-in user: reviews, comments, history, uploads, alerts, connectors."""

import os
from typing import Any, Callable

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import alerts as al
from . import connectors as cx
from . import db
from . import uploads as up
from .auth import accounts_enabled, current_user, supabase_url


def make_router(plan_request: Callable[[dict, dict | None], dict], portfolio: Callable[[], dict],
                plan_upload: Callable[[dict, list[dict], dict], dict]) -> APIRouter:
    r = APIRouter(prefix="/api/py")

    @r.get("/me")
    def me(user: dict = Depends(current_user)) -> dict:
        return {"user": user}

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

    @r.post("/reviews")
    def add_review(body: ReviewIn, user: dict = Depends(current_user)) -> dict:
        res = plan_request({"case_id": body.case_id, **{k: v for k, v in body.scenario.items() if k in ("budget_usd", "secondary_limit_pct", "as_of")}}, None)
        snap = {"allocations": res["plan"]["allocations_json"], "unallocated_usd": res["plan"]["unallocated_budget_usd"],
                "verdict": res["evaluation"]["verdict"], "budget_usd": res["request"]["budget_usd"],
                "secondary_limit_pct": res["request"]["secondary_limit_pct"], "as_of": res["request"]["as_of"]}
        return db.add("reviews", user, case_id=body.case_id, status=body.status, comment=body.comment, scenario=body.scenario, snapshot=snap)

    @r.get("/reviews")
    def list_reviews(case_id: str | None = None, mine: bool = False, user: dict = Depends(current_user)) -> list[dict]:
        where = {"case_id": case_id} if case_id else {}
        return db.list_rows("reviews", user_id=user["id"] if mine or not case_id else None, **where)

    class CommentIn(BaseModel):
        case_id: str
        body: str = Field(min_length=1, max_length=4000)

    @r.post("/comments")
    def add_comment(body: CommentIn, user: dict = Depends(current_user)) -> dict:
        return db.add("comments", user, case_id=body.case_id, body=body.body)

    @r.get("/comments")
    def list_comments(case_id: str, user: dict = Depends(current_user)) -> list[dict]:
        return db.list_rows("comments", case_id=case_id)

    # -- uploads ---------------------------------------------------------------
    class UploadIn(BaseModel):
        name: str = Field(min_length=1, max_length=200)
        brief: dict
        csv: str = Field(min_length=10, max_length=2_000_000)

    @r.get("/uploads/template")
    def template() -> dict:
        return {"csv": up.TEMPLATE, "required": up.REQUIRED, "optional": up.OPTIONAL}

    @r.post("/uploads/preview")
    def preview(body: UploadIn) -> dict:
        """Plan uploaded data without saving it (no sign-in needed)."""
        try:
            brief, rows = up.validate_brief(body.brief), up.parse_csv(body.csv)
        except up.UploadError as e:
            raise HTTPException(422, str(e)) from e
        return plan_upload(brief, rows, {})

    @r.post("/uploads")
    def save_upload(body: UploadIn, user: dict = Depends(current_user)) -> dict:
        try:
            brief, rows = up.validate_brief(body.brief), up.parse_csv(body.csv)
        except up.UploadError as e:
            raise HTTPException(422, str(e)) from e
        return db.add("uploads", user, name=body.name, brief=brief, rows=rows, source="csv")

    @r.get("/uploads")
    def my_uploads(user: dict = Depends(current_user)) -> list[dict]:
        return [{k: v for k, v in u.items() if k != "rows"} | {"row_count": len(u["rows"])} for u in db.list_rows("uploads", user_id=user["id"])]

    class UploadPlanIn(BaseModel):
        budget_usd: float | None = Field(None, ge=0)
        secondary_limit_pct: float | None = Field(None, ge=0, le=100)

    @r.post("/uploads/{upload_id}/plan")
    def plan_saved(upload_id: str, body: UploadPlanIn, user: dict = Depends(current_user)) -> dict:
        u = db.get("uploads", upload_id, user_id=user["id"])
        if not u:
            raise HTTPException(404, "upload not found")
        return plan_upload(u["brief"], u["rows"], body.model_dump(exclude_none=True)) | {"upload": {k: u[k] for k in ("id", "name", "source", "created_at")}}

    @r.delete("/uploads/{upload_id}")
    def delete_upload(upload_id: str, user: dict = Depends(current_user)) -> dict:
        return {"deleted": db.delete("uploads", upload_id, user["id"])}

    # -- alerts ------------------------------------------------------------------
    class AlertIn(BaseModel):
        campaign_id: str
        kind: str = Field(pattern="^(cushion_below|held_back_above|pending_results)$")
        threshold: float | None = None
        webhook_url: str | None = Field(None, pattern=r"^https://")

    def _rows_by_client() -> dict[str, dict]:
        return {row["campaign_id"]: row for row in portfolio()["clients"]}

    @r.post("/alerts")
    def add_alert(body: AlertIn, user: dict = Depends(current_user)) -> dict:
        if body.campaign_id not in _rows_by_client():
            raise HTTPException(404, "unknown client")
        return db.add("alert_rules", user, **body.model_dump())

    @r.get("/alerts")
    def my_alerts(user: dict = Depends(current_user)) -> list[dict]:
        rows = _rows_by_client()
        out = []
        for rule in db.list_rows("alert_rules", user_id=user["id"]):
            row = rows.get(rule["campaign_id"])
            firing, msg = al.evaluate(rule, row) if row else (False, "client not found")
            out.append({**rule, "firing": firing, "message": msg, "label": al.KINDS[rule["kind"]].format(t=rule.get("threshold") or 0)})
        return out

    @r.delete("/alerts/{rule_id}")
    def delete_alert(rule_id: str, user: dict = Depends(current_user)) -> dict:
        return {"deleted": db.delete("alert_rules", rule_id, user["id"])}

    @r.get("/cron/alerts")
    def cron_alerts(authorization: str | None = Header(None)) -> dict:
        """Vercel Cron: evaluate every rule and post newly firing ones to their webhook."""
        secret = os.environ.get("CRON_SECRET")
        if not secret or authorization != f"Bearer {secret}":
            raise HTTPException(401, "cron secret required")
        rows = _rows_by_client()
        sent = fired = 0
        for rule in db.list_rows("alert_rules", limit=10_000):
            row = rows.get(rule["campaign_id"])
            if not row:
                continue
            firing, msg = al.evaluate(rule, row)
            was = (rule.get("last_state") or {}).get("firing")
            if firing:
                fired += 1
            if firing and not was and rule.get("webhook_url"):
                sent += al.notify(rule["webhook_url"], f"SpendGuard alert · {msg}")
            db.patch("alert_rules", rule["id"], last_state={"firing": firing, "message": msg},
                     **({"last_fired_at": db.now()} if firing and not was else {}))
        return {"firing": fired, "notified": sent}

    # -- ad platform connectors ------------------------------------------------------
    class ConnectionIn(BaseModel):
        platform: str = Field(pattern="^(meta|google_ads)$")
        account_id: str = Field(min_length=3, max_length=64)
        credentials: dict
        settings: dict = Field(default_factory=dict)

    @r.post("/connections")
    def add_connection(body: ConnectionIn, user: dict = Depends(current_user)) -> dict:
        missing = [k for k in cx.REQUIRED_CREDS[body.platform] if not body.credentials.get(k)]
        if missing:
            raise HTTPException(422, f"missing credentials: {', '.join(missing)}")
        try:
            sealed = cx.seal(body.credentials)
        except cx.ConnectorError as e:
            raise HTTPException(503, str(e)) from e
        return db.add("connections", user, platform=body.platform, account_id=body.account_id, secret=sealed, settings=body.settings)

    @r.get("/connections")
    def my_connections(user: dict = Depends(current_user)) -> list[dict]:
        return db.list_rows("connections", user_id=user["id"])

    @r.delete("/connections/{conn_id}")
    def delete_connection(conn_id: str, user: dict = Depends(current_user)) -> dict:
        return {"deleted": db.delete("connections", conn_id, user["id"])}

    class SyncIn(BaseModel):
        since: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
        until: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
        brief: dict
        outcome_action: str | None = None

    @r.post("/connections/{conn_id}/sync")
    def sync(conn_id: str, body: SyncIn, user: dict = Depends(current_user)) -> dict:
        """Pull results for a date range and save them as an upload, ready to plan."""
        c = db.get("connections", conn_id, user_id=user["id"], with_secret=True)
        if not c:
            raise HTTPException(404, "connection not found")
        try:
            brief = up.validate_brief({**body.brief, "as_of": body.until})
            settings: dict[str, Any] = {**(c.get("settings") or {}), "account_id": c["account_id"], "since": body.since, "until": body.until}
            if body.outcome_action:
                settings["outcome_action"] = body.outcome_action
            rows = cx.FETCHERS[c["platform"]](cx.unseal(c["secret"]), settings)
        except up.UploadError as e:
            raise HTTPException(422, str(e)) from e
        except cx.ConnectorError as e:
            raise HTTPException(502, str(e)) from e
        if not rows:
            raise HTTPException(422, "the platform returned no ad results for that date range")
        db.patch("connections", conn_id, last_sync_at=db.now())
        return db.add("uploads", user, name=f"{c['platform']} {c['account_id']} {body.since}..{body.until}", brief=brief, rows=rows, source=c["platform"])

    return r
