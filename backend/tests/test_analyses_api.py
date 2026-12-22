from datetime import date, timedelta

import pytest

from app import jobs
from app.errors import AnalysisError
from tests.conftest import signup

BBOX = [68.0, 27.4, 68.4, 27.7]


def detection_payload(**over):
    p = {"place": {"name": "Larkana, Pakistan", "bbox": BBOX},
         "pre": {"start": "2022-06-01", "end": "2022-06-30"}, "post": {"start": "2022-08-25", "end": "2022-09-10"}}
    p.update(over)
    return {"kind": "detection", "params": p}


@pytest.fixture
def fake_runner(monkeypatch):
    calls = []

    def run(ctx, params):
        ctx.report("Working", 0.5)
        calls.append(params)
        return jobs.JobOutput(result={"ok": True}, headline="12 km² flooded", level="moderate",
                              files={"overlay.png": (b"\x89PNG fake", "image/png")})

    monkeypatch.setitem(jobs.RUNNERS, "detection", run)
    return calls


def test_create_runs_and_persists_result(authed, fake_runner):
    r = authed.post("/api/analyses", json=detection_payload())
    assert r.status_code == 202
    a = r.json()["analysis"]
    assert a["status"] == "succeeded" and a["level"] == "moderate" and a["result"] == {"ok": True}
    assert a["title"].startswith("Flood detection · Larkana · ") and a["title"].endswith(" 2022") and a["place"]["bbox"] == BBOX
    f = authed.get(f"/api/analyses/{a['id']}/files/overlay.png")
    assert f.status_code == 200 and f.headers["content-type"] == "image/png"
    assert authed.get("/api/auth/me").json()["user"]["usage"]["analyses_today"] == 1


def test_runner_error_marks_failed_with_code(authed, monkeypatch):
    def boom(ctx, params):
        raise AnalysisError("no_scenes", "No Sentinel-1 scenes in the 'before' window.")
    monkeypatch.setitem(jobs.RUNNERS, "detection", boom)
    a = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]
    assert a["status"] == "failed" and a["error"] == {"code": "no_scenes",
                                                       "message": "No Sentinel-1 scenes in the 'before' window."}


def test_unexpected_exception_is_contained(authed, monkeypatch):
    monkeypatch.setitem(jobs.RUNNERS, "detection", lambda ctx, p: 1 / 0)
    a = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]
    assert a["status"] == "failed" and a["error"]["code"] == "internal"
    assert "ZeroDivision" not in a["error"]["message"]


def test_other_users_analysis_is_404(client, fake_runner):
    signup(client, "one@example.org")
    aid = client.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"]
    client.cookies.clear()
    signup(client, "two@example.org")
    assert client.get(f"/api/analyses/{aid}").status_code == 404
    assert client.get(f"/api/analyses/{aid}/files/overlay.png").status_code == 404
    assert client.delete(f"/api/analyses/{aid}").status_code == 404
    assert client.get("/api/analyses").json()["items"] == []


def test_requires_auth(client):
    assert client.post("/api/analyses", json=detection_payload()).status_code == 401


@pytest.mark.parametrize("over,field", [
    ({"pre": {"start": "2022-06-01", "end": "2022-06-03"}}, "params.pre"),
    ({"post": {"start": "2022-06-10", "end": "2022-06-30"}}, "params"),
    ({"place": {"name": "Asia", "bbox": [60, 0, 120, 50]}}, "params"),
    ({"place": {"name": "Point", "bbox": [68.0, 27.0, 68.0001, 27.0001]}}, "params.place.bbox"),
    ({"pre": {"start": "2013-01-01", "end": "2013-01-20"}}, "params"),
])
def test_invalid_detection_params(authed, fake_runner, over, field):
    r = authed.post("/api/analyses", json=detection_payload(**over))
    assert r.status_code == 422
    assert any(k.startswith(field) for k in r.json()["error"]["details"]["fields"]), r.json()
    assert fake_runner == []


def test_future_window_rejected(authed, fake_runner):
    start = date.today() + timedelta(days=5)
    r = authed.post("/api/analyses", json=detection_payload(post={"start": str(start), "end": str(start + timedelta(days=10))}))
    assert r.status_code == 422


