"""Serving the built frontend: caching, real 404s, robots/sitemap, gzip, and API docs off in prod."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import get_settings


@pytest.fixture
def spa(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1);" * 200)
    (tmp_path / "poster.jpg").write_bytes(b"\xff\xd8jpeg")
    (tmp_path / "index.html").write_text('<meta property="og:image" content="__ORIGIN__/poster.jpg" />')

    def build(env="test"):
        monkeypatch.setenv("STATIC_DIR", str(tmp_path))
        monkeypatch.setenv("FRONTEND_URL", "https://ambrosia.example/")
        monkeypatch.setenv("ENV", env)
        get_settings.cache_clear()
        return TestClient(main.create_app())

    yield build
    get_settings.cache_clear()


def test_hashed_assets_are_immutable_and_gzipped(spa):
    r = spa().get("/assets/index-abc123.js", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["cache-control"] == main.IMMUTABLE
    assert r.headers["content-encoding"] == "gzip"


def test_index_is_revalidated_and_gets_absolute_og_image(spa):
    r = spa().get("/methodology")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"
    assert 'content="https://ambrosia.example/poster.jpg"' in r.text


@pytest.mark.parametrize("path", ["/", "/app", "/app/report/123", "/s/abcdefghijklmnopqrstu", "/reset-password"])
def test_client_routes_are_200(spa, path):
    assert spa().get(path).status_code == 200


def test_unknown_paths_get_a_real_404_with_the_app_view(spa):
    r = spa().get("/no-such-page")
    assert r.status_code == 404
    assert "og:image" in r.text


def test_other_static_files_cache_for_a_day(spa):
    c = spa()
    r = c.get("/poster.jpg")
    assert r.headers["cache-control"] == "public, max-age=86400"
    again = c.get("/poster.jpg", headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and not again.content


def test_webp_is_served_as_an_image_and_not_gzipped(spa, tmp_path):
    (tmp_path / "frame.webp").write_bytes(b"RIFF" + b"\0" * 4000)
    r = spa().get("/frame.webp", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-type"] == "image/webp" and "content-encoding" not in r.headers


def test_robots_and_sitemap_use_the_public_origin(spa):
    c = spa()
    robots = c.get("/robots.txt").text
    assert "Disallow: /app" in robots and "Disallow: /s/" in robots
    assert "Sitemap: https://ambrosia.example/sitemap.xml" in robots
    sm = c.get("/sitemap.xml")
    assert sm.headers["content-type"].startswith("application/xml")
    assert "<loc>https://ambrosia.example/methodology</loc>" in sm.text
    assert "/app" not in sm.text


def test_api_docs_off_in_prod(spa):
    assert spa("prod").get("/api/docs").status_code == 404
    assert spa("prod").get("/api/openapi.json").status_code == 404
    assert spa().get("/api/docs").status_code == 200
