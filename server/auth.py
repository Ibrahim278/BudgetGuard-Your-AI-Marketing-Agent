"""Supabase Auth for the API.

The frontend signs in with Supabase and sends the access token as a Bearer header.
The API asks Supabase who the token belongs to (GET /auth/v1/user) and caches the
answer briefly. Without SUPABASE_URL, accounts are off unless SPENDGUARD_DEV_AUTH=on,
which trusts an X-Dev-User header for local development and tests only.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from fastapi import Header, HTTPException

_cache: dict[str, tuple[float, dict]] = {}
TTL = 60.0


def supabase_url() -> str | None:
    return (os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL") or "").rstrip("/") or None


def supabase_key() -> str | None:
    for name in ("SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY", "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "NEXT_PUBLIC_SUPABASE_ANON_KEY"):
        if os.environ.get(name):
            return os.environ[name]
    return None


def dev_auth() -> bool:
    return os.environ.get("SPENDGUARD_DEV_AUTH", "off").lower() == "on"


def accounts_enabled() -> bool:
    return bool(supabase_url() and supabase_key()) or dev_auth()


def _verify_supabase(token: str) -> dict:
    hit = _cache.get(token)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    req = urllib.request.Request(f"{supabase_url()}/auth/v1/user",
                                 headers={"Authorization": f"Bearer {token}", "apikey": supabase_key() or ""})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as exc:
        raise HTTPException(401, "Sign-in expired; sign in again") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise HTTPException(503, "Could not reach the sign-in service") from exc
    user = {"id": data["id"], "email": data.get("email")}
    _cache[token] = (time.time(), user)
    return user


def current_user(authorization: str | None = Header(None), x_dev_user: str | None = Header(None)) -> dict:
    """FastAPI dependency: the signed-in user, or 401."""
    if supabase_url() and supabase_key() and authorization and authorization.lower().startswith("bearer "):
        return _verify_supabase(authorization.split(" ", 1)[1].strip())
    if dev_auth() and x_dev_user:
        return {"id": f"dev:{x_dev_user}", "email": x_dev_user}
    if not accounts_enabled():
        raise HTTPException(503, "Accounts are not configured on this deployment")
    raise HTTPException(401, "Sign in to use this feature")
