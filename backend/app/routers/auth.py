"""/api/auth — email/password + Google OAuth (authorization-code flow with state)."""

from __future__ import annotations

import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import User
from app.security import (
    account_limiter,
    burn_time,
    clear_session,
    client_ip,
    current_user,
    hash_password,
    ip_limiter,
    issue_session,
    login_limiter,
    remember_device,
    trusted_device,
    user_dict,
    verify_password,
)
from app.services.http import UpstreamError, request_json

router = APIRouter(prefix="/auth", tags=["auth"])
STATE_COOKIE = "ambrosia_oauth_state"


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    name: str | None = Field(default=None, max_length=120)

    @field_validator("password")
    @classmethod
    def _not_trivial(cls, v: str) -> str:
        if len(set(v)) < 4:
            raise ValueError("Password is too repetitive.")
        return v

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


@router.get("/providers")
def providers() -> dict:
    return {"google": get_settings().google_enabled}


@router.post("/signup", status_code=201)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)) -> dict:
    user = User(email=body.email.lower(), name=body.name, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "conflict", "An account with this email already exists.",
                       {"fields": {"email": "Already registered — sign in instead."}}) from None
    issue_session(response, user)
    remember_device(response, user)
    return {"user": user_dict(db, user)}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    email, ip = body.email.lower(), client_ip(request)
    pair = f"{email}|{ip}"
    user = db.scalar(select(User).where(User.email == email))
    slots = [(ip_limiter, ip), (login_limiter, pair)]
    if not trusted_device(request, user):
        slots.append((account_limiter, f"email:{email}"))
    # Reserve the attempt in every limiter before checking the password, so parallel requests can't overshoot.
    taken = []
    for lim, key in slots:
        if wait := lim.acquire(key):
            for t_lim, t_key in taken:
                t_lim.release(t_key)
            raise ApiError(429, "rate_limited", "Too many failed sign-in attempts. Try again later.",
                           headers={"Retry-After": str(wait)})
        taken.append((lim, key))
    if user is None:
        burn_time()
    if user is None or not verify_password(body.password, user.password_hash):
        if user is not None and user.password_hash is None:
            raise ApiError(401, "invalid_credentials", "This account uses Google sign-in.")
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect.")
    for lim, key in taken:
        lim.release(key)
    login_limiter.reset(pair)
    issue_session(response, user)
    remember_device(response, user)
    return {"user": user_dict(db, user)}


@router.post("/logout", status_code=204)
def logout() -> Response:
    resp = Response(status_code=204)
    clear_session(resp)
    return resp


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return {"user": user_dict(db, user)}


@router.patch("/me")
def update_me(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    user.name = body.name.strip()
    db.commit()
    return {"user": user_dict(db, user)}


# ── Google OAuth ──
def _redirect_uri() -> str:
    return f"{get_settings().frontend_url.rstrip('/')}/api/auth/google/callback"


@router.get("/google/start")
def google_start() -> RedirectResponse:
    s = get_settings()
    if not s.google_enabled:
        raise ApiError(503, "provider_disabled", "Google sign-in is not configured on this server.")
    state = secrets.token_urlsafe(24)
    query = urlencode({"client_id": s.google_client_id, "redirect_uri": _redirect_uri(), "response_type": "code",
                       "scope": "openid email profile", "state": state, "prompt": "select_account"})
    resp = RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{query}", status_code=302)
    resp.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=s.secure_cookies, samesite="lax", path="/")
    return resp


@router.get("/google/callback")
def google_callback(request: Request, code: str = "", state: str = "", db: Session = Depends(get_db)) -> RedirectResponse:
    s = get_settings()
    fail = RedirectResponse("/login?error=oauth_failed", status_code=302)
    fail.delete_cookie(STATE_COOKIE, path="/")
    expected = request.cookies.get(STATE_COOKIE)
    if not (s.google_enabled and code and state and expected and secrets.compare_digest(state, expected)):
        return fail
    try:
        tok = request_json("POST", "https://oauth2.googleapis.com/token", service="Google", retries=1, data={
            "code": code, "client_id": s.google_client_id, "client_secret": s.google_client_secret,
            "redirect_uri": _redirect_uri(), "grant_type": "authorization_code"})
        info = request_json("GET", "https://openidconnect.googleapis.com/v1/userinfo", service="Google", retries=1,
                            headers={"Authorization": f"Bearer {tok['access_token']}"})
    except (UpstreamError, KeyError):
        return fail
    if not info.get("email") or not info.get("email_verified"):
        return fail

    user = db.scalar(select(User).where(User.google_sub == info["sub"]))
    if user is None:
        user = db.scalar(select(User).where(User.email == info["email"].lower()))
        # Local signups don't prove email ownership, so linking Google onto one could hand a squatter's
        # account (and password) to the real owner, or vice versa. Ask them to use their password instead.
        if user is not None and (user.password_hash is not None or user.google_sub is not None):
            return RedirectResponse("/login?error=account_exists", status_code=302)
    if user is None:
        user = User(email=info["email"].lower(), name=info.get("name"), auth_provider="google")
        db.add(user)
    user.google_sub = info["sub"]
    user.name = user.name or info.get("name")
    db.commit()

    resp = RedirectResponse("/app", status_code=302)
    resp.delete_cookie(STATE_COOKIE, path="/")
    issue_session(resp, user)
    remember_device(resp, user)
    return resp
