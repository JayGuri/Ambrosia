# Implementation log

Branch `revival`, 21–22 December 2026, oldest first. Plan and acceptance criteria: [MASTER_PLAN.md](MASTER_PLAN.md); what was found at the start: [PROJECT_AUDIT.md](PROJECT_AUDIT.md). Nothing has been pushed.

## 1. Audit and plan — `fd96613`

Read the legacy system end to end: a static React landing page with a Spline scene, a Flask + MongoDB auth service, a forecasting notebook whose "model" returned seeded random numbers, and a FastAPI "Flood-infra" service with simulated fallbacks. Wrote the audit, the target architecture and the plan; removed committed junk (a stray `mongo/=2023.0.0` file, caches, logs, a dangling gitlink).

Purpose kept: flood intelligence for a chosen place: where the water is, whether a flood is coming, who is most exposed, and which critical services are cut off.

## 2. Frontend rebuild (merged) — `e009303` … `1cb07ab`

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

## 9. Review round 1 fixes — `4fee580` … `4156108`

An independent reviewer walked the production build as a first-time user (`docs/history/round-1-review.md`); `docs/history/round-1-plan.md` grouped the 35 findings into workstreams A–K.

- **A. Jobs:** polling reconnects after a dropped connection; runs can be cancelled; elapsed time is shown; failures caused by an upstream outage refund the run (at most 5 a day per user); at most 3 queued or running jobs per user.
- **B. Numbers:** the forecast is a "flood signal" out of 100, never a probability; risk splits into structural and rain points; a what-if lifeline circle is labelled "Scenario"; titles carry the place and date window; dates are en-GB throughout.
- **C. Search and forms:** detection checks radar coverage before spending a run (422 `no_scenes`); places rank by type and importance; places under 1 km² are refused with a reason.
- **D. Reports:** revocable share links (`/s/<token>`, no-index, tokens redacted from logs); GeoJSON and CSV downloads (CSV-injection safe); "How this was run" with data licences.
- **E. Globe:** zoom and home controls; a legend per analysis; hover read-outs; pin the circle centre or route start on the globe.
- **F. Accounts:** password change and email reset (SMTP optional); sign out everywhere (`token_version`); data export; account deletion; privacy and terms.
- **G. Accessibility:** arrow-key tabs with tabpanels; focus moves to the result when a run finishes; faint text ≥ 4.5:1 on every surface; camera flights respect reduced motion.
- **H. Mobile:** a header menu on phones; the workspace sheet has three heights (search only, about 42%, full).
- **I. Serving:** gzip; immutable caching for hashed assets; real 404 status for unknown paths; robots and sitemap built from `FRONTEND_URL`; OG tags; API docs off in prod.
- **J. Content:** the landing page shows a real Larkana 2022 detection panel and its figures; Methodology explains how to read each level.
- **K. Deployment:** `render.yaml` (free web service + Neon Postgres, one job worker); `deploy/vm/compose.caddy.yml` for any VM with HTTPS; the image honours `PORT`; a "starting the server" notice on cold starts; Overpass retries patiently across mirrors within its time budget.

## Round 2 (22 Dec 2026)

Findings in `docs/history/round-2-review.md`. All 15 addressed except R2-11 (the phone sheet already opens at 42%; unchanged).

