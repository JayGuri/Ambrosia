"""Test setup: isolated SQLite DB, synchronous jobs, fresh tables per test."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="ambrosia-test-"))
os.environ.update({"ENV": "test", "DATABASE_URL": f"sqlite:///{(_TMP / 'test.db').as_posix()}",
                   "JWT_SECRET": "test-secret-" + "x" * 40, "CACHE_DIR": str(_TMP / "cache"),
                   "RAZORPAY_KEY_ID": "", "RAZORPAY_KEY_SECRET": "", "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": ""})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.security import (  # noqa: E402
    account_limiter,
    ip_limiter,
    login_limiter,
    osm_upload_limiter,
    precheck_limiter,
    reset_mail_limiter,
)


@pytest.fixture(autouse=True)
def _no_radar_precheck(request, monkeypatch):
    """The detection pre-check searches Planetary Computer; offline tests skip it unless they test it."""
    if not request.node.get_closest_marker("precheck"):
        from app.services.sar import run
        monkeypatch.setattr(run, "precheck", lambda params: None)


@pytest.fixture(autouse=True)
def _fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    login_limiter._hits.clear()
    ip_limiter._hits.clear()
    account_limiter._hits.clear()
    precheck_limiter._hits.clear()
    osm_upload_limiter._hits.clear()
    reset_mail_limiter._hits.clear()
    yield


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as c:
        yield c


def signup(c: TestClient, email: str = "ana@example.org", password: str = "correct-horse-1") -> dict:
    r = c.post("/api/auth/signup", json={"email": email, "password": password, "name": "Ana"})
    assert r.status_code == 201, r.text
    return r.json()["user"]


@pytest.fixture
def authed(client: TestClient) -> TestClient:
    signup(client)
    return client
