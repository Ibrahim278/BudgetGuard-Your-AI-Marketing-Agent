"""Team workspaces on top of Supabase users.

Everyone gets a personal workspace at first sign-in. An owner or admin can create an
invite link (optionally locked to one email address); whoever opens it while signed in
joins that workspace. Reviews, comments, uploads, alerts and connections belong to the
workspace they were made in, so every member sees and works on the same data.

The browser picks the workspace with an X-Workspace header; without one the API uses
the user's oldest membership (their personal workspace).
"""
import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import db
from .auth import current_user

ROLES = ("owner", "admin", "member")
INVITE_DAYS = 7
MAX_MEMBERS = 50


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def memberships(user_id: str) -> list[dict]:
    m, w = db.members, db.workspaces
    q = (select(m.c.workspace_id, m.c.role, w.c.name, w.c.personal, m.c.created_at)
         .join(w, w.c.id == m.c.workspace_id).where(m.c.user_id == user_id).order_by(m.c.created_at, w.c.id))
    with db.engine().connect() as c:
        return [{"id": r.workspace_id, "name": r.name, "role": r.role, "personal": r.personal == "y"} for r in c.execute(q)]


def _personal(user: dict) -> dict:
    """Make the first workspace. A page sends several requests at once, so the ids come from the user id:
    whichever request is second hits the primary key and uses the workspace the first one made."""
    name = f"{(user.get('email') or 'My').split('@')[0]}'s workspace"
    ws_id, member_id = (_sha(f"{kind}:{user['id']}")[:32] for kind in ("personal", "personal-owner"))
    owner = {**user, "workspace_id": ws_id}
    for table, values in (("workspaces", {"id": ws_id, "name": name, "personal": "y"}), ("members", {"id": member_id, "role": "owner"})):
        try:
            db.add(table, owner, **values)
        except IntegrityError:
            pass
    return {"id": ws_id, "name": name, "role": "owner", "personal": True}


def current_member(user: dict = Depends(current_user), x_workspace: str | None = Header(None)) -> dict:
    """The signed-in user plus the workspace this request acts in (workspace_id, role)."""
    mine = memberships(user["id"]) or [_personal(user)]
    pick = next((w for w in mine if w["id"] == x_workspace), None) if x_workspace else mine[0]
    if pick is None:
        raise HTTPException(403, "You are not a member of that workspace")
    return {**user, "workspace_id": pick["id"], "workspace": pick["name"], "role": pick["role"]}


def require_admin(member: dict = Depends(current_member)) -> dict:
    if member["role"] not in ("owner", "admin"):
        raise HTTPException(403, "Only the workspace owner or an admin can do this")
    return member