def test_quota(authed, fake_runner):
    for _ in range(10):
        assert authed.post("/api/analyses", json=detection_payload()).status_code == 202
    r = authed.post("/api/analyses", json=detection_payload())
    assert r.status_code == 429 and r.json()["error"]["code"] == "quota_exceeded"


def test_list_pagination_and_delete_cascade(authed, fake_runner):
    ids = [authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"] for _ in range(3)]
    page = authed.get("/api/analyses?limit=2").json()
    assert len(page["items"]) == 2 and page["next_before"]
    rest = authed.get(f"/api/analyses?limit=2&before={page['next_before']}").json()
    assert len(rest["items"]) == 1 and rest["next_before"] is None
    assert {i["id"] for i in page["items"] + rest["items"]} == set(ids)
    assert authed.delete(f"/api/analyses/{ids[0]}").status_code == 204
    assert authed.get(f"/api/analyses/{ids[0]}/files/overlay.png").status_code == 404
    assert len(authed.get("/api/analyses?kind=detection").json()["items"]) == 2


def test_lifeline_flood_source_validation(authed):
    r = authed.post("/api/analyses", json={"kind": "lifeline", "params": {
        "place": {"name": "Navi Mumbai", "bbox": [72.95, 18.98, 73.1, 19.12]},
        "flood": {"source": "circle", "lat": 19.03, "lon": 73.02, "radius_m": 50}}})
    assert r.status_code == 422 and any("radius_m" in k for k in r.json()["error"]["details"]["fields"])


def test_deleting_analyses_does_not_refund_quota(authed, fake_runner):
    for _ in range(10):
        aid = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"]
        authed.delete(f"/api/analyses/{aid}")
    assert authed.post("/api/analyses", json=detection_payload()).status_code == 429
    assert authed.get("/api/auth/me").json()["user"]["usage"]["analyses_today"] == 10


def test_runs_past_the_deadline_fail_at_their_next_stage(authed, fake_runner, monkeypatch):
    monkeypatch.setattr(jobs, "MAX_RUNTIME_S", -1)  # every stage report is already past the deadline
    a = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]
    assert a["status"] == "failed" and a["error"]["code"] == "timeout"
    assert not fake_runner  # stopped at its first report, before finishing


