"""Accounts a person can manage: password change, sign out everywhere, export, delete, reset by email."""

import re

import pytest

from app.config import get_settings
from tests.conftest import signup

PW, NEW = "correct-horse-1", "battery-staple-2"


def _second_session(client):
    """Another device signed in to the same account (same cookie value copied before it changes)."""
    return dict(client.cookies)


def test_password_change_revokes_other_sessions(authed):
    other = _second_session(authed)
    r = authed.post("/api/auth/password", json={"current_password": "wrong-password-0", "new_password": NEW})
    assert r.status_code == 400 and r.json()["error"]["details"]["fields"]["current_password"]
    assert authed.post("/api/auth/password", json={"current_password": PW, "new_password": NEW}).status_code == 200
    assert authed.get("/api/auth/me").status_code == 200  # this device got a fresh session
    authed.cookies.clear()
    authed.cookies.update(other)
    assert authed.get("/api/auth/me").status_code == 401  # the old session is dead
    assert authed.post("/api/auth/login", json={"email": "ana@example.org", "password": NEW}).status_code == 200


def test_logout_everywhere(authed):
    other = _second_session(authed)
    assert authed.post("/api/auth/logout-all").status_code == 204
    authed.cookies.update(other)
    assert authed.get("/api/auth/me").status_code == 401


def test_export_contains_account_and_analyses(authed):
    r = authed.get("/api/auth/me/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["account"]["email"] == "ana@example.org" and data["analyses"] == []
    assert data["account"]["has_password"] is True and "password_hash" not in r.text and r"\$2b\$" not in r.text


def test_delete_account_needs_password_and_removes_everything(authed):
    from app.db import session_scope
    from app.models import Analysis, User
    uid = authed.get("/api/auth/me").json()["user"]["id"]
    with session_scope() as db:
        db.add(Analysis(user_id=uid, kind="risk", title="t", place_name="p", lat=0, lon=0, params={}))
    assert authed.post("/api/auth/delete-account", json={"password": "nope-nope-nope"}).status_code == 400
    assert authed.post("/api/auth/delete-account", json={"password": PW}).status_code == 204
    assert authed.get("/api/auth/me").status_code == 401
    with session_scope() as db:
        assert db.get(User, uid) is None and db.query(Analysis).filter_by(user_id=uid).count() == 0


@pytest.fixture
def mailbox(monkeypatch):
    sent = []
    s = get_settings()
    monkeypatch.setattr(s, "smtp_host", "smtp.example.org")
    monkeypatch.setattr(s, "mail_from", "Ambrosia <no-reply@example.org>")
    monkeypatch.setattr("app.services.mail.send", lambda to, subject, body: sent.append((to, body)))
    return sent


def test_password_reset_is_off_without_smtp(client):
    assert client.post("/api/auth/password-reset", json={"email": "ana@example.org"}).status_code == 404


def test_password_reset_works_once_and_does_not_reveal_accounts(client, mailbox):
    signup(client)
    client.cookies.clear()
    assert client.get("/api/auth/providers").json()["password_reset"] is True
    for email in ("ana@example.org", "nobody@example.org"):  # same answer either way
        r = client.post("/api/auth/password-reset", json={"email": email})
        assert r.status_code == 202 and r.json() == {"status": "sent_if_registered"}
    assert [to for to, _ in mailbox] == ["ana@example.org"]
    token = re.search(r"#token=(\S+)", mailbox[0][1]).group(1)
    r = client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": NEW})
    assert r.status_code == 200 and client.get("/api/auth/me").status_code == 200
    again = client.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": "another-one-3"})
    assert again.status_code == 400 and again.json()["error"]["code"] == "invalid_token"  # single use
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": "ana@example.org", "password": NEW}).status_code == 200


def test_reset_mail_is_capped_per_recipient_without_changing_the_reply(client, mailbox):
    signup(client)
    for _ in range(5):
        r = client.post("/api/auth/password-reset", json={"email": "ana@example.org"})
        assert r.status_code == 202 and r.json() == {"status": "sent_if_registered"}
    assert len(mailbox) == 3


def test_google_only_account_cannot_add_a_password_from_a_session(authed):
    from app.db import session_scope
    from app.models import User
    with session_scope() as db:
        u = db.query(User).filter_by(email="ana@example.org").one()
        u.password_hash, u.auth_provider = None, "google"
    r = authed.post("/api/auth/password", json={"new_password": NEW})
    assert r.status_code == 400 and r.json()["error"]["code"] == "password_not_set"
