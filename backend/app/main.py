"""AMBROSIA API — application factory, middleware and (in production) the built SPA."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app import jobs
from app.config import BACKEND_DIR, get_settings
from app.db import engine
from app.errors import error_body, install_error_handlers, redact
from app.routers import analyses, auth, billing, forecast, osm, places
from app.security import client_ip, osm_upload_limiter, session_claims

VERSION = "2.0.0"
# Python 3.12 does not know WebP: the files went out as text/plain, and so were gzipped for nothing.
mimetypes.add_type("image/webp", ".webp")
MAX_BODY = 1_000_000

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ambrosia")


def run_migrations() -> None:
    from alembic.config import Config

    from alembic import command

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if get_settings().env != "test":
        run_migrations()
        jobs.recover_interrupted()
    yield
    jobs.shutdown()


class BodyLimit:
    """Pure ASGI middleware: 413 once more than max_bytes of request body arrive, whatever the headers claim.
    `larger` maps a path prefix to its own limit for signed-in users' uploads. Only a few of those are held in memory at
    once, few per user and not for long, so nobody can fill the memory or keep everyone else out."""

    MAX_LARGE, MAX_LARGE_EACH, LARGE_S = 3, 2, 60

    def __init__(self, app, max_bytes: int, larger: dict[str, int] | None = None):
        self.app, self.max_bytes, self.larger = app, max_bytes, larger or {}
        self.large: list[str] = []  # the users whose large bodies are arriving now

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        max_bytes = next((n for prefix, n in self.larger.items()
                          if scope["method"] == "PUT" and scope["path"].startswith(prefix)), None)
        who = (session_claims(Request(scope)) or {}).get("sub") if max_bytes else None
        if who is None:
            return await self._limited(scope, receive, send, self.max_bytes)
        if len(self.large) >= self.MAX_LARGE or self.large.count(who) >= self.MAX_LARGE_EACH:
            return await JSONResponse(error_body("busy", "Too many uploads at once. Try again shortly."), status_code=503)(
                {"type": "http"}, None, send)
        if wait := osm_upload_limiter.acquire(who):  # counted before the body arrives, so abandoned uploads count too
            return await JSONResponse(error_body("rate_limited", f"Too many map uploads. Try again in {wait // 60 + 1} minutes."),
                                      status_code=429)({"type": "http"}, None, send)
        self.large.append(who)
        try:
            return await self._limited(scope, receive, send, max_bytes, asyncio.get_running_loop().time() + self.LARGE_S)
        finally:
            self.large.remove(who)

    async def _limited(self, scope, receive, send, max_bytes: int, deadline: float | None = None):
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared and declared.isdigit() and int(declared) > max_bytes:
            return await self._reject(send)
        # Buffer the body (bounded by max_bytes) before the app sees it, then replay it.
        body, more = bytearray(), True
        while more:
            try:
                async with asyncio.timeout_at(deadline):
                    msg = await receive()
            except TimeoutError:
                return await JSONResponse(error_body("timeout", "The upload took too long."), status_code=408)(
                    {"type": "http"}, None, send)
            if msg["type"] == "http.disconnect":
                return
            body += msg.get("body", b"")
            more = msg.get("more_body", False)
            if len(body) > max_bytes:
                return await self._reject(send)
        whole, sent = bytes(body), False
        body.clear()  # one copy, not two: a big city's roads are 14 MB

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": whole, "more_body": False}

        await self.app(scope, replay, send)

    @staticmethod
    async def _reject(send):
        await JSONResponse(error_body("payload_too_large", "Request body is too large."), status_code=413)(
            {"type": "http"}, None, send)


# Everything the SPA loads: keyless basemaps (NASA GIBS, OpenStreetMap), Cesium ion and its Bing imagery (when a
# token is set), Google
# Fonts, Razorpay Checkout. Cesium decodes with WebAssembly in blob workers ('wasm-unsafe-eval', blob: workers).
# ponytail: 'unsafe-eval' is needed by Knockout inside Cesium's Viewer widgets ((0,eval)("this") at load, bindings via
# new Function); verified in a browser. Upgrade path: CesiumWidget + named @cesium/engine imports, then drop it.
# Inline scripts stay blocked, which is what stops injected markup from running. Inline styles are allowed.
# Scheme-less tile hosts follow the page scheme: Cesium asks Bing for http tiles on an http page, https on https.
_TILES = ("https://tile.openstreetmap.org https://gibs.earthdata.nasa.gov "
          "https://api.cesium.com https://assets.ion.cesium.com *.virtualearth.net")
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-eval' 'wasm-unsafe-eval' https://checkout.razorpay.com",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' data: https://fonts.gstatic.com",
    f"img-src 'self' data: blob: {_TILES}",
    f"connect-src 'self' blob: {_TILES} https://api.razorpay.com https://lumberjack.razorpay.com "
    "https://api.open-meteo.com https://flood-api.open-meteo.com "
    "https://photon.komoot.io https://nominatim.openstreetmap.org "
    "https://overpass-api.de https://overpass.kumi.systems",
    "worker-src 'self' blob:",
    "frame-src https://api.razorpay.com https://checkout.razorpay.com",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
])


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="AMBROSIA API", version=VERSION, lifespan=lifespan,
                  docs_url=None if s.env == "prod" else "/api/docs",
                  openapi_url=None if s.env == "prod" else "/api/openapi.json", redoc_url=None)
    install_error_handlers(app)
    app.add_middleware(BodyLimit, max_bytes=MAX_BODY, larger={"/api/osm/": osm.MAX_GZIP})
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(CORSMiddleware, allow_origins=[s.frontend_url.rstrip("/")], allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        response = await call_next(request)
        ms = (time.perf_counter() - t0) * 1000
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if s.env == "prod":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if not request.url.path.startswith("/api"):  # the app shell and its assets; /api/docs uses a CDN
            response.headers["Content-Security-Policy"] = CSP
        if request.url.path.startswith("/api") and request.url.path != "/api/health":
            log.info("%s %s %s %.0fms rid=%s", request.method, redact(request.url.path), response.status_code, ms, rid)
        return response

    @app.get("/api/health/client", tags=["meta"])
    def health_client(request: Request) -> dict:
        """The caller's own address as sign-in limits see it, to check PROXY_HOPS after deploying (README)."""
        chain = [h.strip() for h in ",".join(request.headers.getlist("x-forwarded-for")).split(",") if h.strip()]
        return {"address": client_ip(request), "proxy_hops": get_settings().proxy_hops, "x_forwarded_for": chain}

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        """Is the web server up? Hosts and uptime monitors call this all day, so it must not touch the database: Neon's
        free plan allows about 400 waking hours a month, and one query every few minutes keeps it awake."""
        return {"status": "ok", "version": VERSION}

    @app.get("/api/health/db", tags=["meta"])
    def health_db() -> dict:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception:  # noqa: BLE001 — health must never raise
            db_ok = False
        return {"status": "ok" if db_ok else "degraded", "version": VERSION, "checks": {"db": db_ok}}

    for r in (auth.router, places.router, analyses.router, analyses.shared_router, forecast.router, billing.router, osm.router):
        app.include_router(r, prefix="/api")

    if s.static_dir and Path(s.static_dir, "index.html").exists():
        _mount_spa(app, Path(s.static_dir), s.frontend_url.rstrip("/"))
    return app


