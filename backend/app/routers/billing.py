"""/api/billing — Razorpay one-time orders granting 30 days of a paid plan.

Server-side order creation + HMAC signature verification; the browser only ever sees the
public key id. Disabled (503 billing_disabled) when keys are not configured.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import PLAN_LIMITS, get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import Payment, User, utcnow
from app.security import current_user, user_dict

router = APIRouter(prefix="/billing", tags=["billing"])
PLAN_DAYS = 30
PLANS = [
    {"id": "free", "name": "Observer", "price_inr": 0, "daily_analyses": PLAN_LIMITS["free"],
     "features": ["All four analyses", f"{PLAN_LIMITS['free']} analyses per day", "Archive and PDF reports"]},
    {"id": "pro", "name": "Analyst", "price_inr": 399, "daily_analyses": PLAN_LIMITS["pro"],
     "features": [f"{PLAN_LIMITS['pro']} analyses per day", "Everything in Observer", "Priority processing queue"]},
    {"id": "enterprise", "name": "Sovereign", "price_inr": 799, "daily_analyses": PLAN_LIMITS["enterprise"],
     "features": [f"{PLAN_LIMITS['enterprise']} analyses per day", "Everything in Analyst", "Team onboarding support"]},
]
PRICES = {p["id"]: p["price_inr"] for p in PLANS}


class OrderIn(BaseModel):
    plan: Literal["pro", "enterprise"]


class VerifyIn(BaseModel):
    razorpay_order_id: str = Field(min_length=1, max_length=64)
    razorpay_payment_id: str = Field(min_length=1, max_length=64)
    razorpay_signature: str = Field(min_length=1, max_length=128)


def _require_enabled() -> None:
    if not get_settings().billing_enabled:
        raise ApiError(503, "billing_disabled", "Payments are not configured on this server.")


def signature_valid(order_id: str, payment_id: str, signature: str, secret: str) -> bool:
    expected = hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.get("/plans")
def plans() -> dict:
    return {"enabled": get_settings().billing_enabled, "plans": PLANS}


@router.post("/orders")
def create_order(body: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    _require_enabled()
    s = get_settings()
    amount = PRICES[body.plan] * 100
    try:
        r = httpx.post("https://api.razorpay.com/v1/orders", auth=(s.razorpay_key_id, s.razorpay_key_secret),
                       timeout=20, json={"amount": amount, "currency": "INR", "receipt": f"u{user.id[:8]}-{body.plan}",
                                         "notes": {"user_id": user.id, "plan": body.plan}})
        r.raise_for_status()
        order = r.json()
    except httpx.HTTPError:
        raise ApiError(502, "upstream_unavailable", "The payment provider is unavailable. Please try again.") from None
    db.add(Payment(user_id=user.id, provider_order_id=order["id"], plan=body.plan, amount=amount))
    db.commit()
    return {"order_id": order["id"], "amount": amount, "currency": "INR", "key_id": s.razorpay_key_id}


@router.post("/verify")
def verify(body: VerifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    _require_enabled()
    pay = db.scalar(select(Payment).where(Payment.provider_order_id == body.razorpay_order_id,
                                          Payment.user_id == user.id))
    if pay is None:
        raise ApiError(404, "not_found", "Order not found.")
    if not signature_valid(body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature,
                           get_settings().razorpay_key_secret):
        raise ApiError(400, "invalid_signature", "Payment could not be verified.")
    # One-time transition: only the request that flips created -> paid grants the plan.
    flipped = db.execute(update(Payment).where(Payment.id == pay.id, Payment.status != "paid")
                         .values(status="paid", provider_payment_id=body.razorpay_payment_id)).rowcount
    if flipped == 1:
        base = user.plan_expires_at if user.plan == pay.plan and user.plan_expires_at and user.plan_expires_at > utcnow() \
            else utcnow()
        user.plan, user.plan_expires_at = pay.plan, base + timedelta(days=PLAN_DAYS)
        db.commit()
    return {"user": user_dict(db, user)}
