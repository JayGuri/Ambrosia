# AMBROSIA — Architecture

_Living document. The API contract in §4 is the agreement between backend and frontend; change it here first._

## 1. Shape

```
Browser ── React SPA (Vite) ──/api──▶ FastAPI "ambrosia" (one process)
                                        ├─ auth        cookie JWT, Google OAuth
                                        ├─ places      Photon + Nominatim, cached
                                        ├─ analyses    job runner: detection | forecast | risk | lifeline
                                        │    ├─ sar/       Sentinel-1 RTC change detection   ← Planetary Computer STAC
                                        │    ├─ forecast/  calibrated flood-probability model ← Open-Meteo (ERA5, forecast, GloFAS)
                                        │    ├─ risk       unit hazard × exposure × vulnerability ← geoBoundaries / OSM admin, Cop-DEM, WorldCover, JRC GSW, HRSL
                                        │    └─ lifeline   road-network accessibility + roads to reopen first (NumPy arrays + SciPy Dijkstra) ← OSM via Overpass
                                        ├─ billing     Razorpay orders + signature verification, plan quotas
                                        └─ SQLAlchemy ─▶ SQLite (dev/test) | PostgreSQL (prod)
```

**One deployable** (a Docker image where FastAPI serves the built SPA) and **one database**. The hackathon's five services and three databases were the main source of integration failure. Each analysis module is a plain Python package with no web imports, so it can be split into its own service later without a rewrite.

## 2. Key decisions

| # | Decision | Rejected | Reason |
|---|---|---|---|
| D1 | Modular monolith (FastAPI) | 4 HF Spaces + Vercel | One contract, auth, DB and deploy; the split is what caused the mock fallbacks |
| D2 | Microsoft Planetary Computer for SAR/terrain/land cover/water | Google Earth Engine | Same Sentinel-1 data, anonymous SAS tokens, runs anywhere with no credentials |
| D3 | Forecast model trained on **GDACS flood events** (real labels) with Open-Meteo ERA5 + GloFAS features; scikit-learn gradient boosting + calibration | Keep LSTM | Old labels were synthetic. Daily tabular features need no sequence model; GBM trains in seconds on CPU and is explainable |
| D4 | Risk = transparent index over real OSM admin units | Point system on invented districts | No ground-truth "risk" labels exist; an honest index with visible drivers beats an unvalidated model |
| D5 | In-process job runner (`ThreadPoolExecutor` fed from a plan-priority heap: enterprise → pro → free, FIFO within a plan), job state in the DB, soft 15-min cap checked at each stage report | Celery + Redis | Jobs take 10 s–5 min at low volume; DB state survives polling and restarts (running → `interrupted`, queued → resumed). Ceiling: one API process; upgrade by moving `jobs.submit` to a queue |
| D6 | JWT in an **httpOnly, SameSite=Lax** cookie; same-origin SPA (Vite proxy in dev, FastAPI serves the SPA in prod) | JWT in localStorage | XSS cannot steal it; no tokens in URLs; SameSite blocks cross-site POSTs |
| D7 | SQLAlchemy 2 + Alembic; SQLite default, Postgres via `DATABASE_URL` | MongoDB | Relational ownership (user → analyses), migrations, zero-setup dev |
| D8 | Deterministic briefing generated from computed numbers, with caveats | LLM narrative | No hallucinated figures; works with no keys. An LLM rewrite would have to be rejected whenever it introduces a number absent from the source; not built |
| D9 | **No mock data anywhere.** A failure is shown as a failure with its reason and a retry. | "Simulated" fallbacks | Honesty is a product requirement |
| D10 | Every upstream call is budgeted: our own Overpass client rotates three mirrors within a time budget; `services/roads.py` reads the reply one element at a time into flat arrays and routes with SciPy | OSMnx (download and graph) | OSMnx retries 429/502/504 forever, which hung jobs; and its graph of Greater Mumbai took 1.4 GB, which would kill a 512 MB server. Distances are identical |
| D12 | The visitor's browser downloads OSM roads and places and uploads them (`PUT /api/osm/{key}`); kept for that user only, size-, count- and time-limited, parsed defensively, noted in the report. The server's own download is the fallback | Server only | Overpass rations by address and free hosts share one: 1 to 5 s from a browser, minutes from the server |
| D11 | Analyses clip to the place's real outline (Nominatim polygon, validated) when one exists, not its bounding box | bbox only | A district's bbox can be 2× its area; counts must be inside the place |

## 3. Data sources (free and keyless unless noted)

