import pytest

from tests.conftest import signup


def test_health(client):
    r = client.get("/api/health/db")
    assert r.status_code == 200 and r.json()["checks"]["db"] is True


def test_health_leaves_the_database_asleep(client, monkeypatch):
    from app import main

    class Asleep:
        def connect(self):
            raise AssertionError("an uptime check must not wake the database")
    monkeypatch.setattr(main, "engine", Asleep())
    assert client.get("/api/health").json()["status"] == "ok"


def test_signup_me_logout_cycle(client):
    user = signup(client)
    assert user["plan"] == "free" and user["usage"] == {"analyses_today": 0, "daily_limit": 10}
    assert client.get("/api/auth/me").json()["user"]["email"] == "ana@example.org"
    assert client.post("/api/auth/logout").status_code == 204
    r = client.get("/api/auth/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


def test_session_cookie_flags(client):
    r = client.post("/api/auth/signup", json={"email": "b@example.org", "password": "long-enough-pw"})
    cookie = r.headers["set-cookie"].lower()
    assert "ambrosia_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie


def test_duplicate_email_conflict(client):
    signup(client)
    client.cookies.clear()
    r = client.post("/api/auth/signup", json={"email": "ANA@example.org", "password": "another-pass-9"})
    assert r.status_code == 409 and "email" in r.json()["error"]["details"]["fields"]


def test_short_password_rejected_with_field_error(client):
    r = client.post("/api/auth/signup", json={"email": "c@example.org", "password": "short"})
    body = r.json()["error"]
    assert r.status_code == 422 and body["code"] == "validation_error" and "password" in body["details"]["fields"]


def test_login_wrong_password_and_lockout(client):
    signup(client)
    client.cookies.clear()
    for _ in range(10):
        r = client.post("/api/auth/login", json={"email": "ana@example.org", "password": "wrong-password"})
        assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    r = client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_login_success_resets_and_sets_cookie(client):
    signup(client)
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"email": "Ana@Example.org", "password": "correct-horse-1"})
    assert r.status_code == 200 and "ambrosia_session" in r.headers["set-cookie"]


def test_forged_token_rejected(client):
    client.cookies.set("ambrosia_session", "a.eyJzdWIiOiJ4In0.b")
    assert client.get("/api/auth/me").status_code == 401


def test_profile_update(authed):
    r = authed.patch("/api/auth/me", json={"name": "  Ana Lima "})
    assert r.json()["user"]["name"] == "Ana Lima"


def test_google_disabled(client):
    assert client.get("/api/auth/providers").json() == {"google": False, "password_reset": False}
    assert client.get("/api/auth/google/start", follow_redirects=False).status_code == 503


