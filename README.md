# AMBROSIA — flood intelligence on a globe

**Live: [ambrosia-y67n.onrender.com](https://ambrosia-y67n.onrender.com)** (free hosting: the first visit after a quiet spell takes about a minute)

Pick a place anywhere on Earth and answer four questions from public satellite, weather and map data:

| Analysis | Question | How |
|---|---|---|
| **Flood detection** | Where is the water now? | Sentinel-1 radar composites before vs. after, change in dB, Otsu threshold (bimodality-gated), permanent-water and slope masks. Area, depth class, confidence, flood polygons. |
| **7-day forecast** | Is a flood coming? | Gradient-boosted classifier trained on real GDACS flood events against matched non-flood days, calibrated (isotonic), served on ECMWF IFS forecasts, soil moisture and GloFAS river discharge. |
| **District risk** | Which districts are most exposed? | Transparent index per admin unit (geoBoundaries → OSM → grid): low-lying land, flood recurrence since 1984, 72 h forecast rain; population and built-up share; residents on low land and hospital scarcity. Plus "flooded now" from your own detection. |
| **Lifeline access** | Which hospitals and schools are cut off? | OSM drive network; roads intersecting the flood are closed; shortest paths from a hub before and during the flood classify each facility as accessible, limited (≥ 20 % detour) or cut off. |

Every number is computed at run time from the sources below. Nothing is simulated: when a provider fails you get the failure and a retry, never invented data. Results come with a plain-language briefing whose every figure is traceable to the computation, plus caveats.

> Decision support, not an official warning service. Always follow local authorities.

## Verified results

Run against live data during development (details in [TESTING_REPORT.md](TESTING_REPORT.md)):

- **Detection, Larkana District (Sindh), 2022 monsoon floods:** 1,121.6 km² newly flooded (23.1 % of observed land), severe, high confidence, Otsu split at −3.17 dB. On a smaller Larkana box, 2022 gives 369 km² while the dry 2021 season gives 0.07 km² (none).
- **Risk, Kolhapur District (Maharashtra), clipped to the district outline:** Shirol ranks first, the taluka worst hit in the 2019 floods. Risk on Larkana District also reports how much of each taluka was flooded in the user's own 2022 detection.
- **Forecast model, 1,400 GDACS events, held-out events:** ROC-AUC 0.733, PR-AUC 0.517 (3-day rain alone: 0.706 / 0.462). A modest gain over the obvious rule, stated as such.
- **Lifeline, Vashi (Navi Mumbai), 1.1 km flood circle:** 25 of 48 hospitals and schools cut off, 3 need detours; the route start moves to the nearest dry road.

## Quick start

### Docker (API + SPA + Postgres)

```bash
JWT_SECRET="$(openssl rand -base64 48)" docker compose up --build
# → http://localhost:8000   (APP_PORT=8080 to change the host port)
```

The image serves the built SPA from FastAPI, runs migrations at startup and runs as a non-root user. Optional keys go in `backend/.env` (see [backend/.env.example](backend/.env.example)).

### Local development

```bash
# backend (Python 3.12)
cd backend
python -m venv .venv && . .venv/Scripts/activate      # Windows; use .venv/bin/activate elsewhere
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000             # SQLite in backend/data, migrations run on start

# frontend (Node 20), in another shell
cd frontend
npm ci
npm run dev                                           # http://localhost:5173, proxies /api to :8000
```

No keys are needed: every data source is open. Without `JWT_SECRET`, dev uses an ephemeral secret (sessions reset on restart).

### Train the forecast model

The repository ships a model trained on 1,400 GDACS flood events (ROC-AUC 0.733 vs 0.706 for 3-day rain alone; see [backend/ml/MODEL_CARD.md](backend/ml/MODEL_CARD.md)) and the dataset it was trained on, so `python -m ml.train` reproduces it. Without a model the API answers `503 model_unavailable` and spends no quota.

```bash
cd backend
python -m ml.build_dataset --events 1400  # GDACS events + Open-Meteo history; resumable, cached, stops at the daily quota
python -m ml.train                        # grouped 5-fold CV by event, isotonic calibration, baselines
```

`ml/train.py` writes `ml/artifacts/forecast_model.joblib` and `model_card.json` (served at `/api/forecast/model` and on the Methodology page). Building the dataset makes thousands of Open-Meteo calls and respects the free tier (≈ 4,500 units/hour, 10,000/day); the 1,400-event build used about 30,000 units over several days and resumes where it stopped.

## Deploy for free

**Render + Neon** (no server to look after; sleeps after 15 idle minutes and takes about a minute to wake):

1. Create a free Postgres database at [neon.tech](https://neon.tech) and copy its pooled connection string.
2. In Render choose **New > Blueprint**, pick this repository, and fill in `DATABASE_URL` (the Neon string) and `FRONTEND_URL` (the `https://….onrender.com` address Render shows). `render.yaml` sets everything else; migrations run on start.
3. Optional: SMTP settings for password-reset emails, Google sign-in keys.

**Check the client address** after the first deploy, because login limits are kept per address: sign in with a wrong password a few times, once with the header `X-Forwarded-For: 1.2.3.4`, and from a second network (a phone off Wi-Fi). Each network should be limited on its own, and the forged header should change nothing. If all visitors share one limit, the edge adds more than one entry: raise `PROXY_HOPS`.

**Any always-on VM** (e.g. Oracle Cloud Always Free; nothing sleeps, more CPU for detections): install Docker, point a domain at the VM, open ports 80 and 443, and run the command at the top of [`deploy/vm/compose.caddy.yml`](deploy/vm/compose.caddy.yml). Caddy handles HTTPS.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `ENV` | `dev` | `prod`: secure cookies, HSTS, `JWT_SECRET` required (≥ 32 chars) |
| `JWT_SECRET` | ephemeral in dev | Session signing key |
| `DATABASE_URL` | SQLite in `backend/data` | e.g. `postgresql+psycopg://user:pass@host:5432/ambrosia` |
| `FRONTEND_URL` | `http://localhost:5173` | Public address: CORS, OAuth redirects, email links, OG tags, sitemap |
| `JOB_WORKERS` | `2` | Concurrent analyses per process |
| `GOOGLE_CLIENT_ID` / `_SECRET` | — | Google sign-in (button hidden when unset) |
| `RAZORPAY_KEY_ID` / `_SECRET` | — | Paid plans (pricing shows "not configured" when unset) |
| `PROXY_HOPS` | `0` | Behind proxies: the client is this many entries from the right of `X-Forwarded-For` (1 on Render and behind Caddy) |
| `SMTP_HOST` / `_PORT` / `_USER` / `_PASSWORD`, `MAIL_FROM` | — | Password-reset emails (the link is hidden when unset) |
| `VITE_CONTACT_EMAIL` (build) | — | Public contact address: footer, sign-in help when reset by email is off, privacy requests |
| `VITE_CESIUM_TOKEN` (build) | — | Cesium ion imagery; without it the globe uses keyless NASA GIBS imagery and OpenStreetMap tiles (light use only) |

## Tests

```bash
cd backend && ruff check . && pytest -q          # 83 tests; network tests are marked `live` and skipped
cd backend && pytest -q -m live                  # optional: real Sindh 2022 detection (~1 min)
cd frontend && npm run lint && npm test && npm run build
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs all of the above, then builds the Docker image and smoke-tests it.

## How it fits together

One FastAPI process serves the API and the SPA; analyses run in a DB-backed job runner (plan-priority queue, soft 15-minute cap, restart recovery); results and their PNG/GeoJSON files live in one database. The React SPA draws everything on a Cesium globe. Details, decisions and the full API contract: [ARCHITECTURE.md](ARCHITECTURE.md).

```
backend/   FastAPI app (routers, services: sar/, forecast/, risk, lifeline, osm, places, raster), ml/, tests/, alembic/
frontend/  React 18 + Vite SPA: workspace globe, archive, reports with PDF export, account, methodology
```

## Data sources

| Source | Used for |
|---|---|
| Copernicus Sentinel-1 RTC, via Microsoft Planetary Computer | Flood detection |
| Copernicus DEM, ESA WorldCover, JRC Global Surface Water (Planetary Computer) | Masks, low-lying land, built-up share, flood recurrence |
| Meta High Resolution Settlement Layer | Population |
| ECMWF IFS, ERA5 and GloFAS, via Open-Meteo | Forecast features, training history, river discharge |
| GDACS | Flood events used as training labels |
| geoBoundaries | Administrative units |
| OpenStreetMap (Nominatim, Overpass) | Places, outlines, roads, facilities |

Data © their providers; OpenStreetMap data © OpenStreetMap contributors (ODbL).

## Limitations

- Radar sees open water: floods under dense canopy or between tall buildings can be missed; smooth sand and wet snow can look like water. Depth is a proxy class, not a measurement.
- The forecast is trained on reported events, which over-represent populated, well-covered regions. Its probabilities are calibrated on that population, not guaranteed elsewhere.
- The risk score is a transparent relative index, not a validated loss model. On very flat floodplains the low-lying share saturates at 100 %.
- Road and facility results depend on OpenStreetMap coverage. Shallow water that vehicles can cross is treated as closed.

## Repository notes

`api/`, `mongo/`, `Forecasting_Model/`, `Flood-infra/`, `docs/` and `vercel.json` are the original hackathon services, kept for reference. Their functionality has been rebuilt in `backend/`; they are not used by the app or the image.