| Source | Use | Access |
|---|---|---|
| Planetary Computer `sentinel-1-rtc` | VV backscatter, pre/post composites | STAC + SAS token |
| Planetary Computer `jrc-gsw` | Permanent water (occurrence) | STAC |
| Planetary Computer `cop-dem-glo-30/90` | Slope mask, low-lying share | STAC |
| Planetary Computer `esa-worldcover` | Built-up share | STAC |
| Meta HRSL global VRT (AWS open data) | Population, summed onto the analysis grid | `/vsicurl/` VRT, 1 arcsec |
| geoBoundaries gbOpen | Admin units for risk (finest ADM1–3 level with ≤ 40 units) | REST, simplified GeoJSON |
| Open-Meteo archive (ERA5) | Training features, climatology | REST |
| Open-Meteo forecast | Next 7–16 days precipitation, soil moisture. Fetched by the visitor's browser (`frontend/src/lib/weather.js`), because hosts on shared IPs exhaust the free quota; the server checks ranges and falls back to its own request | REST |
| Open-Meteo Flood API (GloFAS) | River discharge forecast + reanalysis | REST |
| GDACS events API | Flood ground truth for training | REST |
| Photon / Nominatim / Overpass (OSM) | Search as you type (Photon, asked by the visitor's browser, then by the server), outlines (Nominatim, by the browser, then by the server); Accept-Language forwarded; fallback admin units, facilities, roads (Overpass, asked by the browser, then by the server) | REST (UA, cache, 5 Overpass addresses) |
| Razorpay *(keys)* | Paid plans | `RAZORPAY_KEY_ID/SECRET`, server-side only |
| Google OAuth *(keys)* | Social login | `GOOGLE_CLIENT_ID/SECRET` |

## 4. API contract (v1)

Base path `/api`. JSON. Session cookie `ambrosia_session`. Everything except `health`, `auth/*`, `billing/plans` and `forecast/model` requires a session, else `401`.

**Error shape (all non-2xx):** `{"error": {"code": "snake_case", "message": "Human sentence.", "details": object|null}}`
HTTP codes: `unauthorized`, `invalid_credentials`, `not_found`, `validation_error` (422, `details.fields: {field: msg}`), `payload_too_large` (413, body > 1 MB), `rate_limited` (429 + `Retry-After`), `quota_exceeded` (429), `model_unavailable` (503, forecast refused before queuing, quota untouched), `provider_disabled` / `billing_disabled` (503), `upstream_unavailable` (502/503), `conflict` (409), `invalid_signature` (400), `internal` (500).
Analysis failure codes (in `analysis.error.code`): `no_scenes`, `no_coverage` (detection) · `no_units` (risk) · `bad_flood_source`, `hub_flooded`, `no_facilities`, `no_roads`, `too_many_roads` (lifeline) · `upstream_unavailable`, `timeout`, `interrupted`, `internal`, `unsupported`.
OAuth redirects: `/login?error=oauth_failed|account_exists` (an email that already has a password or another Google account is never auto-linked).

### Types

```ts
User   = { id, email, name: string|null, plan: "free"|"pro"|"enterprise" /*effective: expired paid → free*/,
           plan_expires_at: ISO8601|null, auth_provider: "local"|"google",
           created_at: ISO8601, usage: { analyses_today: number, daily_limit: number } }
BBox   = [west, south, east, north]
Place  = { name, display_name, lat, lon, bbox: BBox, kind: string, osm_type: string|null, osm_id: number|null,
           area_km2: number|null, boundary: GeoJSON.Geometry|null }        // boundary simplified
// Area params accept place.boundary: (Multi)Polygon, ≤ 5,000 coordinates, valid, intersecting bbox; anything else
// is dropped (non-polygons) or rejected (422). Size limits use the bbox: detection 25,000 · risk 400,000 · lifeline 3,600 km².
AnalysisKind   = "detection"|"forecast"|"risk"|"lifeline"
AnalysisStatus = "queued"|"running"|"succeeded"|"failed"
Level  = "none"|"low"|"moderate"|"high"|"severe"                           // one severity scale app-wide
AnalysisSummary = { id, kind, status, title, place: {name, lat, lon, bbox},
                    headline: string|null, level: Level|null, created_at, finished_at|null }
Analysis = AnalysisSummary & { params, stage: string|null, progress: number /*0..1*/,
                               error: {code, message}|null, result: object|null }
Briefing = { source: "rules"|"llm", headline: string, bullets: string[], caveats: string[] }
```

### Endpoints

| Method | Path | Input | Output |
|---|---|---|---|
| GET | `/health` | — | `{status:"ok", version}`; never touches the database, so uptime checks don't keep Neon awake |
| GET | `/health/db` | — | `{status:"ok"|"degraded", version, checks:{db:bool}}` |
| POST | `/osm/queries` | an analysis request | `{queries:[{key, query}]}`: Overpass queries for the browser to run; empty when the server already has them |
| PUT | `/osm/{key}` | gzipped Overpass reply, ≤ 16 MB (160 MB unpacked) | `204` |
| GET | `/auth/providers` | — | `{google: bool}` |
| POST | `/auth/signup` | `{email, password (≥10 chars), name?}` | `201 {user}` + cookie · `409 conflict` |
| POST | `/auth/login` | `{email, password}` | `{user}` + cookie · `401 invalid_credentials` · `429` per email+IP (10 / 15 min), per IP (50; IPv6 by /64) and per account (100, skipped for a signed trusted-device cookie) |
| POST | `/auth/logout` | — | `204`, cookie cleared |
| GET | `/auth/me` | — | `{user}` |
| PATCH | `/auth/me` | `{name}` | `{user}` |
| GET | `/auth/google/start` | — | 302 to Google (state cookie) · `503` if unconfigured |
| GET | `/auth/google/callback` | `code, state` | 302 → `/app`, or `/login?error=oauth_failed` |
| GET | `/places/search` | `q` (2–200), `limit` ≤ 8 | `{items: Place[]}` |
| GET | `/places/reverse` | `lat, lon` | `{place: Place}` |
| POST | `/analyses` | `{kind, params}` | `202 {analysis}` · `429 quota_exceeded` (atomic daily counter; deleting does not refund) · `503 model_unavailable` · `422` |
| GET | `/analyses` | `kind?, status?, limit≤50, before?` | `{items: AnalysisSummary[], next_before: string|null}` |
| GET | `/analyses/{id}` | — | `{analysis}` (owner only; others → 404) |
| DELETE | `/analyses/{id}` | — | `204` |
| GET | `/analyses/{id}/files/{name}` | — | PNG / GeoJSON bytes |
| GET | `/forecast/model` | — | `model_card.json` written by `ml/train.py` (metrics, baselines, calibration table, limitations) · `503 model_unavailable` |
| GET | `/billing/plans` | — | `{enabled, plans:[{id, name, price_inr, daily_analyses, features:string[]}]}` |
| POST | `/billing/orders` | `{plan:"pro"|"enterprise"}` | `{order_id, amount, currency, key_id}` · `503 billing_disabled` |
| POST | `/billing/verify` | `{razorpay_order_id, razorpay_payment_id, razorpay_signature}` | `{user}` · `400 invalid_signature`. One-time: an atomic `created → paid` update grants 30 days of the plan; replays grant nothing |

Clients poll `GET /analyses/{id}` every 2 s while it is `queued|running`.

### Params & results

**detection** (Sentinel-1 change detection)
```ts
params = { place:{name, bbox, boundary?}, pre:{start, end}, post:{start, end} }
  // each window 6–60 days; pre.end < post.start; post.end ≤ today; bbox ≤ 25,000 km² → else 422
DetectionResult = {
  stats: { aoi_km2, flood_km2, flood_pct, permanent_water_km2, resolution_m, scenes_pre, scenes_post,
           threshold_db, threshold_method: "otsu"|"fixed" },
  severity: Level, confidence: { level: "low"|"medium"|"high", reasons: string[] },
  depth_proxy: { mean_db_drop, p95_db_drop, category: "shallow"|"moderate"|"deep" },
  patches: [{ id, area_km2, lat, lon, level }],                 // top 25
  flood_geojson_file: "flood.geojson",                          // FeatureCollection (Multi)Polygons, simplified
  overlay: { file: "overlay.png", bbox: BBox },                 // RGBA for Cesium SingleTileImageryProvider
  panel_file: "panel.png",                                      // pre | post | change | flood
  briefing: Briefing,
  comparison: { previous_id, previous_flood_km2, change_pct } | null
}
```

**forecast** (next 7 days)
```ts
params = { place:{name, lat, lon} }
ForecastResult = {
  days: [{ date, probability /*calibrated*/, level, precip_mm, precip_72h_mm, soil_moisture,
           discharge_m3s|null, discharge_ratio|null /*÷ local median*/ }],
  peak: { date, probability, level },
  drivers: [{ feature, label, value, unit, percentile /*0..100 vs the training set's non-flood days*/, direction:"up"|"down" }],
  // drivers = one-at-a-time ablation of the explainable features at the peak day
  river: { has_river: boolean, discharge_p95_m3s: number|null },
  model: { version, roc_auc, pr_auc },
  briefing: Briefing
}
```

**risk** (district ranking)
```ts
params = { place:{name, bbox, boundary?, osm_type?, osm_id?} }
RiskResult = { admin_level, unit_label, boundary_source: "geoBoundaries"|"OpenStreetMap"|"grid",
               districts_file: "districts.geojson", districts: DistrictRisk[] /*score desc*/,
               weights:{hazard, exposure, vulnerability}, flood_source?: {analysis_id, post_end}, briefing: Briefing }
// flood_source: the user's newest succeeded detection overlapping the place; flooded_pct is reported, not scored
DistrictRisk = { id, name, score /*0..100*/, level, hazard, exposure, vulnerability /*0..1*/, population, area_km2,
                 low_lying_pct, steep_pct, built_pct, water_recurrence_pct, rain_72h_mm, hospitals|null, flooded_pct|null,
                 drivers: string[] }
```

**lifeline** (road access to critical facilities)
```ts
params = { place:{name, bbox, boundary?},
           flood: {source:"detection", analysis_id} | {source:"circle", lat, lon, radius_m /*100–20000*/},
           hub?: {lat, lon}, facility_types: ("hospital"|"clinic"|"school"|"fire_station"|"police"|"shelter")[] }
LifelineResult = {
  hub: {lat, lon, snapped: true, moved_km /*>0 when a defaulted, flooded hub moved to the nearest dry road*/},
  summary: { total, accessible, limited, cut_off, roads_blocked_km },
  facilities: [{ id, name, type, lat, lon, status:"accessible"|"limited"|"cut_off",
                 baseline_m|null, crisis_m|null, detour_factor|null }],
  reopen: [{ rank, roads: string[], flooded_m, lat, lon, reconnects:[{id, name, type}] }],  // ≤ 5, best first; each assumes the ones above
  map_from_browser: bool,
  layers_file: "lifeline.geojson",  // properties.layer ∈ flood | blocked_road | reopen | route_baseline | route_crisis | facility | hub
  briefing: Briefing
}
```

## 5. Data model

```
users(id uuid pk, email unique (lower-cased), name, password_hash null, auth_provider, google_sub unique null,
      plan default 'free', plan_expires_at null, usage_day date null, usage_count int default 0, created_at, updated_at)
analyses(id uuid pk, user_id fk→users cascade, kind, status, stage, progress, title, place_name, lat, lon,
         bbox json, params json, result json, headline, level, error_code, error_message,
         created_at, started_at, finished_at)    idx(user_id, created_at), idx(status)
analysis_files(id pk, analysis_id fk cascade, name, content_type, data blob, size)  unique(analysis_id, name)
payments(id pk, user_id fk, provider_order_id unique, provider_payment_id unique null, plan, amount, currency,
         status 'created'|'paid'|'failed', created_at)
```
Files (PNG/GeoJSON, typically 50 KB–2 MB) are stored in the DB: one store, one backup, safe on ephemeral-disk hosts.
Login-attempt limiting is in memory, per process (see D5's ceiling); keys are bounded and swept.

## 5a. Security

Sessions: HS256 JWT with `typ: "session"` in an httpOnly, SameSite=Lax cookie (Secure in prod). Responses carry
`X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options: DENY`, HSTS in prod, and the app shell (everything
outside `/api`) a CSP: own origin plus NASA GIBS, OpenStreetMap tiles, Cesium ion/Bing, Google Fonts and Razorpay; no inline scripts;
`'unsafe-eval'` only because Cesium's Viewer widgets use Knockout (upgrade path: `CesiumWidget` + `@cesium/engine`).
Request bodies are capped at 1 MB by a pure-ASGI middleware. The Docker image runs as a non-root user.

## 6. Frontend

React 18 + Vite + React Router 6 + Zustand (session/UI state only) + Tailwind + Framer Motion + Cesium + Recharts.

Routes: `/` landing · `/methodology` (public: data, models, metrics, limitations) · `/login` · `/signup` · `/app` (globe workspace; `?a=<id>` deep-links a result) · `/app/archive` · `/app/analyses/:id` (full report + PDF) · `/app/account` · `*` 404.

All server calls go through `src/api/client.js`: `credentials:'include'`, a uniform `ApiError {status, code, message, fields}`, and on `401` the session is cleared and the user is redirected to `/login?next=`. Only a 401 signs out: if `/auth/me` fails otherwise the guard shows "can't be reached" with a retry. Client-side validation mirrors the server's area limits (`bboxKm2`).

## 7. Repository layout

```
backend/   app/{main,config,db,models,schemas,security,errors,jobs,runners}.py
           app/routers/{auth,places,analyses,forecast,billing}.py
           app/services/{http,pc,raster,osm,places,briefing,risk,lifeline}.py  app/services/sar/{detect,render,run}.py
           app/services/forecast/{features,predict}.py
           ml/{build_dataset.py, train.py, artifacts/, data/ (gitignored)}   tests/   alembic/   requirements*.txt
frontend/  src/{app,routes,components,features,api,lib,styles}
Dockerfile   docker-compose.yml   .github/workflows/ci.yml
```