def test_google_callback_rejects_bad_state(client):
    r = client.get("/api/auth/google/callback?code=x&state=y", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/login?error=oauth_failed"


def test_lockout_is_per_account_ip_pair(client):
    signup(client, "a@example.org")
    signup(client, "b@example.org")
    client.cookies.clear()
    for _ in range(10):
        client.post("/api/auth/login", json={"email": "a@example.org", "password": "wrong-password"})
    # a is locked for this IP; b still works from the same IP.
    assert client.post("/api/auth/login", json={"email": "a@example.org", "password": "correct-horse-1"}).status_code == 429
    assert client.post("/api/auth/login", json={"email": "b@example.org", "password": "correct-horse-1"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "a@example.org", "password": "correct-horse-1"}).status_code == 429


def test_ip_ceiling_across_accounts(client):
    for i in range(50):
        client.post("/api/auth/login", json={"email": f"x{i}@example.org", "password": "wrong-password"})
    r = client.post("/api/auth/login", json={"email": "fresh@example.org", "password": "wrong-password"})
    assert r.status_code == 429


def test_google_does_not_link_onto_password_account(client, monkeypatch):
    from app.config import get_settings
    from app.routers import auth as auth_router

    signup(client, "victim@example.org")
    client.cookies.clear()
    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", "cid")
    monkeypatch.setattr(s, "google_client_secret", "csecret")

    def fake_request_json(method, url, **kw):
        if "token" in url:
            return {"access_token": "t"}
        # The access token travels in a header: URLs end up in logs.
        assert kw.get("headers") == {"Authorization": "Bearer t"} and "t" not in (kw.get("params") or {}).values()
        return {"sub": "g-123", "email": "victim@example.org", "email_verified": True, "name": "V"}

    monkeypatch.setattr(auth_router, "request_json", fake_request_json)
    client.cookies.set("ambrosia_oauth_state", "st")
    r = client.get("/api/auth/google/callback?code=c&state=st", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/login?error=account_exists"
    assert "ambrosia_session" not in r.headers.get("set-cookie", "")


@pytest.mark.parametrize(("asked", "lands"), [
    ("/app/analyses/abc?x=1", "/app/analyses/abc?x=1"),
    ("https://evil.example", "/app"), ("//evil.example", "/app"), ("/app.evil", "/app"), ("/app/\\evil", "/app"), ("/app/\n", "/app"),
])
def test_google_signs_up_and_returns_to_the_page_asked_for(client, monkeypatch, asked, lands):
    from urllib.parse import parse_qs, urlsplit

    from app.config import get_settings
    from app.routers import auth as auth_router

    monkeypatch.setattr(get_settings(), "google_client_id", "cid")
    monkeypatch.setattr(get_settings(), "google_client_secret", "csecret")
    monkeypatch.setattr(auth_router, "request_json", lambda method, url, **kw: {"access_token": "t"} if "token" in url else
                        {"sub": "g-9", "email": "new@example.org", "email_verified": True, "name": "N"})
    r = client.get("/api/auth/google/start", params={"next": asked}, follow_redirects=False)
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    r = client.get("/api/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == lands
    assert client.get("/api/auth/me").json()["user"]["auth_provider"] == "google"


def test_body_limit_counts_bytes_without_content_length(client):
    def chunks():
        for _ in range(20):
            yield b"x" * 100_000

    r = client.post("/api/auth/login", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


def test_limiter_reads_do_not_grow_memory():
    from app.security import SlidingLimiter
    lim = SlidingLimiter(3, 60)
    for i in range(100):
        assert lim.retry_after(f"k{i}") == 0
    assert lim._hits == {}


def test_trusted_device_bypasses_account_ceiling_but_strangers_do_not(client):
    from app.security import account_limiter

    signup(client)  # this client now holds the device cookie
    for _ in range(account_limiter.limit):
        account_limiter.hit("email:ana@example.org")
    # Owner's device still signs in despite an exhausted account-wide counter.
    ok = client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"})
    assert ok.status_code == 200
    client.cookies.clear()
    blocked = client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"})
    assert blocked.status_code == 429


def test_acquire_is_atomic_under_threads():
    from concurrent.futures import ThreadPoolExecutor

    from app.security import SlidingLimiter
    lim = SlidingLimiter(5, 60)
    with ThreadPoolExecutor(16) as pool:
        results = list(pool.map(lambda _: lim.acquire("k"), range(200)))
    assert results.count(0) == 5


def test_ipv6_clients_share_a_slash64():
    from types import SimpleNamespace

    from app.security import client_ip
    a = client_ip(SimpleNamespace(client=SimpleNamespace(host="2001:db8:1:2::a")))
    b = client_ip(SimpleNamespace(client=SimpleNamespace(host="2001:db8:1:2:ffff::b")))
    assert a == b == "2001:db8:1:2::/64"
    assert client_ip(SimpleNamespace(client=SimpleNamespace(host="203.0.113.9"))) == "203.0.113.9"


def test_device_token_is_not_a_session(client):
    r = client.post("/api/auth/signup", json={"email": "d@example.org", "password": "long-enough-pw"})
    device = r.cookies.get("ambrosia_device") or next(c.value for c in client.cookies.jar if c.name == "ambrosia_device")
    client.cookies.clear()
    client.cookies.set("ambrosia_session", device)
    assert client.get("/api/auth/me").status_code == 401


def test_untyped_legacy_token_rejected(client):
    import jwt as pyjwt

    from app.config import get_settings
    user = signup(client)
    client.cookies.clear()
    client.cookies.set("ambrosia_session", pyjwt.encode({"sub": user["id"]}, get_settings().jwt_secret, "HS256"))
    assert client.get("/api/auth/me").status_code == 401


def test_ipv4_mapped_addresses_stay_distinct():
    from types import SimpleNamespace

    from app.security import client_ip
    a = client_ip(SimpleNamespace(client=SimpleNamespace(host="::ffff:203.0.113.9")))
    b = client_ip(SimpleNamespace(client=SimpleNamespace(host="::ffff:198.51.100.1")))
    assert a == "203.0.113.9" and b == "198.51.100.1"


def test_acquire_sweeps_expired_keys(monkeypatch):
    from app import security
    lim = security.SlidingLimiter(3, 60, max_keys=10)
    t = [1000.0]
    monkeypatch.setattr(security.time, "time", lambda: t[0])
    for i in range(10):
        lim.acquire(f"old{i}")
    t[0] += 120
    lim.acquire("new")
    assert list(lim._hits) == ["new"]


def test_language_header_is_sanitised():
    from app.services.places import language
    assert language("ur-PK,ur;q=0.9,en-US;q=0.8") == "ur-PK,ur,en-US,en"
    assert language(None) == "en"
    assert language("x" * 50 + ',"><script>') == "en"


def test_spa_is_served_with_a_content_security_policy(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text('<div id="root"></div>')
    (tmp_path / "assets" / "app.js").write_text("1")
    monkeypatch.setattr(get_settings(), "static_dir", tmp_path)
    with TestClient(create_app()) as c:
        page = c.get("/app/analyses/x")  # client route: falls back to the shell
        csp = page.headers["content-security-policy"]
        assert page.status_code == 200 and 'id="root"' in page.text
        for part in ("default-src 'self'", "frame-ancestors 'none'", "object-src 'none'", "tile.openstreetmap.org",
                     "api.cesium.com", "worker-src 'self' blob:"):
            assert part in csp, part
        script_src = next(d for d in csp.split("; ") if d.startswith("script-src"))
        assert "'unsafe-inline'" not in script_src  # injected <script> or on*= handlers never run
        assert "content-security-policy" in c.get("/assets/app.js").headers
        assert "content-security-policy" not in c.get("/api/health").headers  # /api/docs loads Swagger from a CDN


def _req(peer: str, *xff: str):
    from starlette.requests import Request
    return Request({"type": "http", "client": (peer, 1234),
                    "headers": [(b"x-forwarded-for", v.encode()) for v in xff]})


def test_proxy_hops_pick_the_address_our_edge_saw(monkeypatch):
    from app.config import get_settings
    from app.security import client_ip
    monkeypatch.setattr(get_settings(), "proxy_hops", 1)
    assert client_ip(_req("10.0.0.5", "203.0.113.9")) == "203.0.113.9"
    # A forged entry sits to the left of what the edge appended and is never chosen.
    assert client_ip(_req("10.0.0.5", "1.2.3.4, 203.0.113.9")) == "203.0.113.9"
    assert client_ip(_req("10.0.0.5", "1.2.3.4", "203.0.113.9")) == "203.0.113.9"  # header sent twice
    monkeypatch.setattr(get_settings(), "proxy_hops", 2)
    assert client_ip(_req("10.0.0.5", "1.2.3.4, 203.0.113.9, 162.158.1.1")) == "203.0.113.9"
    # Shorter chain than configured: not via our proxies, so fall back to the socket peer.
    assert client_ip(_req("198.51.100.7", "1.2.3.4")) == "198.51.100.7"
    monkeypatch.setattr(get_settings(), "proxy_hops", 0)
    assert client_ip(_req("198.51.100.7", "1.2.3.4")) == "198.51.100.7"  # default ignores the header


def test_a_caller_can_check_which_address_the_limits_use(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "proxy_hops", 2)
    r = client.get("/api/health/client", headers={"X-Forwarded-For": "1.2.3.4, 203.0.113.9, 162.158.1.1"})
    assert r.json() == {"address": "203.0.113.9", "proxy_hops": 2, "x_forwarded_for": ["1.2.3.4", "203.0.113.9", "162.158.1.1"]}


def test_trusted_device_skips_a_saturated_ip_ceiling(client):
    """If every visitor collapsed into one address bucket, owners on their usual devices must still get in."""
    from app.security import ip_limiter

    signup(client)
    for _ in range(ip_limiter.limit):
        ip_limiter.hit("testclient")
    assert client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"}).status_code == 200
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"}).status_code == 429


def test_known_device_has_its_own_failure_bucket(client):
    """Strangers sharing the owner's address (or a misattributed one) can't fill the owner's bucket."""
    signup(client)
    device = next(c.value for c in client.cookies.jar if c.name == "ambrosia_device")
    client.cookies.clear()
    for _ in range(12):  # without the cookie: fills the email|address pair
        client.post("/api/auth/login", json={"email": "ana@example.org", "password": "wrong-password"})
    assert client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"}).status_code == 429
    client.cookies.set("ambrosia_device", device)
    assert client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"}).status_code == 200


def test_proxy_hops_landing_on_a_private_hop_is_logged(monkeypatch, caplog):
    from app.config import get_settings
    from app.security import _warn_hops, client_ip
    _warn_hops.cache_clear()
    monkeypatch.setattr(get_settings(), "proxy_hops", 1)
    with caplog.at_level("WARNING", logger="app.security"):
        assert client_ip(_req("10.0.0.5", "203.0.113.9, 10.1.2.3")) == "10.1.2.3"
    assert "Raise PROXY_HOPS" in caplog.text


def test_device_trust_is_per_device_and_revoked_by_sign_out_everywhere(client):
    import jwt as pyjwt

    from app.security import _device_key

    signup(client)
    jar = lambda: next(c.value for c in client.cookies.jar if c.name == "ambrosia_device")  # noqa: E731
    first = pyjwt.decode(jar(), _device_key(), algorithms=["HS256"])["jti"]
    client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"})
    assert pyjwt.decode(jar(), _device_key(), algorithms=["HS256"])["jti"] == first  # renewal keeps the id
    stale = jar()
    assert client.post("/api/auth/logout-all").status_code == 204
    # The old device token no longer counts as known: a stranger-filled pair now blocks it like anyone else.
    client.cookies.clear()
    for _ in range(12):
        client.post("/api/auth/login", json={"email": "ana@example.org", "password": "wrong-password"})
    client.cookies.set("ambrosia_device", stale)
    assert client.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"}).status_code == 429
