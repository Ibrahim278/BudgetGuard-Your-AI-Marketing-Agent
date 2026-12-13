"""Email and password sign-in with server-side sessions."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .db import LoginFailure, LoginSession, User, get_db, now

COOKIE = "sg_session"
SESSION_DAYS = 14
MAX_FAILURES, FAILURE_WINDOW = 8, timedelta(minutes=15)
N, R, P = 2**14, 8, 1


def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, dklen=32)
    return "$".join(["scrypt", str(N), str(R), str(P), base64.b64encode(salt).decode(), base64.b64encode(key).decode()])


def check_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, key = stored.split("$")
    got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    return hmac.compare_digest(got, base64.b64decode(key))


_DUMMY = hash_password(secrets.token_hex(8))  # keeps timing the same for unknown emails


def clean_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(422, "Enter a valid email address.")
    return email


def authenticate(db: Session, email: str, password: str) -> User:
    email = clean_email(email)
    cutoff = now() - FAILURE_WINDOW
    recent = db.scalar(select(func.count()).select_from(LoginFailure).where(LoginFailure.email == email, LoginFailure.at > cutoff))
    if (recent or 0) >= MAX_FAILURES:
        raise HTTPException(429, "Too many failed sign-ins. Try again in 15 minutes.")
    user = db.scalar(select(User).where(User.email == email))
    if not check_password(password, user.password_hash if user else _DUMMY) or user is None:
        db.add(LoginFailure(email=email))
        db.commit()
        raise HTTPException(401, "That email and password don't match.")
    db.execute(delete(LoginFailure).where(LoginFailure.email == email))
    return user


def start_session(db: Session, user: User, request: Request, response: Response) -> None:
    token = secrets.token_urlsafe(32)
    db.execute(delete(LoginSession).where(LoginSession.expires_at < now()))
    db.add(LoginSession(token_hash=sha(token), user_id=user.id, expires_at=now() + timedelta(days=SESSION_DAYS)))
    db.commit()
    secure = bool(os.environ.get("VERCEL")) or request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=secure, path="/")


def end_session(db: Session, request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == sha(token)))
        db.commit()
    response.delete_cookie(COOKIE, path="/")


def lookup_user(db: Session, request: Request) -> User | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    return db.scalar(select(User).join(LoginSession, LoginSession.user_id == User.id)
                     .where(LoginSession.token_hash == sha(token), LoginSession.expires_at > now()))


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = lookup_user(db, request)
    if not user:
        raise HTTPException(401, "Sign in to use this.")
    return user


def owner(user: User = Depends(current_user)) -> User:
    if user.role != "owner":
        raise HTTPException(403, "Only a workspace owner can do this.")
    return user
