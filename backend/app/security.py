"""Passwords, session tokens (JWT in an httpOnly cookie), the current-user dependency,
login throttling and plan quotas."""

from __future__ import annotations

import functools
import hashlib
import hmac
import ipaddress
import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, date, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, Request, Response
from sqlalchemy import case, or_, update
from sqlalchemy.orm import Session

from app.config import PLAN_LIMITS, get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import User

log = logging.getLogger(__name__)

COOKIE = "ambrosia_session"
ALGO = "HS256"


# ── passwords ──
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(password.encode()[:72], hashed.encode())
    except ValueError:
        return False


_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")


def burn_time() -> None:
    """Spend a bcrypt check so 'unknown email' and 'wrong password' take equally long."""
    verify_password("x", _DUMMY_HASH)


# ── sessions ──
def issue_session(response: Response, user: User) -> None:
    s = get_settings()
    now = datetime.now(UTC)
    token = jwt.encode({"typ": "session", "sub": user.id, "tv": user.token_version or 0, "iat": now,
                        "exp": now + timedelta(days=s.session_days)}, s.jwt_secret, ALGO)
    response.set_cookie(COOKIE, token, max_age=s.session_days * 86400, httponly=True, secure=s.secure_cookies,
                        samesite="lax", path="/")


def clear_session(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=get_settings().secure_cookies, httponly=True, samesite="lax")


def _unauthorized() -> ApiError:
    return ApiError(401, "unauthorized", "Please sign in to continue.")


def session_claims(request: Request) -> dict | None:
    """The signed contents of the session cookie, or None. Doesn't check the database: use current_user for access."""
    try:
        payload = jwt.decode(request.cookies.get(COOKIE) or "", get_settings().jwt_secret, algorithms=[ALGO])
    except jwt.PyJWTError:
        return None
    return payload if payload.get("typ") == "session" else None


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    payload = session_claims(request)
    if payload is None:
        raise _unauthorized()
    user = db.get(User, payload.get("sub"))
    if user is None or payload.get("tv", 0) != (user.token_version or 0):  # revoked by a later password change
        raise _unauthorized()
    return user


# ── login throttling ──
class SlidingLimiter:
    """Per-key failure counter over a sliding window.

    ponytail: in-process memory — correct for a single API process; move to Redis if scaled out.
    """

    def __init__(self, limit: int, window_s: int, max_keys: int = 100_000):
        self.limit, self.window, self.max_keys = limit, window_s, max_keys
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, key: str, now: float) -> deque[float] | None:
        q = self._hits.get(key)
        while q and now - q[0] > self.window:
            q.popleft()
        if q is not None and not q:
            del self._hits[key]  # don't let one-off keys accumulate
            return None
        return q

    def retry_after(self, key: str) -> int:
        with self._lock:
            now = time.time()
            q = self._trim(key, now)
            return int(self.window - (now - q[0])) + 1 if q and len(q) >= self.limit else 0

    def acquire(self, key: str) -> int:
        """Atomically reserve one attempt. Returns 0 when reserved, else seconds until a slot frees."""
        with self._lock:
            now = time.time()
            q = self._trim(key, now)
            if q and len(q) >= self.limit:
                return int(self.window - (now - q[0])) + 1
            self._insert(key, now)
            return 0

    def release(self, key: str) -> None:
        """Give back the most recent reservation (the attempt succeeded)."""
        with self._lock:
            q = self._hits.get(key)
            if q:
                q.pop()
                if not q:
                    del self._hits[key]

    def _insert(self, key: str, now: float) -> None:
        """Caller holds the lock."""
        if len(self._hits) >= self.max_keys:  # ponytail: crude sweep under key-spraying; Redis if scaled out
            for k in list(self._hits):
                self._trim(k, now)
        self._hits[key].append(now)

    def hit(self, key: str) -> None:
        with self._lock:
            self._insert(key, time.time())

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


_s = get_settings()
# Strict limit per (account, IP): stops guessing from one place without letting a stranger lock the owner out.
login_limiter = SlidingLimiter(_s.login_max_failures, _s.login_window_s)
# Per-IP ceiling against spraying many accounts; per-account ceiling against distributed guessing (high, so a
# lockout DoS needs a large botnet).
ip_limiter = SlidingLimiter(_s.login_max_failures * 5, _s.login_window_s)
account_limiter = SlidingLimiter(_s.login_max_failures * 10, _s.login_window_s)
# Detection radar pre-checks are free for the user but cost upstream calls: 20 an hour per account.
precheck_limiter = SlidingLimiter(20, 3600)
# Map data sent by a visitor's browser (two files per analysis).
osm_upload_limiter = SlidingLimiter(60, 3600)
# Reset emails per recipient: 3 an hour, whoever asks. Over the limit, nothing is sent and the reply is unchanged.
reset_mail_limiter = SlidingLimiter(3, 3600)


@functools.cache
def _warn_hops(host: str) -> None:
    log.warning("PROXY_HOPS picked the non-public address %s: every visitor may share one login limit. "
                "Raise PROXY_HOPS to skip the proxy hops (README: Check the client address).", host)


