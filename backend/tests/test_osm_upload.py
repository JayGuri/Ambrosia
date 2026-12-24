"""Map data downloaded by the visitor's browser: used for that visitor only, checked, and never required."""

import gzip
import json

import pytest

from app.services import lifeline, osm
from tests.conftest import signup
from tests.test_lifeline import mirrors as mirrors
from tests.test_lifeline import payload, street_grid  # noqa: F401

STEP = 0.001
FLOOD = {"source": "circle", "lat": 19.003, "lon": 73.003, "radius_m": 240}


def grid_elements(n=7):
    pid = lambda r, c: r * n + c + 1  # noqa: E731
    nodes = [{"type": "node", "id": pid(r, c), "lon": 73 + c * STEP, "lat": 19 + r * STEP} for r in range(n) for c in range(n)]
    ways = [{"type": "way", "id": 100 + k, "nodes": line, "tags": {"highway": "residential"}} for k, line in enumerate(
        [[pid(r, c) for c in range(n)] for r in range(n)] + [[pid(r, c) for r in range(n)] for c in range(n)])]
    return ways + nodes


HOSPITAL = [{"type": "node", "id": 5, "lat": 19.006, "lon": 73.003, "tags": {"amenity": "hospital", "name": "North Hospital"}}]
pack = lambda elements: gzip.compress(json.dumps({"elements": elements}).encode())  # noqa: E731


def send(client, body, items):
    todo = client.post("/api/osm/queries", json=body).json()["queries"]
    return [client.put(f"/api/osm/{q['key']}", content=pack(e), headers={"Content-Type": "application/gzip"}).status_code
            for q, e in zip(todo, items, strict=True)]


@pytest.fixture
def no_mirrors(mirrors):  # noqa: F811
    import httpx
    asked = mirrors(lambda url: httpx.Response(504))
    return asked


def test_an_analysis_uses_what_the_browser_sent_and_says_so(client, no_mirrors):
    signup(client, "one@example.org")
    assert send(client, payload(FLOOD), [grid_elements(), HOSPITAL]) == [204, 204]
    a = client.post("/api/analyses", json=payload(FLOOD)).json()["analysis"]
    assert a["status"] == "succeeded", a.get("error")
    assert a["result"]["map_from_browser"] is True and osm.BROWSER_MAP in a["result"]["briefing"]["caveats"]
    assert [f["name"] for f in a["result"]["facilities"]] == ["North Hospital"] and no_mirrors == []


def test_one_users_upload_never_reaches_another(client, no_mirrors, monkeypatch):
    signup(client, "one@example.org")
    send(client, payload(FLOOD), [grid_elements(), HOSPITAL])
    client.post("/api/auth/logout")
    signup(client, "two@example.org")
    real = osm.overpass
    monkeypatch.setattr(osm, "overpass", lambda q, **kw: real(q, **{**kw, "budget": 0.2}))
    a = client.post("/api/analyses", json=payload(FLOOD)).json()["analysis"]
    assert a["status"] == "failed" and a["error"]["code"] == "upstream_unavailable" and no_mirrors


def test_a_bad_upload_is_dropped_and_the_server_downloads_the_data_itself(client, mirrors):  # noqa: F811
    import httpx
    signup(client, "one@example.org")
    send(client, payload(FLOOD), [[{"type": "node", "id": "?", "lat": 1, "lon": 2}], [{"type": "node", "id": 1, "lat": "x", "lon": 2}]])
    replies = [grid_elements(), HOSPITAL]
    asked = mirrors(lambda url: httpx.Response(200, json={"elements": replies.pop(0)}))
    a = client.post("/api/analyses", json=payload(FLOOD)).json()["analysis"]
    assert a["status"] == "succeeded" and a["result"]["map_from_browser"] is False and len(asked) == 2
    # What the server fetched itself is trusted, so the next visitor's browser has nothing to download.
    assert client.post("/api/osm/queries", json=payload(FLOOD)).json()["queries"] == []


def test_upload_limits(client, no_mirrors, monkeypatch):
    from app.routers import osm as route
    key, gz = "a" * 40, {"Content-Type": "application/gzip"}
    assert client.put(f"/api/osm/{key}", content=pack([]), headers=gz).status_code == 401
    signup(client, "one@example.org")
    assert client.put("/api/osm/..%2f..%2fetc", content=pack([]), headers=gz).status_code in (404, 422)
    assert client.put(f"/api/osm/{key}", content=b"not gzip", headers=gz).status_code == 422
    assert client.put(f"/api/osm/{key}", content=pack([1] * 999)[:-20], headers=gz).status_code == 422
    monkeypatch.setattr(route, "MAX_JSON", 1 << 20)
    assert client.put(f"/api/osm/{key}", content=gzip.compress(b" " * (5 << 20)), headers=gz).status_code == 413  # a zip bomb
    assert client.put(f"/api/osm/{key}", content=b"0" * (route.MAX_GZIP + 1), headers=gz).status_code == 413
    assert client.post("/api/osm/queries", content=b"0" * 1_100_000).status_code == 413  # only uploads get the higher limit
    folder = osm.visitor_file("x", key).parent
    assert not folder.exists() or not list(folder.iterdir())