def test_restart_fails_running_jobs_and_resumes_queued_ones(authed, fake_runner):
    from app.db import session_scope
    from app.models import Analysis
    ids = [authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"] for _ in range(2)]
    with session_scope() as db:  # as if the process died: one mid-run, one still waiting in the queue
        db.get(Analysis, ids[0]).status = "running"
        db.get(Analysis, ids[1]).status = "queued"
    fake_runner.clear()
    jobs.recover_interrupted()
    died, resumed = (authed.get(f"/api/analyses/{i}").json()["analysis"] for i in ids)
    assert died["status"] == "failed" and died["error"]["code"] == "interrupted"
    assert resumed["status"] == "succeeded" and len(fake_runner) == 1


def test_paid_plans_jump_the_queue(monkeypatch):
    from app.config import get_settings
    tasks, ran = [], []

    class Pool:  # records work instead of running it, so we control when the workers pick jobs
        def submit(self, fn, *a):
            tasks.append((fn, a))

    monkeypatch.setattr(get_settings(), "env", "dev")
    monkeypatch.setattr(jobs, "_get_pool", lambda: Pool())
    monkeypatch.setattr(jobs, "execute", ran.append)
    jobs.submit("free-1", plan="free")
    jobs.submit("free-2", plan="free")
    jobs.submit("pro-1", plan="pro")
    jobs.submit("ent-1", plan="enterprise")
    for fn, a in tasks:
        fn(*a)
    assert ran == ["ent-1", "pro-1", "free-1", "free-2"]


def _usage(client) -> int:
    return client.get("/api/auth/me").json()["user"]["usage"]["analyses_today"]


def test_upstream_failures_refund_quota_but_bad_inputs_do_not(authed, monkeypatch):
    errors = iter([AnalysisError("upstream_unavailable", "Planetary Computer is down."),
                   AnalysisError("no_scenes", "No scenes cover this area."),
                   RuntimeError("a crash the input may have caused")])

    def boom(ctx, params):
        raise next(errors)

    monkeypatch.setitem(jobs.RUNNERS, "detection", boom)
    assert authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["status"] == "failed"
    assert _usage(authed) == 0  # the provider failed, not the user
    authed.post("/api/analyses", json=detection_payload())
    assert _usage(authed) == 1
    authed.post("/api/analyses", json=detection_payload())
    assert _usage(authed) == 2  # unexpected errors are not refunded: an input could trigger them on purpose


def test_refunds_are_capped_per_day(authed, monkeypatch):
    def down(ctx, params):
        raise AnalysisError("upstream_unavailable", "Planetary Computer is down.")
    monkeypatch.setitem(jobs.RUNNERS, "detection", down)
    for _ in range(jobs.REFUND_CAP + 2):
        aid = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"]
        assert authed.delete(f"/api/analyses/{aid}").status_code in (200, 204)  # deleting must not reset the cap
    assert _usage(authed) == 2  # the first REFUND_CAP outages are free, later ones count


def test_active_analyses_are_capped_per_user(authed, fake_runner):
    from app.db import session_scope
    from app.models import Analysis
    from app.routers.analyses import MAX_ACTIVE
    for _ in range(MAX_ACTIVE):
        aid = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"]
        with session_scope() as db:
            db.get(Analysis, aid).status = "queued"
    r = authed.post("/api/analyses", json=detection_payload())
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_active"
    assert _usage(authed) == MAX_ACTIVE  # the refused request spent nothing


def test_restart_refunds_interrupted_jobs(authed, fake_runner):
    from app.db import session_scope
    from app.models import Analysis
    aid = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"]
    with session_scope() as db:
        db.get(Analysis, aid).status = "running"
    jobs.recover_interrupted()
    assert _usage(authed) == 0


def test_cancel_queued_refunds_and_never_runs(authed, fake_runner):
    from app.db import session_scope
    from app.models import Analysis
    aid = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"]
    with session_scope() as db:  # as if it were still waiting for a worker
        db.get(Analysis, aid).status = "queued"
    fake_runner.clear()
    r = authed.post(f"/api/analyses/{aid}/cancel")
    assert r.status_code == 200 and r.json()["analysis"]["status"] == "cancelled"
    jobs.execute(aid)  # a worker picking it up later must skip it
    assert not fake_runner and _usage(authed) == 0
    assert authed.post(f"/api/analyses/{aid}/cancel").status_code == 409


def test_cancel_running_stops_at_next_stage(authed, monkeypatch):
    stages = []

    def run(ctx, params):
        ctx.report("Searching", 0.1)
        authed.post(f"/api/analyses/{ctx.analysis_id}/cancel")  # the owner presses Cancel mid-run
        stages.append("after cancel")
        ctx.report("Compositing", 0.5)
        stages.append("never reached")
        return jobs.JobOutput(result={}, headline="x", level="none")

    monkeypatch.setitem(jobs.RUNNERS, "detection", run)
    a = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]
    assert a["status"] == "cancelled" and stages == ["after cancel"]
    assert _usage(authed) == 1  # it ran; cancelling mid-run does not refund


def test_cancel_is_owner_only(client, authed, fake_runner):
    aid = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"]
    client.cookies.clear()
    signup(client, "other@example.org")
    assert client.post(f"/api/analyses/{aid}/cancel").status_code == 404


@pytest.mark.precheck
def test_detection_without_radar_is_refused_before_spending_quota(authed, monkeypatch, fake_runner):
    from app.services import pc
    from app.services.http import UpstreamError
    monkeypatch.setattr(pc, "search", lambda *a, **k: [])
    r = authed.post("/api/analyses", json=detection_payload())
    assert r.status_code == 422 and r.json()["error"]["code"] == "no_scenes"
    assert "reference period" in r.json()["error"]["message"]
    assert _usage(authed) == 0 and authed.get("/api/analyses").json()["items"] == []

    def down(*a, **k):
        raise UpstreamError("Planetary Computer", "HTTP 503")
    monkeypatch.setattr(pc, "search", down)  # an outage skips the check; the job reports it
    assert authed.post("/api/analyses", json=detection_payload()).status_code == 202

    from app.security import precheck_limiter
    for _ in range(precheck_limiter.limit):
        precheck_limiter.hit(authed.get("/api/auth/me").json()["user"]["id"])
    r = authed.post("/api/analyses", json=detection_payload())  # pre-checks are bounded too
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


