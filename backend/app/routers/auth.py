"""/api/auth — email/password + Google OAuth (authorization-code flow with state)."""

from __future__ import annotations

import json
import logging
import re
import secrets
import smtplib
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, unquote, urlencode

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import Analysis, AnalysisFile, User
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
    reset_mail_limiter,
    trusted_device,
    user_dict,
    verify_password,
)
from app.services import mail
from app.services.http import UpstreamError, request_json

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger("ambrosia")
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
    s = get_settings()
    return {"google": s.google_enabled, "password_reset": s.mail_enabled}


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
    # A browser that has signed in to this account before skips the shared ceilings, so neither a flood against the
    # account nor a crowded (or misattributed) address can lock the owner out of their usual devices.
    # Known devices count failures in a bucket of their own that strangers can't fill.
    device = trusted_device(request, user)
    own = f"dev:{user.id}:{device}" if device else pair
    slots = [(login_limiter, own)]
    # Per-account ceiling across known devices, so holding several device cookies doesn't multiply guesses.
    slots += [(account_limiter, f"known:{user.id}")] if device else [(ip_limiter, ip), (account_limiter, f"email:{email}")]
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
    login_limiter.reset(own)
    issue_session(response, user)
    remember_device(response, user, request)  # same device id on renewal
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


# ── account management ──
class PasswordIn(BaseModel):
    current_password: str | None = Field(default=None, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _not_trivial(cls, v: str) -> str:
        return SignupIn._not_trivial(v)


def _revoke_and_reissue(db: Session, user: User, response: Response) -> None:
    """Every other session ends; this device gets a fresh one."""
    user.token_version = (user.token_version or 0) + 1
    db.commit()
    issue_session(response, user)
    remember_device(response, user)  # older device tokens carry the previous version and stop counting as known


@router.post("/password")
def change_password(body: PasswordIn, request: Request, response: Response, user: User = Depends(current_user),
                    db: Session = Depends(get_db)) -> dict:
    if not user.password_hash:
        # A session alone must not add a password: prove control of the email first via the reset link.
        raise ApiError(400, "password_not_set", "This account signs in with Google. To add a password, use "
                                                "'Forgot password' on the sign-in page; we email you a link.")
    if wait := login_limiter.acquire(f"pw:{user.id}"):
        raise ApiError(429, "rate_limited", "Too many attempts. Try again later.", headers={"Retry-After": str(wait)})
    if not body.current_password or not verify_password(body.current_password, user.password_hash):
        raise ApiError(400, "invalid_credentials", "Current password is incorrect.",
                       {"fields": {"current_password": "Current password is incorrect."}})
    login_limiter.release(f"pw:{user.id}")
    user.password_hash = hash_password(body.new_password)
    _revoke_and_reissue(db, user, response)
    return {"user": user_dict(db, user)}


@router.post("/logout-all", status_code=204)
def logout_all(user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    user.token_version = (user.token_version or 0) + 1
    db.commit()
    resp = Response(status_code=204)
    clear_session(resp)
    return resp


@router.get("/me/export")
def export_me(user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    """Everything stored about the account, as JSON. Result files are listed by name (download them per analysis)."""
    from app.routers.analyses import detail
    rows = db.scalars(select(Analysis).where(Analysis.user_id == user.id).order_by(Analysis.created_at)).all()
    files = {aid: names for aid, names in _file_names(db, [a.id for a in rows]).items()}
    data = {"exported_at": datetime.now(UTC).isoformat(), "account": user_dict(db, user),
            "analyses": [{**detail(a), "files": files.get(a.id, [])} for a in rows]}
    return Response(json.dumps(data, indent=2, default=str), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="ambrosia-my-data.json"', "Cache-Control": "no-store"})


def _file_names(db: Session, ids: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for aid, name in db.execute(select(AnalysisFile.analysis_id, AnalysisFile.name).where(AnalysisFile.analysis_id.in_(ids))):
        out.setdefault(aid, []).append(name)
    return out


class DeleteIn(BaseModel):
    password: str | None = Field(default=None, max_length=128)
    confirm_email: str | None = Field(default=None, max_length=320)


@router.post("/delete-account", status_code=204)
def delete_account(body: DeleteIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    """Deletes the account and every analysis and file. Password accounts confirm with the password, others by
    typing their email."""
    if user.password_hash:
        if wait := login_limiter.acquire(f"del:{user.id}"):
            raise ApiError(429, "rate_limited", "Too many attempts. Try again later.", headers={"Retry-After": str(wait)})
        if not body.password or not verify_password(body.password, user.password_hash):
            raise ApiError(400, "invalid_credentials", "Password is incorrect.",
                           {"fields": {"password": "Password is incorrect."}})
    elif (body.confirm_email or "").strip().lower() != user.email:
        raise ApiError(400, "validation_error", "Type your email address to confirm.",
                       {"fields": {"confirm_email": "Type your email address to confirm."}})
    db.delete(user)
    db.commit()
    resp = Response(status_code=204)
    clear_session(resp)
    return resp


class ResetRequestIn(BaseModel):
    email: EmailStr


class ResetConfirmIn(BaseModel):
    token: str = Field(min_length=20, max_length=1000)
    new_password: str = Field(min_length=10, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _not_trivial(cls, v: str) -> str:
        return SignupIn._not_trivial(v)


RESET_MINUTES = 60


@router.post("/password-reset", status_code=202)
def request_reset(body: ResetRequestIn, request: Request, background: BackgroundTasks,
                  db: Session = Depends(get_db)) -> dict:
    """Always the same answer, so the endpoint can't be used to find out who has an account."""
    s = get_settings()
    if not s.mail_enabled:
        raise ApiError(404, "not_found", "Password reset by email is not available on this server.")
    if wait := ip_limiter.acquire(f"reset:{client_ip(request)}"):
        raise ApiError(429, "rate_limited", "Too many requests. Try again later.", headers={"Retry-After": str(wait)})
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    # Google-only accounts may reset too: the emailed link is how they add a password.
    if user is not None and not reset_mail_limiter.acquire(user.email):
        now = datetime.now(UTC)
        token = jwt.encode({"typ": "reset", "sub": user.id, "tv": user.token_version or 0, "iat": now,
                            "exp": now + timedelta(minutes=RESET_MINUTES)}, s.jwt_secret, "HS256")
        link = f"{s.frontend_url.rstrip('/')}/reset-password#token={token}"  # fragment: never sent in Referer or logs
        # Sent after the reply, so an existing account doesn't answer slower than a missing one.
        background.add_task(_send_reset, user.email, link)
    return {"status": "sent_if_registered"}


def _send_reset(to: str, link: str) -> None:
    try:
        mail.send(to, "Reset your Ambrosia password",
                  f"Someone asked to set a new password for this Ambrosia account.\n\nSet it here "
                  f"(the link works once, for {RESET_MINUTES} minutes):\n{link}\n\nIf it wasn't you, ignore this email; "
                  "nothing changes.")
    except (OSError, smtplib.SMTPException):
        log.exception("password reset email failed")


@router.post("/password-reset/confirm")
def confirm_reset(body: ResetConfirmIn, response: Response, db: Session = Depends(get_db)) -> dict:
    bad = ApiError(400, "invalid_token", "This reset link is invalid or has expired. Ask for a new one.")
    try:
        claims = jwt.decode(body.token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise bad from None
    user = db.get(User, claims.get("sub")) if claims.get("typ") == "reset" else None
    if user is None or claims.get("tv") != (user.token_version or 0):  # used once: the version bump below voids it
        raise bad
    user.password_hash = hash_password(body.new_password)
    _revoke_and_reissue(db, user, response)
    return {"user": user_dict(db, user)}


# ── Google OAuth ──
def _redirect_uri() -> str:
    return f"{get_settings().frontend_url.rstrip('/')}/api/auth/google/callback"


def _app_path(path: str) -> str:
    """Where to land after signing in. Only our own app pages, so the link can't send anyone to another site."""
    return path if re.fullmatch(r"/app(?:[/?][!-~]*)?", path) and "\\" not in path else "/app"


@router.get("/google/start")
def google_start(next: str = Query("/app", max_length=1000)) -> RedirectResponse:
    s = get_settings()
    if not s.google_enabled:
        raise ApiError(503, "provider_disabled", "Google sign-in is not configured on this server.")
    state = secrets.token_urlsafe(24)
    query = urlencode({"client_id": s.google_client_id, "redirect_uri": _redirect_uri(), "response_type": "code",
                       "scope": "openid email profile", "state": state, "prompt": "select_account"})
    resp = RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{query}", status_code=302)
    resp.set_cookie(STATE_COOKIE, f"{state}:{quote(_app_path(next), safe='')}", max_age=600, httponly=True,
                    secure=s.secure_cookies, samesite="lax", path="/")
    return resp


@router.get("/google/callback")
def google_callback(request: Request, code: str = "", state: str = "", db: Session = Depends(get_db)) -> RedirectResponse:
    s = get_settings()
    expected, _, dest = request.cookies.get(STATE_COOKIE, "").partition(":")
    dest = _app_path(unquote(dest))
    back = "" if dest == "/app" else f"&next={quote(dest, safe='')}"
    fail = RedirectResponse(f"/login?error=oauth_failed{back}", status_code=302)
    fail.delete_cookie(STATE_COOKIE, path="/")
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
            return RedirectResponse(f"/login?error=account_exists{back}", status_code=302)
    if user is None:
        user = User(email=info["email"].lower(), name=info.get("name"), auth_provider="google")
        db.add(user)
    user.google_sub = info["sub"]
    user.name = user.name or info.get("name")
    db.commit()

    resp = RedirectResponse(dest, status_code=302)
    resp.delete_cookie(STATE_COOKIE, path="/")
    issue_session(resp, user)
    remember_device(resp, user)
    return resp
