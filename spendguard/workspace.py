"""Workspace endpoints: accounts, own clients, scenarios, approvals, connections and alerts.

Every query is filtered by the signed-in user's organisation.
"""
from __future__ import annotations

import hmac
import os
import secrets
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import alerts, connectors
from .auth import (COOKIE, authenticate, clean_email, current_user, end_session, hash_password, lookup_user, owner, sha,
                   start_session)
from .clients import PREFIX, TEMPLATE, ClientSettings, ImportProblem, context_for, merge_rows, parse_csv
from .core import Context, apply_overrides, demo_context, solve
from .db import (Activity, Alert, ClientRecord, Connection, Invite, Org, Scenario, User, get_db, iso, now, session_scope)

router = APIRouter(prefix="/api/py")
MAX_CLIENTS = 50


# -- finding a client or request ----------------------------------------------
def resolve_case(item_id: str, request: Request, by_client: bool = False) -> Context:
    """Context holding a demo request/client, or one that belongs to the caller's workspace."""
    if not item_id.startswith(PREFIX):
        ctx = demo_context()
        if item_id not in (ctx.store.briefs if by_client else ctx.requests):
            raise HTTPException(404, "Not found.")
        return ctx
    number = item_id[len(PREFIX):]
    if not request.cookies.get(COOKIE):
        raise HTTPException(401, "Sign in to see this client.")
    with session_scope() as db:
        user = lookup_user(db, request)
        if not user:
            raise HTTPException(401, "Sign in to see this client.")
        rec = own_client(db, user, int(number)) if number.isascii() and number.isdigit() and len(number) < 10 else None
        if not rec:
            raise HTTPException(404, "Not found.")
        return context_for(rec)


def visible_client_ids(request: Request) -> list[str]:
    if not request.cookies.get(COOKIE):
        return []
    with session_scope() as db:
        user = lookup_user(db, request)
        if not user:
            return []
        return [f"{PREFIX}{i}" for i in db.scalars(select(ClientRecord.id).where(ClientRecord.org_id == user.org_id).order_by(ClientRecord.id))]


def own_client(db: Session, user: User, client_id: int, lock: bool = False) -> ClientRecord:
    q = select(ClientRecord).where(ClientRecord.id == client_id, ClientRecord.org_id == user.org_id)
    rec = db.scalar(q.with_for_update() if lock else q)
    if not rec:
        raise HTTPException(404, "Client not found.")
    return rec