def test_share_link_is_owner_controlled_and_revocable(authed, fake_runner):
    from tests.conftest import signup
    aid = authed.post("/api/analyses", json=detection_payload()).json()["analysis"]["id"]
    assert authed.get(f"/api/analyses/{aid}").json()["analysis"]["share_token"] is None  # private by default
    token = authed.post(f"/api/analyses/{aid}/share").json()["share_token"]
    assert authed.post(f"/api/analyses/{aid}/share").json()["share_token"] == token  # idempotent
    authed.post("/api/auth/logout")
    anon = authed.get(f"/api/shared/{token}")
    assert anon.status_code == 200 and anon.json()["analysis"]["id"] == aid
    assert "share_token" not in anon.json()["analysis"]  # readers cannot see or reuse owner fields
    f = authed.get(f"/api/shared/{token}/files/overlay.png")
    assert f.status_code == 200 and f.headers["cache-control"] == "no-store"

    signup(authed, "mallory@example.org")  # someone else cannot share or revoke it
    assert authed.post(f"/api/analyses/{aid}/share").status_code == 404
    assert authed.delete(f"/api/analyses/{aid}/share").status_code == 404
    authed.post("/api/auth/logout")
    authed.post("/api/auth/login", json={"email": "ana@example.org", "password": "correct-horse-1"})
    assert authed.delete(f"/api/analyses/{aid}/share").status_code == 204
    assert authed.get(f"/api/shared/{token}").status_code == 404
    assert authed.get(f"/api/shared/{token}/files/overlay.png").status_code == 404
    assert authed.get("/api/shared/short").status_code == 404


def test_archive_search_matches_title_and_place(authed, fake_runner):
    authed.post("/api/analyses", json=detection_payload())
    assert len(authed.get("/api/analyses", params={"q": "larkana"}).json()["items"]) == 1
    assert authed.get("/api/analyses", params={"q": "100%_"}).json()["items"] == []  # wildcards are literal


def test_shared_view_drops_links_to_other_analyses(authed, monkeypatch):
    from app.errors import redact
    from app.models import Analysis
    from app.routers.analyses import public_detail
    a = Analysis(id="x" * 36, user_id="u", kind="lifeline", title="t", place_name="p", lat=0, lon=0, status="succeeded",
                 params={"flood": {"source": "detection", "analysis_id": "secret-id"}},
                 result={"comparison": {"previous_id": "other-id", "change_pct": 5},
                         "flood_source": {"analysis_id": "other-id", "post_end": "2022-09-01"},
                         "briefing": {"headline": "h", "bullets": ["kept", "That is 5% more flooding than your previous detection"]}})
    d = public_detail(a)
    assert "secret-id" not in str(d) and "other-id" not in str(d) and "share_token" not in d
    assert d["result"]["briefing"]["bullets"] == ["kept"] and d["result"]["flood_source"]["post_end"] == "2022-09-01"
    assert a.result["comparison"]  # the stored analysis is untouched
    assert redact("/api/shared/abcDEF123_-xyz/files/flood.geojson") == "/api/shared/***/files/flood.geojson"
    assert redact("/api/analyses/1") == "/api/analyses/1"


def test_db_errors_do_not_log_share_tokens(client, monkeypatch, caplog):
    from sqlalchemy import exc

    from app.db import engine
    assert engine.hide_parameters  # bound values (tokens, emails) never appear in SQL error messages
    token = "tok_" + "s" * 30

    def broken(*a, **k):
        raise exc.OperationalError("SELECT ... WHERE share_token = ?", (token,), Exception("db down"), hide_parameters=True)
    from sqlalchemy.orm import Session
    monkeypatch.setattr(Session, "scalar", broken)
    with pytest.raises(Exception):  # noqa: B017 — the test client re-raises server errors
        client.get(f"/api/shared/{token}")
    server = [r for r in caplog.records if not r.name.startswith("httpx")]  # httpx is the test client itself
    assert server and not any(token in r.getMessage() or token in str(r.exc_info) for r in server)