def client_ip(request: Request) -> str:
    """Client address; IPv6 collapses to its /64, since one subscriber typically owns a whole /64.

    With PROXY_HOPS = n, the address is the n-th X-Forwarded-For entry from the right: the one the outermost of our
    proxies saw. Entries a client forges are further left and never chosen. A shorter chain than expected means the
    request did not come through those proxies, so the socket peer is used instead."""
    host = request.client.host if request.client else "unknown"
    hops = get_settings().proxy_hops
    if hops:
        chain = [h.strip() for h in ",".join(request.headers.getlist("x-forwarded-for")).split(",") if h.strip()]
        if len(chain) >= hops:
            host = chain[-hops]
            try:
                if not ipaddress.ip_address(host).is_global:  # one of our own proxies: PROXY_HOPS is too low
                    _warn_hops(host)
            except ValueError:
                pass
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return host
    if addr.version == 6 and addr.ipv4_mapped:
        return str(addr.ipv4_mapped)
    return str(ipaddress.ip_network(f"{addr}/64", strict=False)) if addr.version == 6 else host


DEVICE_COOKIE = "ambrosia_device"


def _device_key() -> str:
    return hmac.new(get_settings().jwt_secret.encode(), b"ambrosia-device-v1", hashlib.sha256).hexdigest()


def _device_claims(request: Request | None, user: User | None) -> dict | None:
    raw = request.cookies.get(DEVICE_COOKIE) if request is not None else None
    if not raw or user is None:
        return None
    try:
        claims = jwt.decode(raw, _device_key(), algorithms=[ALGO])
    except jwt.PyJWTError:
        return None
    ok = (claims.get("typ") == "device" and claims.get("sub") == user.id and claims.get("jti")
          and claims.get("tv", 0) == (user.token_version or 0))  # a password change or sign-out-everywhere revokes it
    return claims if ok else None


def remember_device(response: Response, user: User, request: Request | None = None) -> None:
    """Signed marker that this browser has signed in to the account before. Known devices count failed sign-ins in
    a bucket of their own, so an attacker flooding bad passwords can't lock the owner out of their usual devices.
    Each device keeps its random id across renewals; the account's token_version is embedded so revocation applies."""
    s = get_settings()
    now = datetime.now(UTC)
    current = _device_claims(request, user)
    jti = current["jti"] if current else secrets.token_urlsafe(12)
    token = jwt.encode({"typ": "device", "sub": user.id, "jti": jti, "tv": user.token_version or 0,
                        "iat": now, "exp": now + timedelta(days=180)}, _device_key(), ALGO)
    response.set_cookie(DEVICE_COOKIE, token, max_age=180 * 86400, httponly=True, secure=s.secure_cookies,
                        samesite="lax", path="/api/auth")


def trusted_device(request: Request, user: User | None) -> str | None:
    """This device's id if it has signed in to `user` before (and trust was not revoked since), else None."""
    claims = _device_claims(request, user)
    return claims["jti"] if claims else None


# ── quotas ──
def analyses_today(db: Session, user: User) -> int:
    """Analyses started today (UTC). Counted on the user row, so deleting analyses doesn't refund quota."""
    return user.usage_count if user.usage_day == datetime.now(UTC).date() else 0


def claim_quota(db: Session, user: User) -> bool:
    """Atomically take one unit of today's quota; False when it is used up. Safe under concurrent requests."""
    today = datetime.now(UTC).date()
    claimed = db.execute(
        update(User)
        .where(User.id == user.id,
               or_(User.usage_day.is_(None), User.usage_day != today, User.usage_count < daily_limit(user)))
        .values(usage_count=case((User.usage_day == today, User.usage_count + 1), else_=1), usage_day=today)
    ).rowcount == 1
    db.commit()
    db.refresh(user)
    return claimed


REFUND_CAP = 5  # per user per day, so no failure code, however triggered, gives unlimited free runs


def refund_capped(db: Session, user_id: str, day: date) -> bool:
    """Refund one unit unless the user already had REFUND_CAP refunds that day. One atomic UPDATE. Caller commits."""
    took = db.execute(update(User).where(User.id == user_id, or_(User.refund_day.is_(None), User.refund_day != day,
                                                                 User.refund_count < REFUND_CAP))
                      .values(refund_count=case((User.refund_day == day, User.refund_count + 1), else_=1),
                              refund_day=day)).rowcount
    if took:
        refund_quota(db, user_id, day)
    return bool(took)


def refund_quota(db: Session, user_id: str, day: date) -> None:
    """Give back one unit of `day`'s quota (no-op once the day has rolled over). The caller commits."""
    db.execute(update(User).where(User.id == user_id, User.usage_day == day, User.usage_count > 0)
               .values(usage_count=User.usage_count - 1))


def effective_plan(user: User) -> str:
    """Paid plans last until plan_expires_at; afterwards the user is back on free."""
    if user.plan != "free" and user.plan_expires_at and user.plan_expires_at < datetime.now(UTC).replace(tzinfo=None):
        return "free"
    return user.plan


def daily_limit(user: User) -> int:
    return PLAN_LIMITS.get(effective_plan(user), PLAN_LIMITS["free"])


def user_dict(db: Session, user: User) -> dict:
    expires = user.plan_expires_at.isoformat() + "Z" if user.plan_expires_at and effective_plan(user) != "free" else None
    return {"id": user.id, "email": user.email, "name": user.name, "plan": effective_plan(user),
            "plan_expires_at": expires, "auth_provider": user.auth_provider, "has_password": bool(user.password_hash),
            "created_at": user.created_at.isoformat() + "Z",
            "usage": {"analyses_today": analyses_today(db, user), "daily_limit": daily_limit(user)}}
