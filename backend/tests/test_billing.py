import hashlib
import hmac

from app.routers.billing import signature_valid


def test_plans_public_and_disabled(client):
    body = client.get("/api/billing/plans").json()
    assert body["enabled"] is False and [p["id"] for p in body["plans"]] == ["free", "pro", "enterprise"]


def test_orders_disabled_without_keys(authed):
    r = authed.post("/api/billing/orders", json={"plan": "pro"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "billing_disabled"


def test_signature_verification():
    secret = "s3cret"
    sig = hmac.new(secret.encode(), b"order_1|pay_1", hashlib.sha256).hexdigest()
    assert signature_valid("order_1", "pay_1", sig, secret)
    assert not signature_valid("order_1", "pay_2", sig, secret)
    assert not signature_valid("order_1", "pay_1", sig, "other")


def test_verify_upgrades_plan(authed, monkeypatch):
    from app.config import get_settings
    from app.db import session_scope
    from app.models import Payment, User

    s = get_settings()
    monkeypatch.setattr(s, "razorpay_key_id", "rzp_test_x")
    monkeypatch.setattr(s, "razorpay_key_secret", "s3cret")
    with session_scope() as db:
        uid = db.query(User).one().id
        db.add(Payment(user_id=uid, provider_order_id="order_9", plan="pro", amount=39900))
    bad = authed.post("/api/billing/verify", json={"razorpay_order_id": "order_9", "razorpay_payment_id": "pay_9",
                                                   "razorpay_signature": "nope"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_signature"
    sig = hmac.new(b"s3cret", b"order_9|pay_9", hashlib.sha256).hexdigest()
    ok = authed.post("/api/billing/verify", json={"razorpay_order_id": "order_9", "razorpay_payment_id": "pay_9",
                                                  "razorpay_signature": sig})
    user = ok.json()["user"]
    assert ok.status_code == 200 and user["plan"] == "pro" and user["usage"]["daily_limit"] == 100
    assert user["plan_expires_at"]


def test_verify_is_one_time_and_bad_signature_cannot_reset(authed, monkeypatch):
    from app.config import get_settings
    from app.db import session_scope
    from app.models import Payment, User

    s = get_settings()
    monkeypatch.setattr(s, "razorpay_key_id", "rzp_test_x")
    monkeypatch.setattr(s, "razorpay_key_secret", "s3cret")
    with session_scope() as db:
        uid = db.query(User).one().id
        db.add(Payment(user_id=uid, provider_order_id="order_7", plan="pro", amount=39900))
    sig = hmac.new(b"s3cret", b"order_7|pay_7", hashlib.sha256).hexdigest()
    good = {"razorpay_order_id": "order_7", "razorpay_payment_id": "pay_7", "razorpay_signature": sig}
    first = authed.post("/api/billing/verify", json=good).json()["user"]["plan_expires_at"]
    authed.post("/api/billing/verify", json={**good, "razorpay_signature": "bad"})
    again = authed.post("/api/billing/verify", json=good).json()["user"]["plan_expires_at"]
    assert first == again  # replaying a verified payment never extends the plan twice
