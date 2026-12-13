"""Storage for accounts features: reviews, comments, uploads, alert rules, ad-platform connections.

DATABASE_URL points at Supabase Postgres in production (use the pooler URL, port 6543).
Without it the app uses a local SQLite file, so development and tests need no setup.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import (JSON, Column, DateTime, Float, MetaData, String, Table, Text, create_engine, insert,
                        select, text, update)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

meta = MetaData()


def _id() -> str:
    return uuid.uuid4().hex


def now() -> datetime:
    return datetime.now(timezone.utc)


def _cols(*extra):
    return (Column("id", String(32), primary_key=True, default=_id),
            Column("user_id", String(64), nullable=False, index=True),
            Column("user_email", String(320)),
            Column("workspace_id", String(32), index=True),          # shared with the workspace's members
            Column("created_at", DateTime(timezone=True), nullable=False, default=now),
            *extra)


reviews = Table("sg_reviews", meta, *_cols(
    Column("case_id", String(64), nullable=False, index=True),
    Column("status", String(24), nullable=False),          # approved | rejected | changes_requested
    Column("comment", Text),
    Column("scenario", JSON),                               # budget, limit, as_of, question
    Column("snapshot", JSON),                               # allocations, unallocated, verdict at review time
))

comments = Table("sg_comments", meta, *_cols(
    Column("case_id", String(64), nullable=False, index=True),
    Column("body", Text, nullable=False),
))

uploads = Table("sg_uploads", meta, *_cols(
    Column("name", String(200), nullable=False),
    Column("brief", JSON, nullable=False),
    Column("rows", JSON, nullable=False),
    Column("source", String(40), nullable=False, default="csv"),   # csv | meta | google_ads
))

alert_rules = Table("sg_alert_rules", meta, *_cols(
    Column("campaign_id", String(64), nullable=False),
    Column("kind", String(40), nullable=False),            # cushion_below | held_back_above | pending_results
    Column("threshold", Float),
    Column("webhook_url", Text),
    Column("last_fired_at", DateTime(timezone=True)),
    Column("last_state", JSON),
))

connections = Table("sg_connections", meta, *_cols(
    Column("platform", String(24), nullable=False),        # meta | google_ads
    Column("account_id", String(64), nullable=False),
    Column("secret", Text, nullable=False),                # encrypted credentials
    Column("settings", JSON),
    Column("last_sync_at", DateTime(timezone=True)),
))

workspaces = Table("sg_workspaces", meta, *_cols(          # user_id = the owner
    Column("name", String(120), nullable=False),
    Column("personal", String(1), nullable=False, default="n"),   # "y" for the one made at first sign-in
))

members = Table("sg_members", meta, *_cols(               # user_id = the member
    Column("role", String(16), nullable=False),            # owner | admin | member
    Column("invited_by", String(64)),
))

invites = Table("sg_invites", meta, *_cols(               # user_id = who sent it
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("email", String(320)),                          # optional: only this address may accept
    Column("role", String(16), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("used_at", DateTime(timezone=True)),
    Column("used_by", String(64)),
))

TABLES = {"workspaces": workspaces, "members": members, "invites": invites, "reviews": reviews, "comments": comments, "uploads": uploads, "alert_rules": alert_rules, "connections": connections}


def database_url() -> str:
    url = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DB_URL")
    if url:
        return url.replace("postgres://", "postgresql+psycopg://", 1).replace("postgresql://", "postgresql+psycopg://", 1)
    path = os.environ.get("SPENDGUARD_SQLITE", str(Path(tempfile.gettempdir()) / "spendguard.sqlite"))
    return f"sqlite:///{path}"


_engine_lock = threading.Lock()


def engine() -> Engine:
    # FastAPI runs sync routes in a thread pool: build (and migrate) the engine once.
    with _engine_lock:
        return _engine()


@lru_cache(maxsize=1)
def _engine() -> Engine:
    url = database_url()
    # Serverless functions: no long-lived pool; Supabase's pooler handles connection reuse.
    kw: dict[str, Any] = {"poolclass": NullPool} if url.startswith("postgresql") else {}
    if url.startswith("postgresql"):
        kw["connect_args"] = {"prepare_threshold": None}   # required behind PgBouncer transaction pooling
    eng = create_engine(url, **kw)
    with eng.begin() as c:
        if url.startswith("postgresql"):
            # Several serverless instances can cold-start at once; without this they race on
            # CREATE TABLE and one fails with a duplicate pg_type key. A transaction-scoped
            # advisory lock works behind PgBouncer transaction pooling.
            c.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SCHEMA_LOCK_KEY})
        meta.create_all(c)
        _add_missing_columns(c)
    return eng


SCHEMA_LOCK_KEY = 7_270_420_261   # arbitrary, fixed: serialises schema setup across instances


def _add_missing_columns(c) -> None:
    """Tiny forward-only migration: add nullable columns that newer versions introduced
    (create_all makes new tables but never alters existing ones)."""
    from sqlalchemy import inspect
    insp = inspect(c)
    for t in meta.sorted_tables:
        have = {col["name"] for col in insp.get_columns(t.name)}
        for col in t.columns:
            if col.name not in have and col.nullable:
                c.execute(text(f'ALTER TABLE {t.name} ADD COLUMN {col.name} {col.type.compile(c.dialect)}'))


def _row(r) -> dict:
    d = dict(r._mapping)
    for k, v in d.items():
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    d.pop("secret", None)
    return d


def add(table: str, user: dict, **values) -> dict:
    t = TABLES[table]
    values = {"id": _id(), "user_id": user["id"], "user_email": user.get("email"), "created_at": now(),
              "workspace_id": user.get("workspace_id"), **values}
    with engine().begin() as c:
        c.execute(insert(t).values(**values))
        return _row(c.execute(select(t).where(t.c.id == values["id"])).one())


def list_rows(table: str, *, user_id: str | None = None, workspace_id: str | None = None, limit: int = 200,
              **where) -> list[dict]:
    t = TABLES[table]
    q = select(t)
    if user_id:
        q = q.where(t.c.user_id == user_id)
    if workspace_id:
        q = q.where(t.c.workspace_id == workspace_id)
    for k, v in where.items():
        q = q.where(t.c[k] == v)
    with engine().connect() as c:
        return [_row(r) for r in c.execute(q.order_by(t.c.created_at.desc()).limit(limit))]


def get(table: str, row_id: str, user_id: str | None = None, with_secret: bool = False,
        workspace_id: str | None = None) -> dict | None:
    t = TABLES[table]
    q = select(t).where(t.c.id == row_id)
    if user_id:
        q = q.where(t.c.user_id == user_id)
    if workspace_id:
        q = q.where(t.c.workspace_id == workspace_id)
    with engine().connect() as c:
        r = c.execute(q).one_or_none()
    if not r:
        return None
    d = dict(r._mapping) if with_secret else _row(r)
    return d


def patch(table: str, row_id: str, **values) -> None:
    t = TABLES[table]
    with engine().begin() as c:
        c.execute(update(t).where(t.c.id == row_id).values(**values))


def delete(table: str, row_id: str, user_id: str | None = None, workspace_id: str | None = None) -> bool:
    t = TABLES[table]
    q = t.delete().where(t.c.id == row_id)
    if user_id:
        q = q.where(t.c.user_id == user_id)
    if workspace_id:
        q = q.where(t.c.workspace_id == workspace_id)
    if not (user_id or workspace_id):
        raise ValueError("delete needs an owner or workspace scope")
    with engine().begin() as c:
        return c.execute(q).rowcount > 0


def claim_invite(token_hash: str, user: dict) -> dict | None:
    """Mark an unused, unexpired invite as used in one statement, so a link works once."""
    t = invites
    with engine().begin() as c:
        n = c.execute(update(t).where(t.c.token_hash == token_hash, t.c.used_at.is_(None), t.c.expires_at > now())
                      .values(used_at=now(), used_by=user["id"])).rowcount
        if n != 1:
            return None
        return _row(c.execute(select(t).where(t.c.token_hash == token_hash)).one())


def dumps(x: Any) -> str:
    return json.dumps(x, default=str)