def make_router() -> APIRouter:
    r = APIRouter(prefix="/api/py")

    @r.get("/workspaces")
    def list_workspaces(user: dict = Depends(current_user), x_workspace: str | None = Header(None)) -> dict:
        """Never 403s on a stale X-Workspace, so the browser can fall back to the default."""
        mine = memberships(user["id"]) or [_personal(user)]
        current = x_workspace if any(w["id"] == x_workspace for w in mine) else mine[0]["id"]
        return {"current": current, "header_valid": current == x_workspace, "workspaces": mine}

    class WorkspaceIn(BaseModel):
        name: str = Field(min_length=1, max_length=120)

    @r.post("/workspaces")
    def create_workspace(body: WorkspaceIn, user: dict = Depends(current_user)) -> dict:
        ws = db.add("workspaces", user, name=body.name.strip(), personal="n")
        db.patch("workspaces", ws["id"], workspace_id=ws["id"])
        db.add("members", {**user, "workspace_id": ws["id"]}, role="owner")
        return {"id": ws["id"], "name": ws["name"], "role": "owner", "personal": False}

    @r.patch("/workspace")
    def rename(body: WorkspaceIn, member: dict = Depends(require_admin)) -> dict:
        db.patch("workspaces", member["workspace_id"], name=body.name.strip())
        return {"id": member["workspace_id"], "name": body.name.strip()}

    @r.get("/workspace/members")
    def list_members(member: dict = Depends(current_member)) -> dict:
        people = db.list_rows("members", workspace_id=member["workspace_id"], limit=MAX_MEMBERS)
        out = {"members": [{"user_id": p["user_id"], "email": p["user_email"], "role": p["role"], "joined_at": p["created_at"]}
                           for p in reversed(people)]}
        if member["role"] in ("owner", "admin"):
            pending = [i for i in db.list_rows("invites", workspace_id=member["workspace_id"]) if not i.get("used_at")]
            out["invites"] = [{k: i[k] for k in ("id", "email", "role", "expires_at", "created_at")} for i in pending]
        return out

    class InviteIn(BaseModel):
        role: str = Field("member", pattern="^(admin|member)$")
        email: str | None = Field(None, max_length=320)

    @r.post("/workspace/invites")
    def invite(body: InviteIn, member: dict = Depends(require_admin)) -> dict:
        if len(db.list_rows("members", workspace_id=member["workspace_id"], limit=MAX_MEMBERS + 1)) >= MAX_MEMBERS:
            raise HTTPException(409, f"A workspace can have at most {MAX_MEMBERS} members")
        token = secrets.token_urlsafe(24)
        email = (body.email or "").strip().lower() or None
        row = db.add("invites", member, token_hash=_sha(token), email=email, role=body.role,
                     expires_at=db.now() + timedelta(days=INVITE_DAYS))
        # The token is shown once; only its hash is stored.
        return {"id": row["id"], "token": token, "role": body.role, "email": email, "expires_at": row["expires_at"]}

    @r.delete("/workspace/invites/{invite_id}")
    def revoke(invite_id: str, member: dict = Depends(require_admin)) -> dict:
        return {"deleted": db.delete("invites", invite_id, workspace_id=member["workspace_id"])}

    class AcceptIn(BaseModel):
        token: str = Field(min_length=10, max_length=200)

    @r.post("/invites/accept")
    def accept(body: AcceptIn, user: dict = Depends(current_user)) -> dict:
        h = _sha(body.token)
        with db.engine().connect() as c:
            inv = c.execute(select(db.invites).where(db.invites.c.token_hash == h)).one_or_none()
        if inv is None:
            raise HTTPException(404, "This invite link is not valid")
        if inv.email and inv.email != (user.get("email") or "").lower():
            raise HTTPException(403, f"This invite is for {inv.email}. Sign in with that address to accept it.")
        if any(w["id"] == inv.workspace_id for w in memberships(user["id"])):
            return {"workspace_id": inv.workspace_id, "already_member": True}
        claimed = db.claim_invite(h, user)
        if not claimed:
            raise HTTPException(410, "This invite link has expired or was already used. Ask for a new one.")
        db.add("members", {**user, "workspace_id": claimed["workspace_id"]}, role=claimed["role"], invited_by=claimed["user_id"])
        return {"workspace_id": claimed["workspace_id"], "role": claimed["role"]}

    class RoleIn(BaseModel):
        role: str = Field(pattern="^(admin|member)$")

    def _member_row(workspace_id: str, user_id: str) -> dict:
        row = next((m for m in db.list_rows("members", workspace_id=workspace_id, user_id=user_id)), None)
        if not row:
            raise HTTPException(404, "member not found")
        return row

    @r.patch("/workspace/members/{user_id}")
    def set_role(user_id: str, body: RoleIn, member: dict = Depends(require_admin)) -> dict:
        row = _member_row(member["workspace_id"], user_id)
        if row["role"] == "owner":
            raise HTTPException(409, "The owner's role can't be changed")
        db.patch("members", row["id"], role=body.role)
        return {"user_id": user_id, "role": body.role}

    @r.delete("/workspace/members/{user_id}")
    def remove(user_id: str, member: dict = Depends(current_member)) -> dict:
        """Admins remove others; anyone can leave. The owner can't leave their own workspace."""
        if user_id != member["id"] and member["role"] not in ("owner", "admin"):
            raise HTTPException(403, "Only the workspace owner or an admin can remove members")
        row = _member_row(member["workspace_id"], user_id)
        if row["role"] == "owner":
            raise HTTPException(409, "The owner can't be removed")
        return {"deleted": db.delete("members", row["id"], workspace_id=member["workspace_id"])}

    return r