- **Memory:** radar and terrain read from overviews; national boundary files decoded one feature at a time (India's sub-districts took ~300 MB as Python objects); two malloc arenas.
- **Basemap:** CARTO's tiles now need an API key. Without a Cesium token the globe uses NASA GIBS, then OpenStreetMap when zoomed in. OSM's servers are for light use only.
- **Reports:** a street map with the result for detection, risk and lifeline; both detection periods in the header.
- **Workspace:** cut-off and detour facilities fly the globe to themselves; "whole globe" centres in the clear area.
- **Accounts:** per-device login limits, `PROXY_HOPS` for the client address behind a proxy.

## Deviations from the plan

| Plan | Built | Why |
|---|---|---|
| Admin units from Overpass | geoBoundaries → OSM → grid | Overpass admin queries were slow and inconsistent across countries |
| Negatives 60–120 days before | 45 and 80 days before, plus same day-of-year in another year | Keeps negatives inside the same season more often |
| Lockout per IP | Per email+IP, per IP, per account | Per-IP alone locks out shared networks and misses distributed guessing |
| OSMnx downloads roads | Our Overpass client downloads, OSMnx builds | OSMnx's unbounded retries |
| Optional LLM briefing rewrite | Not built | No key to verify it; deterministic briefings are traceable |

## Live site and design pass (22 December 2026)

- Hosted on Render + Neon, Singapore. Weather is fetched by the visitor's browser; shared reports say so, because the server cannot prove those values are true.
- Landing page shows four real results. Methodology has a contents list and a level table that fits phones.
- Fixed: archive rows ran off the screen on phones, with the delete button over the text. Report and result headings no longer repeat the analysis name.
- README rewritten around real results.

## Final check (23 December 2026)

- Google sign-in is live and returns people to the page they asked for.
- Fixed: deleting an account or signing out everywhere left the page thinking someone was signed in, and it crashed.
- Fixed: a timed-out OpenStreetMap reply was cached, so retries read the same failure back.
- Forecast briefings leave out drivers that read as contradictions; the report's table still lists them.
- The landing page and README say that the free server uses coarser pixels, so the Larkana example gives a different figure there.
- The browser smoke tests run in CI.
- Signing out or deleting an account always lands on the home page. Lifeline tries more of OpenStreetMap's servers and spends less time on one that hangs.
- Fixed: sign-in limits per visitor never triggered on Render, because `PROXY_HOPS=1` picked a random internal router. The right value is 3; `/api/health/client` shows what the server sees.
- Lifeline on a busy day dropped from about 310 s to under a minute of map downloads: a second server is asked when the first is silent, and all facility types share one query.
- Fixed: place search stopped when Nominatim refused the free server's shared address. Photon now answers searches, country lookups and the facility fallback; Nominatim adds the outline once a place is chosen, and the page says so when it cannot. A long `Retry-After` can no longer hold up a request.

## Tidy-up (24 December 2026)

- With the owner's approval, removed the original hackathon services (`api/`, `mongo/`, `Forecasting_Model/`, `Flood-infra/`). The last commit with them is `cfbc84f`.
- `vercel.json` now only switches off deployments from the old Vercel projects.
- Added the MIT licence and a link to the source code in the footer.
- Fixed: the password reset page promised an email on a site that cannot send one.

- Fixed: place search still failed when both services refused the server's shared address at once. The visitor's browser now asks Photon first, as it does for weather, and can fetch the outline itself.
- Fixed: district risk could rank a place against itself. Boundary levels were judged by the units in the place's box, which includes its neighbours; they are now judged inside its real outline. The country comes with the chosen place, so risk no longer needs a lookup.

## Speed, memory and roads to reopen first (24 December 2026)

- Found: a lifeline check on a big city could take the live site down. Building Greater Mumbai's roads needed about 1.4 GB; the server has 512 MB. The network is now flat arrays (`services/roads.py`): about 110 MB. OSMnx, NetworkX and GeoPandas are no longer needed.
- Lifeline waited minutes for roads because Overpass rations the host's shared address. The visitor's browser now downloads them. District risk gets its hospitals the same way.
- Found: a route could start on a one-way stub at the edge of the map, from which nothing can be reached. Starts are now chosen from roads that can be driven both to and from.
- Found: the host's health check queried the database, which kept Neon awake whenever the site was up. It no longer does.
- New: lifeline ranks which flooded roads to reopen first, by the facilities each stretch reconnects per kilometre cleared.
- Uploads are limited per user, in number and size, and count from the moment they start, so nobody can crowd others out.
- The browser asks for a place's outline first; from the server's shared address that request nearly always failed.
- A live test on Delhi (754,000 road points) ran the 512 MB server out of memory. Reading roads now peaks 120 MB lower,
  freed memory goes back to the system after each run, and closed roads are drawn up to a stated cap of 4,000.
- Detection was compared with hand-drawn flood maps (Sen1Floods11) for the first time. It found too little, so its limits were
  reset on the validation tiles, held back where quiet months showed false floods, and scored on the test tiles.
- Wording fixed after a run on a real flood: headlines name only the facility types that were found, and unnamed roads read as such.

## Open

- The Mongo → SQL user migration is not built: accounts from the hackathon version were not carried over.
- A repeatable live journey spec in CI.
