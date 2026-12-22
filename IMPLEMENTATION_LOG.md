# Implementation log

Branch `revival`, 21–22 December 2026, oldest first. Plan and acceptance criteria: [MASTER_PLAN.md](MASTER_PLAN.md); what was found at the start: [PROJECT_AUDIT.md](PROJECT_AUDIT.md). Nothing has been pushed.

## 1. Audit and plan — `fd96613`

Read the legacy system end to end: a static React landing page with a Spline scene, a Flask + MongoDB auth service, a forecasting notebook whose "model" returned seeded random numbers, and a FastAPI "Flood-infra" service with simulated fallbacks. Wrote the audit, the target architecture and the plan; removed committed junk (a stray `mongo/=2023.0.0` file, caches, logs, a dangling gitlink).

Purpose kept: flood intelligence for a chosen place: where the water is, whether a flood is coming, who is most exposed, and which critical services are cut off.

## 2. Frontend rebuild (second agent, merged) — `e009303` … `1cb07ab`

React Router SPA with a Cesium globe on keyless CARTO imagery, a single API client with a uniform error shape, guarded routes, landing (the scroll film kept, lazy and reduced-motion aware), auth, workspace, archive, report with PDF export, account, methodology, 404. Vitest, a Playwright smoke spec and ESLint. Spline, mock data and dead code removed.

## 3. Backend foundation — `2cabd55`, `ef51084`, `c5f09a3` … `6cdb9f8`

FastAPI modular monolith, SQLAlchemy 2 + Alembic, httpOnly-cookie JWT sessions, Google OAuth behind a `state` cookie, Razorpay orders and HMAC verification, per-plan daily quotas, DB-backed jobs. Hardened through review rounds:
- one-time payment verification;
- no auto-linking of Google identities;
- login limits per email+IP, per IP (IPv6 by /64) and per account, with a trusted-device exemption;
- atomic quota claims;
- typed session tokens;
- a 1 MB body cap.

## 4. The four analyses — `0b1daa6` … `992ddaf`

- **Detection:** Sentinel-1 RTC medians before/after from Planetary Computer, dB change, Otsu split gated on bimodality, JRC permanent-water and slope masks, geodesic area, overlay/panel PNG and polygons. Verified live on the 2022 Sindh floods, with a dry 2021 control.
- **Risk:** zonal statistics per admin unit over Copernicus DEM, WorldCover, JRC recurrence, HRSL population, 72 h forecast rain and OSM hospitals; a fixed-scale, explainable index.
- **Lifeline:** OSM drive graph, flood-intersecting edges closed, Dijkstra from a hub on both graphs, accessible / limited / cut off.
- **Forecast:** GDACS case-control dataset builder, features shared between training and serving (no skew), gradient boosting with isotonic calibration and grouped CV by event, model card served to the Methodology page.

## 5. Real outlines and resilient upstreams — `3118d53` … `ad30de9`, `f4b8212`

Analyses clip to the place's Nominatim polygon (validated, never silently repaired), and risk units come from geoBoundaries before OSM. Overpass calls rotate three mirrors within a time budget. OSMnx retries 429/502/504 forever, which hung lifeline jobs for minutes, so roads are fetched by our own client and only built by OSMnx: Vashi loads in 8.4 s.

## 6. Journey fixes from browser QA — `fc475e1` … `d65ca58`, `d41fd61`

Found by walking the product in a browser, not by tests:
- the detection → lifeline handoff lost the place;
- the client checked polygon area while the server checks the bbox;
- the default flood circle covered all of Vashi, and its hub sat in the flood;
- 48 overlapping facility labels;
- a missing model still spent quota;
- results framed behind the side panel;
- re-running a job hit a UNIQUE constraint.

All fixed with tests where the logic allowed.

## 7. Deployment and hardening — `cdff9f6` … `b0e9781`

- **Deployment:** a multi-stage Dockerfile (non-root, health check, migrations on start), compose with Postgres 17, and CI.
- **Session errors:** a server error no longer signs the user out.
- **Risk:** reports the share of each unit flooded in the user's own latest detection (shown, not scored).
- **CSP:** a Content-Security-Policy for the app shell. `'unsafe-eval'` is needed because Cesium's Viewer widgets use Knockout.
- **Jobs:** a plan-priority queue, because the pricing page promised one and it was not true.

## 8. Docs and tooling — `2faf649` … `bceca1f`

- **Accuracy:** Methodology, ARCHITECTURE and README now describe what the code computes, not what was planned.
- **Coverage:** measured at 83 % (90 % without the live-network adapters).
- **CI:** gained `npm audit`.
- **Settings:** unused LLM settings removed.

## Deviations from the plan

| Plan | Built | Why |
|---|---|---|
| Admin units from Overpass | geoBoundaries → OSM → grid | Overpass admin queries were slow and inconsistent across countries |
| Negatives 60–120 days before | 45 and 80 days before, plus same day-of-year in another year | Keeps negatives inside the same season more often |
| Lockout per IP | Per email+IP, per IP, per account | Per-IP alone locks out shared networks and misses distributed guessing |
| OSMnx downloads roads | Our Overpass client downloads, OSMnx builds | OSMnx's unbounded retries |
| Optional LLM briefing rewrite | Not built | No key to verify it; deterministic briefings are traceable |

## Open

- Forecast model: the dataset build has gathered 400 GDACS events. Open-Meteo's free daily quota limits the rate. Training and `MODEL_CARD.md` follow when it finishes.
- CI has not run: it needs a push, which waits for the owner.
- Legacy directories (`api/`, `mongo/`, `Forecasting_Model/`, `Flood-infra/`, `docs/`, `vercel.json`) are kept until the owner approves removal. The Mongo → SQL user migration is not built.
- Visual QA at 768 px; a live E2E journey spec.
