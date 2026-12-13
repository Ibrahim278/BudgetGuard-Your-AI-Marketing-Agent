"""Routes that need a signed-in user: reviews, comments, history, uploads, alerts, connectors."""

import os
from datetime import date
from typing import Any, Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field

from . import alerts as al
from . import connectors as cx
from . import db
from . import export as ex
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
                "secondary_limit_pct": res["request"]["secondary_limit_pct"], "as_of": res["request"]["as_of"]}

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
        return {"deleted": db.delete("uploads", upload_id, workspace_id=user["workspace_id"])}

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
