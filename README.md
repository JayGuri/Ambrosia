<div align="center">

<img src="frontend/public/logo.png" width="72" alt="">

# AMBROSIA

**Flood intelligence for anywhere on Earth, from public satellite, weather and map data.**

See where the water is, which days ahead look like past floods, which districts are most exposed, and who gets cut off.

### [Open the live app](https://ambrosia-y67n.onrender.com)

[![CI](https://github.com/JayGuri/Ambrosia/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/JayGuri/Ambrosia/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![React 18](https://img.shields.io/badge/UI-React_18-61DAFB)
![CesiumJS](https://img.shields.io/badge/globe-CesiumJS-6CADDF)
![Postgres](https://img.shields.io/badge/database-Postgres-4169E1)

[What it does](#four-questions-four-analyses) · [Accuracy](#how-good-is-it) · [How it works](#how-it-works) · [Run it](#quick-start) · [Deploy it free](#deploy-for-free) · [Limitations](#limitations)

<img src="docs/images/workspace.webp" alt="The Ambrosia workspace: flooded land around Larkana, Pakistan, outlined in blue on the globe, with figures and a written briefing beside it" width="100%">

</div>

> The live app runs on free hosting. After a quiet spell the first visit takes about a minute, and a detection takes a few minutes.

## Four questions, four analyses

Every picture below is an unedited result.

<table>
<tr>
<td width="50%" valign="top"><img src="frontend/public/results/detection.webp" alt="Flooded land around Larkana outlined on a street map"><br>
<b>Where is the water now?</b><br>
<b>Flood detection</b> compares Sentinel-1 radar from two date windows and outlines land that turned to open water. Radar works through cloud and at night.<br><sub>Larkana, Pakistan, 2022</sub></td>
<td width="50%" valign="top"><img src="frontend/public/results/lifeline.webp" alt="Closed roads, detours and cut-off hospitals in Vashi"><br>
<b>Who gets cut off?</b><br>
<b>Lifeline access</b> closes every flooded road, then finds the way to each hospital and school again. It also ranks which flooded roads to reopen first.<br><sub>Vashi, India: a what-if flood cuts off 25 of 48</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><img src="frontend/public/results/risk.webp" alt="Kolhapur sub-districts shaded by risk"><br>
<b>Who is most exposed?</b><br>
<b>District risk</b> ranks each area by terrain, flood history since 1984, forecast rain, people and hospitals, with the reasons in plain words.<br><sub>Kolhapur, India: Shirol, badly hit in 2019, ranks first</sub></td>
<td width="50%" valign="top"><img src="frontend/public/results/forecast.webp" alt="Seven-day flood signal and rain for Makassar"><br>
<b>Is a flood coming?</b><br>
<b>7-day forecast</b> scores each day from 0 to 100 on how closely it matches the start of past floods.<br><sub>Makassar, Indonesia: signal of 75 on 23 December 2026</sub></td>
</tr>
</table>

Each analysis comes with a written briefing, its caveats, a map, a PDF, GeoJSON and CSV downloads, and a link you can share or switch off.

**Nothing is simulated.** When a data provider fails, you see the failure and can retry. You never get made-up numbers.

> [!IMPORTANT]
> Ambrosia is decision support, not an official warning service. Always follow local authorities.

## How good is it?

| Check | Result |
|---|---|
| **Detection**, Larkana District, 2022 floods | 1,487 km² newly flooded, 30.6 % of the land seen |
| **Detection**, against hand-drawn maps of 10 floods ([Sen1Floods11](https://github.com/cloudtostreet/Sen1Floods11), tiles not used for tuning) | **81 %** of marked pixels right, **39 %** of new flood water found: read the area as a minimum |
| **Detection**, same small area in a dry year | 0.4 km² in May 2021, against 461 km² in the 2022 flood |
| **Risk**, Kolhapur, clipped to the district outline | Shirol ranks first, among the worst hit in the 2019 floods |
| **Forecast**, 1,400 real flood events, tested on events it had not seen | ROC-AUC **0.733**, against 0.706 for 3-day rain alone |

The detection figure used 45 m pixels. The free live server uses about 80 m for an area this size, to fit in 512 MB, and finds about 1,372 km² for the same dates.

The forecast's gain over simply watching the rain is modest, and we say so in the app. Its score is a signal, not the chance of a flood. Detection misses shallow water and water under plants; [validation/sen1floods11.py](backend/validation/sen1floods11.py) repeats the comparison. Details: [TESTING_REPORT.md](TESTING_REPORT.md) and the [model card](backend/ml/MODEL_CARD.md).

## How it works

```mermaid
flowchart LR
  subgraph Browser
    UI["React app<br>Cesium globe, reports, PDF"]
  end
  subgraph Server["One container"]
    API["FastAPI<br>accounts, limits, validation"] --> Q["Job runner<br>queue, progress, recovery"]
    Q --> D["Detection"] & F["Forecast"] & R["District risk"] & L["Lifeline"]
  end
  UI <--> API
  API <--> DB[("Postgres<br>results and files")]
  Q <--> DB
  UI -. weather .-> OM["Open-Meteo<br>ECMWF, GloFAS"]
  D --> PC["Planetary Computer<br>Sentinel-1, DEM, water history"]
  R --> PC
  R --> GB["geoBoundaries, population"]
  L --> OSM["OpenStreetMap<br>roads, facilities"]
```

| Analysis | Method |
|---|---|
| Detection | Median radar composites before and after; change in dB; automatic Otsu threshold when the data splits cleanly, a fixed one otherwise; permanent water and steep slopes removed |
| Forecast | Gradient-boosted trees on rain, soil moisture and river flow; calibrated; cross-validated by flood event |
| Risk | Open formula: hazard, exposure and vulnerability per sub-district. The weights are shown in every report |
| Lifeline | Shortest paths on the road network before and during the flood; a facility is "limited" from a 20 % detour. Flooded stretches are ranked by how many stranded facilities each one reconnects per kilometre cleared |

**Built to run on very little.** All four analyses finish on a server with 512 MB of memory and a tenth of a CPU: satellite scenes are read at the detail needed, and country-sized boundary files are read one district at a time. Road networks are flat arrays rather than graph objects: all of Greater Mumbai (330,000 road points) takes about 110 MB and 3 seconds on a laptop, where the usual library needed 1.4 GB and a minute. The visitor's browser fetches the weather and the roads, so visitors don't share one free allowance; the server checks what it is given, uses it for that visitor only, and the report says where it came from.

**Built for real users.** Password sign-in with limits on repeated attempts, sign out everywhere, data export and account deletion. Keyboard and screen-reader support, reduced motion, and a layout made for phones.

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
3. Optional: SMTP settings for password-reset emails, and Google sign-in (below).

**Keep it awake (optional).** A free uptime monitor that opens `/api/health` every 10 minutes stops Render from putting the site to sleep. That address never touches the database, so Neon can still sleep: its free plan covers about 400 waking hours a month. One site awake all month uses about 744 of Render's 750 free hours, so only do this if it is the only free service in your Render account. `/api/health/db` checks the database.

**Google sign-in** is free and takes about five minutes. In the [Google Cloud console](https://console.cloud.google.com/auth/overview), create a project and set up the consent screen as **External**. Add a **Web application** client whose authorised redirect URI is `<FRONTEND_URL>/api/auth/google/callback`. Put the client ID and secret in `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, then publish the app under **Audience** so that anyone can sign in. The button appears once both values are set.

**Check the client address** after the first deploy, because sign-in limits are kept per address. Open `/api/health/client` on your site: `address` must be your own public address. If it is something else, count from the right of `x_forwarded_for` to your address and set `PROXY_HOPS` to that number (3 on Render, 1 behind the bundled Caddy).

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
| `PROXY_HOPS` | `0` | Behind proxies: the client is this many entries from the right of `X-Forwarded-For` (3 on Render, 1 behind Caddy) |
| `SMTP_HOST` / `_PORT` / `_USER` / `_PASSWORD`, `MAIL_FROM` | — | Password-reset emails (the link is hidden when unset) |
| `VITE_CONTACT_EMAIL` (build) | — | Public contact address: footer, sign-in help when reset by email is off, privacy requests |
| `VITE_CESIUM_TOKEN` (build) | — | Cesium ion imagery; without it the globe uses keyless NASA GIBS imagery and OpenStreetMap tiles (light use only) |

## Tests

```bash
cd backend && ruff check . && pytest -q          # 160 tests; network tests are marked `live` and skipped
cd backend && pytest -q -m live                  # optional: real Sindh 2022 detection (~1 min)
cd frontend && npm run lint && npm test && npm run build   # 45 tests
cd frontend && npx playwright install chromium && npm run e2e   # 4 browser checks
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs all of the above except the live test, then builds the Docker image and smoke-tests it.

## Project layout

```
backend/     FastAPI app, analyses, database migrations, forecast model and its training code, tests
frontend/    React + Vite app: globe workspace, archive, reports, account, methodology
deploy/      Docker Compose + Caddy for your own server
render.yaml  Free Render deployment
```

[ARCHITECTURE.md](ARCHITECTURE.md) has the design decisions and the full API contract.

## Data sources

| Source | Used for |
|---|---|
| Copernicus Sentinel-1 RTC, via Microsoft Planetary Computer | Flood detection |
| Copernicus DEM, ESA WorldCover, JRC Global Surface Water (Planetary Computer) | Masks, low-lying land, built-up share, flood recurrence |
| Meta High Resolution Settlement Layer | Population |
| ECMWF IFS, ERA5 and GloFAS, via Open-Meteo (free tier: non-commercial use) | Forecast features, training history, river discharge |
| GDACS | Flood events used as training labels |
| geoBoundaries | Administrative units |
| OpenStreetMap (Photon, Nominatim, Overpass) | Places, outlines, roads, facilities |

Data © their providers; OpenStreetMap data © OpenStreetMap contributors (ODbL).

## Limitations

- Radar sees open water: floods under dense canopy or between tall buildings can be missed; smooth sand and wet snow can look like water. Depth is a proxy class, not a measurement.
- The forecast is trained on reported events, which over-represent populated, well-covered regions. Its probabilities are calibrated on that population, not guaranteed elsewhere.
- The risk score is a transparent relative index, not a validated loss model. On very flat floodplains the low-lying share saturates at 100 %.
- Lifeline access needs OpenStreetMap's free public servers. The browser asks them first and our server is the backup. When all of them are busy the run fails, doesn't count towards the daily limit, and can be retried.
- "Roads to reopen first" knows where the water is, not how deep it is or whether a road is damaged.
- Road and facility results depend on OpenStreetMap coverage. Shallow water that vehicles can cross is treated as closed.

## Repository notes

The original hackathon services were rebuilt in `backend/` and then removed. They are still in the history: [the last version with them](https://github.com/JayGuri/Ambrosia/tree/cfbc84f). `vercel.json` only stops an old Vercel project from deploying this repository.

[MASTER_PLAN.md](MASTER_PLAN.md), [IMPLEMENTATION_LOG.md](IMPLEMENTATION_LOG.md), [PROJECT_AUDIT.md](PROJECT_AUDIT.md) and `docs/history/` record how the project was rebuilt.

## Credits

Ambrosia began in 2026 as Team LastStraw's entry to the HackX hackathon. Thanks to [everyone who contributed](https://github.com/JayGuri/Ambrosia/graphs/contributors), and to the public data providers listed above.

## Licence

The code is under the [MIT licence](LICENSE). The data Ambrosia reads stays under its providers' own licences.
