# One image: the FastAPI backend serving the built SPA from /app/static.
# Build:  docker build -t ambrosia .        (optional: --build-arg VITE_CESIUM_TOKEN=...)
# Run:    docker compose up                 (see docker-compose.yml)

FROM node:20-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Public, domain-restricted browser token (it ships inside the JS bundle); build stage only.
ARG VITE_CESIUM_TOKEN=""
# Optional public contact address shown in the footer and on sign-in (Render passes env vars as build args).
ARG VITE_CONTACT_EMAIL=""
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# glibc keeps up to 8 heaps per core for threads and rarely gives them back; two keeps a 512 MB host inside its limit.
ENV MALLOC_ARENA_MAX=2
WORKDIR /app
# The geospatial wheels bundle GDAL/GEOS/PROJ; rasterio's GDAL still links the system libexpat.
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/ ./
COPY --from=web /web/dist ./static
RUN useradd --system --uid 10001 --home-dir /app ambrosia && mkdir -p /data && chown ambrosia /data
USER ambrosia

ENV ENV=prod STATIC_DIR=/app/static CACHE_DIR=/data/cache DATABASE_URL=sqlite:////data/ambrosia.db
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8000')}/api/health\", timeout=4)"
# Client addresses behind a proxy come from PROXY_HOPS (see app/security.py client_ip); uvicorn trusts only localhost.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