def test_old_uploads_are_cleared_away(client, no_mirrors, monkeypatch):
    signup(client, "one@example.org")
    for i in range(osm.VISITOR_FILES_EACH + 5):
        assert client.put(f"/api/osm/{i:040x}", content=pack([]), headers={"Content-Type": "application/gzip"}).status_code == 204
    folder = osm.visitor_file("x", "y").parent
    assert len(list(folder.iterdir())) == osm.VISITOR_FILES_EACH
    monkeypatch.setattr(osm, "VISITOR_BYTES", 40)  # each file here is 16 bytes
    osm.prune_visitor_files()
    assert len(list(folder.iterdir())) == 2


def test_one_users_files_cannot_push_out_anothers(no_mirrors, monkeypatch):
    import os
    monkeypatch.setattr(osm, "VISITOR_BYTES_EACH", 200)
    monkeypatch.setattr(osm, "VISITOR_BYTES", 300)
    files = [osm.visitor_file("bob", "0"), *(osm.visitor_file("ana", str(i)) for i in range(5))]  # bob's is the oldest
    files[0].parent.mkdir(parents=True)
    now = osm.time.time()
    for i, f in enumerate(files):
        f.write_bytes(b"0" * 100)
        os.utime(f, (now - 60 + i,) * 2)
    osm.prune_visitor_files()
    assert [f.name for f in files if f.exists()] == ["bob-0.json", "ana-3.json", "ana-4.json"]


def test_too_many_roads_is_explained_and_not_retried(client, no_mirrors, monkeypatch):
    from app.services import roads
    monkeypatch.setattr(roads, "MAX_POINTS", 10)
    signup(client, "one@example.org")
    send(client, payload(FLOOD), [grid_elements(), HOSPITAL])
    a = client.post("/api/analyses", json=payload(FLOOD)).json()["analysis"]
    assert a["error"]["code"] == "too_many_roads" and no_mirrors == []


def test_large_uploads_need_a_session_take_turns_and_time_out():
    import asyncio

    from fastapi import Response

    from app.main import BodyLimit
    from app.models import User
    from app.security import issue_session, osm_upload_limiter

    def cookie(uid):
        r = Response()
        issue_session(r, User(id=uid, token_version=0))
        return r.headers["set-cookie"].split(";")[0].encode()

    async def app(scope, receive, send):
        await receive()
        await send({"type": "http.response.start", "status": 204, "headers": []})

    async def put(limit, receive, who=None):
        sent = []

        async def send(m):
            sent.append(m)
        await limit({"type": "http", "method": "PUT", "path": "/api/osm/x", "headers": [(b"cookie", cookie(who))] if who else []}, receive, send)
        return sent[0]["status"]

    async def big():
        return {"type": "http.request", "body": b"0" * 500, "more_body": False}

    async def never():
        await asyncio.sleep(60)

    async def scenario():
        limit = BodyLimit(app, 100, {"/api/osm/": 1000})
        limit.LARGE_S = 0.3
        assert await put(limit, big) == 413 and await put(limit, big, "ana") == 204
        slow = [asyncio.create_task(put(limit, never, "ana")) for _ in range(2)]
        await asyncio.sleep(0.05)
        assert await put(limit, big, "ana") == 503 and await put(limit, big, "bob") == 204  # ana can't crowd bob out
        assert [await t for t in slow] == [408, 408] and limit.large == []
        while not osm_upload_limiter.acquire("ana"):  # the two abandoned uploads were counted too
            pass
        assert await put(limit, big, "ana") == 429 and await put(limit, big, "bob") == 204

    asyncio.run(scenario())


def test_queries_match_what_the_analysis_asks(client, no_mirrors):
    signup(client, "one@example.org")
    got = client.post("/api/osm/queries", json=payload(FLOOD)).json()["queries"]
    bbox = payload(FLOOD)["params"]["place"]["bbox"]
    assert [q["query"] for q in got] == [lifeline.network_query(bbox), lifeline.facilities_query(bbox, ["hospital"])]
    risk = {"kind": "risk", "params": {"place": {"name": "G", "bbox": [73, 19, 73.5, 19.5]}}}
    assert ["hospital" in q["query"] for q in client.post("/api/osm/queries", json=risk).json()["queries"]] == [True]