# -- accounts -----------------------------------------------------------------
class SignUp(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str
    password: str = Field(min_length=10, max_length=200)
    workspace: str = Field("", max_length=120)
    invite: str | None = None


class SignIn(BaseModel):
    email: str
    password: str = Field(max_length=200)


def me_view(db: Session, user: User) -> dict:
    org = db.get(Org, user.org_id)
    unread = db.scalar(select(func.count()).select_from(Alert).where(Alert.org_id == user.org_id, Alert.read_at.is_(None)))
    return {"user": {"id": user.id, "name": user.name, "email": user.email, "role": user.role},
            "workspace": org.name if org else "", "unread_alerts": unread or 0}


@router.get("/me")
def me(request: Request) -> dict:
    """Who is signed in. Never errors for visitors."""
    if not request.cookies.get(COOKIE):
        return {"user": None}
    with session_scope() as db:
        user = lookup_user(db, request)
        return me_view(db, user) if user else {"user": None}


@router.post("/auth/signup")
def signup(body: SignUp, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    email = clean_email(body.email)
    if not body.name.strip():
        raise HTTPException(422, "Enter your name.")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "That email already has an account. Sign in instead.")
    if body.invite:
        # one statement, so two people can't use the same link
        used = db.execute(update(Invite).where(Invite.token_hash == sha(body.invite), Invite.used_at.is_(None),
                                               Invite.expires_at > now()).values(used_at=now()))
        if used.rowcount != 1:
            raise HTTPException(400, "This invite link has expired or was already used. Ask for a new one.")
        inv = db.get(Invite, sha(body.invite))
        org_id, role = inv.org_id, inv.role
    else:
        org = Org(name=body.workspace.strip() or f"{body.name.strip()}'s workspace")
        db.add(org)
        db.flush()
        org_id, role = org.id, "owner"
    user = User(org_id=org_id, email=email, name=body.name.strip(), password_hash=hash_password(body.password), role=role)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That email already has an account. Sign in instead.") from None
    start_session(db, user, request, response)
    return me_view(db, user)


@router.post("/auth/signin")
def signin(body: SignIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    user = authenticate(db, body.email, body.password)
    start_session(db, user, request, response)
    return me_view(db, user)


@router.post("/auth/signout")
def signout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    end_session(db, request, response)
    return {"user": None}


class InviteBody(BaseModel):
    role: Literal["member", "owner"] = "member"


@router.get("/team")
def team(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return [{"id": u.id, "name": u.name, "email": u.email, "role": u.role}
            for u in db.scalars(select(User).where(User.org_id == user.org_id).order_by(User.id))]


@router.post("/team/invite")
def invite(body: InviteBody, user: User = Depends(owner), db: Session = Depends(get_db)) -> dict:
    token = secrets.token_urlsafe(24)
    db.add(Invite(token_hash=sha(token), org_id=user.org_id, role=body.role, expires_at=now() + timedelta(days=7)))
    db.commit()
    return {"path": f"/signin#invite={token}", "expires_in_days": 7}


# -- own clients --------------------------------------------------------------
class ImportBody(BaseModel):
    csv: str
    replace: bool = False


def client_view(rec: ClientRecord) -> dict:
    return {"id": rec.id, "campaign_id": f"{PREFIX}{rec.id}", "settings": rec.settings, "row_count": len(rec.rows),
            "pending": sum(1 for r in rec.rows if "outcomes" not in r or "limit_numerator" not in r), "updated_at": iso(rec.updated_at)}


def store_rows(rec: ClientRecord, rows: list[dict]) -> None:
    rec.rows, rec.version, rec.updated_at = rows, rec.version + 1, now()


@router.get("/workspace/template.csv")
def template() -> Response:
    return Response(TEMPLATE, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="spendguard-template.csv"'})


@router.get("/workspace/clients")
def list_clients(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return [client_view(c) for c in db.scalars(select(ClientRecord).where(ClientRecord.org_id == user.org_id).order_by(ClientRecord.id))]


@router.post("/workspace/clients")
def create_client(body: ClientSettings, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if (db.scalar(select(func.count()).select_from(ClientRecord).where(ClientRecord.org_id == user.org_id)) or 0) >= MAX_CLIENTS:
        raise HTTPException(409, f"A workspace can hold {MAX_CLIENTS} clients.")
    rec = ClientRecord(org_id=user.org_id, settings=body.model_dump(mode="json"), rows=[])
    db.add(rec)
    db.commit()
    return client_view(rec)


@router.put("/workspace/clients/{client_id}")
def update_client(client_id: int, body: ClientSettings, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    rec = own_client(db, user, client_id, lock=True)
    rec.settings = body.model_dump(mode="json")
    rec.version, rec.updated_at = rec.version + 1, now()
    db.commit()
    return client_view(rec)


@router.delete("/workspace/clients/{client_id}")
def delete_client(client_id: int, user: User = Depends(owner), db: Session = Depends(get_db)) -> dict:
    rec = own_client(db, user, client_id)
    case_id = f"{PREFIX}{rec.id}"
    db.execute(delete(Connection).where(Connection.client_id == rec.id))
    for table in (Scenario, Alert):
        db.execute(delete(table).where(table.org_id == user.org_id, table.case_id == case_id))
    db.delete(rec)  # approvals and comments stay as a record
    db.commit()
    return {"deleted": case_id}


@router.post("/workspace/clients/{client_id}/import")
def import_rows(client_id: int, body: ImportBody, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    rec = own_client(db, user, client_id, lock=True)
    try:
        rows, counts, arrived = merge_rows(rec.rows, parse_csv(body.csv), body.replace)
    except ImportProblem as exc:
        raise HTTPException(422, {"problems": exc.problems[:20]}) from None
    store_rows(rec, rows)
    alerts.arrivals(db, user.org_id, rec, arrived)
    db.commit()
    alerts.check_org(db, user.org_id)
    db.commit()
    return {**client_view(rec), **counts, "results_arrived": len(arrived)}


# -- scenarios ----------------------------------------------------------------
class ScenarioValues(BaseModel):
    budget_usd: float | None = Field(None, ge=0, le=10_000_000, allow_inf_nan=False)
    secondary_limit_pct: float | None = Field(None, ge=0, le=100, allow_inf_nan=False)
    as_of: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ScenarioBody(BaseModel):
    case_id: str
    name: str = Field(min_length=1, max_length=80)
    overrides: ScenarioValues


def scenario_view(s: Scenario) -> dict:
    return {"id": s.id, "case_id": s.case_id, "name": s.name, "overrides": s.overrides, "created_at": iso(s.created_at)}


@router.get("/scenarios/{case_id}")
def list_scenarios(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return [scenario_view(s) for s in db.scalars(select(Scenario).where(Scenario.org_id == user.org_id, Scenario.case_id == case_id)
                                                 .order_by(Scenario.id))]


@router.post("/scenarios")
def save_scenario(body: ScenarioBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    resolve_case(body.case_id, request)
    count = db.scalar(select(func.count()).select_from(Scenario).where(Scenario.org_id == user.org_id, Scenario.case_id == body.case_id))
    if (count or 0) >= 20:
        raise HTTPException(409, "This request already has 20 saved scenarios. Delete one first.")
    s = Scenario(org_id=user.org_id, user_id=user.id, case_id=body.case_id, name=body.name.strip() or "Scenario",
                 overrides=body.overrides.model_dump(exclude_none=True))
    db.add(s)
    db.commit()
    return scenario_view(s)


@router.delete("/scenarios/{scenario_id}")
def delete_scenario(scenario_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    n = db.execute(delete(Scenario).where(Scenario.id == scenario_id, Scenario.org_id == user.org_id)).rowcount
    db.commit()
    if not n:
        raise HTTPException(404, "Scenario not found.")
    return {"deleted": scenario_id}


# -- approvals and history ----------------------------------------------------
class ActivityBody(BaseModel):
    case_id: str
    kind: Literal["approved", "rejected", "comment"]
    note: str = Field("", max_length=2000)
    overrides: ScenarioValues = ScenarioValues()
    seen_split: list[tuple[str, str, float]] | None = None  # ad, market, amount as shown to the approver


def activity_view(a: Activity) -> dict:
    return {"id": a.id, "case_id": a.case_id, "kind": a.kind, "note": a.note, "user_name": a.user_name, "overrides": a.overrides,
            "snapshot": a.snapshot, "created_at": iso(a.created_at)}


@router.get("/activity")
def activity(case_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    q = select(Activity).where(Activity.org_id == user.org_id).order_by(Activity.id.desc()).limit(200)
    return [activity_view(a) for a in db.scalars(q.where(Activity.case_id == case_id) if case_id else q)]


@router.post("/activity")
def add_activity(body: ActivityBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if body.kind != "comment" and user.role != "owner":
        raise HTTPException(403, "Only a workspace owner can approve or reject a plan.")
    if body.kind != "approved" and not body.note.strip():
        raise HTTPException(422, "Add a note." if body.kind == "comment" else "Say why you're rejecting this plan.")
    ctx = resolve_case(body.case_id, request)
    # the server plans again, so an approval records what the evidence supports and not what a page sent
    req, used = apply_overrides(ctx.requests[body.case_id], body.overrides.model_dump())
    snap = alerts.snapshot(solve(ctx, req))
    if body.kind == "approved" and body.seen_split is not None:
        planned = sorted((a["ad_id"], a["scope_id"], round(a["amount"], 2)) for a in snap["allocations"])
        if planned != sorted((a, s, round(x, 2)) for a, s, x in body.seen_split):
            raise HTTPException(409, "The plan changed while you were looking at it. Reload the page, then approve it.")
    a = Activity(org_id=user.org_id, user_id=user.id, user_name=user.name, case_id=body.case_id, kind=body.kind,
                 note=body.note.strip(), overrides=used, snapshot=snap)
    db.add(a)
    db.commit()
    return activity_view(a)


# -- ad platform connections --------------------------------------------------
class ConnectionBody(BaseModel):
    client_id: int
    provider: Literal["meta", "google", "simulated"]
    config: dict[str, Any] = {}
    secret: str = Field("", max_length=10_000)


def connection_view(c: Connection) -> dict:
    return {"id": c.id, "client_id": c.client_id, "provider": c.provider, "config": c.config, "last_sync_at": iso(c.last_sync_at),
            "last_result": c.last_result, "last_ok": bool(c.last_ok)}  # the credential is never sent back


def sync_connection(db: Session, conn: Connection) -> bool:
    """Fetch, store and record the outcome. Returns whether it worked."""
    try:
        secret = connectors.decrypt(conn.secret) if conn.secret else ""
        fetched = connectors.fetch(conn.provider, conn.config, secret)
        rec = db.scalar(select(ClientRecord).where(ClientRecord.id == conn.client_id).with_for_update())
        rows, counts = connectors.apply_sync(rec.rows, fetched, conn.id)
        store_rows(rec, rows)
        conn.last_ok = 1
        conn.last_result = (f"{len(fetched)} ad and market totals: {counts['added']} new, {counts['updated']} updated"
                            + (f", {counts['quiet']} with no recent delivery" if counts["quiet"] else ""))
    except connectors.ConnectorError as exc:
        conn.last_ok, conn.last_result = 0, str(exc)
    conn.last_sync_at = now()
    db.commit()
    return bool(conn.last_ok)


@router.get("/connections")
def list_connections(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return [connection_view(c) for c in db.scalars(select(Connection).where(Connection.org_id == user.org_id).order_by(Connection.id))]


@router.post("/connections")
def add_connection(body: ConnectionBody, user: User = Depends(owner), db: Session = Depends(get_db)) -> dict:
    own_client(db, user, body.client_id)
    try:
        config = connectors.clean_config(body.provider, body.config, body.secret.strip())
        secret = connectors.encrypt(body.secret.strip()) if body.provider != "simulated" else ""
    except (connectors.ConnectorError, ValueError) as exc:
        raise HTTPException(422, str(exc) if isinstance(exc, connectors.ConnectorError) else "Check the connection settings.") from None
    c = Connection(org_id=user.org_id, client_id=body.client_id, provider=body.provider, config=config, secret=secret)
    db.add(c)
    db.commit()
    sync_connection(db, c)
    alerts.check_org(db, user.org_id)
    db.commit()
    return connection_view(c)


@router.post("/connections/{connection_id}/sync")
def sync_now(connection_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    c = db.scalar(select(Connection).where(Connection.id == connection_id, Connection.org_id == user.org_id))
    if not c:
        raise HTTPException(404, "Connection not found.")
    sync_connection(db, c)
    alerts.check_org(db, user.org_id)
    db.commit()
    return connection_view(c)


@router.delete("/connections/{connection_id}")
def delete_connection(connection_id: int, user: User = Depends(owner), db: Session = Depends(get_db)) -> dict:
    n = db.execute(delete(Connection).where(Connection.id == connection_id, Connection.org_id == user.org_id)).rowcount
    db.commit()
    if not n:
        raise HTTPException(404, "Connection not found.")
    return {"deleted": connection_id}


# -- alerts -------------------------------------------------------------------
@router.get("/alerts")
def list_alerts(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return [{"id": a.id, "kind": a.kind, "title": a.title, "body": a.body, "case_id": a.case_id, "created_at": iso(a.created_at),
             "read": a.read_at is not None}
            for a in db.scalars(select(Alert).where(Alert.org_id == user.org_id).order_by(Alert.id.desc()).limit(100))]


@router.post("/alerts/check")
def check_alerts(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    n = alerts.check_org(db, user.org_id)
    db.commit()
    return {"new": n}


@router.post("/alerts/read")
def mark_read(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    db.execute(update(Alert).where(Alert.org_id == user.org_id, Alert.read_at.is_(None)).values(read_at=now()))
    db.commit()
    return {"ok": True}


@router.get("/cron/daily")
def daily(request: Request) -> dict:
    """Nightly job: sync every connection, then check every workspace for alerts."""
    secret = os.environ.get("CRON_SECRET", "")
    if not secret or not hmac.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, "Not allowed.")
    synced = failed = new = 0
    with session_scope() as db:
        ids, orgs = list(db.scalars(select(Connection.id))), list(db.scalars(select(Org.id)))
    for i in ids:
        with session_scope() as db:
            c = db.get(Connection, i)
            if c:
                ok = sync_connection(db, c)
                synced, failed = synced + ok, failed + (not ok)
    for i in orgs:
        with session_scope() as db:
            new += alerts.check_org(db, i)
    return {"synced": synced, "failed": failed, "new_alerts": new}