# Client routes the SPA renders; any other path gets the app's 404 view with a real 404 status.
SPA_ROUTES = re.compile(
    r"^(|login|signup|forgot-password|reset-password|privacy|terms|methodology|app(/.*)?|s/[A-Za-z0-9_-]+)/?$")
PUBLIC_PAGES = ("", "methodology", "privacy", "terms", "signup", "login")
IMMUTABLE = "public, max-age=31536000, immutable"  # Vite's /assets files carry a content hash in the name


def _mount_spa(app: FastAPI, root: Path, origin: str) -> None:
    """Serve the built frontend; client routes fall back to index.html, with caching suited to each file."""
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")
    static = StaticFiles(directory=root)
    html = (root / "index.html").read_text(encoding="utf-8").replace("__ORIGIN__", origin)

    @app.middleware("http")
    async def asset_cache(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/assets/") and response.status_code == 200:
            response.headers["Cache-Control"] = IMMUTABLE
        return response

    @app.get("/robots.txt", include_in_schema=False)
    def robots():
        return PlainTextResponse(
            "User-agent: *\nAllow: /\nDisallow: /app\nDisallow: /s/\nDisallow: /reset-password\n\n"
            f"Sitemap: {origin}/sitemap.xml\n")

    @app.get("/sitemap.xml", include_in_schema=False)
    def sitemap():
        urls = "".join(f"<url><loc>{origin}/{p}</loc></url>" for p in PUBLIC_PAGES)
        body = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
        return Response(body, media_type="application/xml")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str, request: Request):
        if path.startswith("api/"):
            return JSONResponse(error_body("not_found", "No such endpoint."), status_code=404)
        candidate = (root / path).resolve()
        if path and candidate.is_file() and root.resolve() in candidate.parents:
            # Cesium, poster, frames: no hash in the name, so check daily; unchanged files answer 304 with no body.
            response = static.file_response(candidate, candidate.stat(), request.scope)
            response.headers["Cache-Control"] = "public, max-age=86400"
            return response
        return Response(html, status_code=200 if SPA_ROUTES.match(path) else 404,
                        media_type="text/html", headers={"Cache-Control": "no-cache"})


app = create_app()
