# AMBROSIA Revival — Master Plan

> Execute milestone by milestone. A box is ticked only when its acceptance check has been **run** and passed; evidence goes in `IMPLEMENTATION_LOG.md` / `TESTING_REPORT.md`.

**Goal:** Turn the HackX flood-intelligence prototype into a working, honest, deployable product. Detect floods from Sentinel-1, forecast the next 7 days with a model trained on real flood events, rank districts by risk, and show which hospitals are cut off, all on one globe.

**Architecture:** `ARCHITECTURE.md` (modular FastAPI monolith + React SPA, one DB, open keyless data). **Audit:** `PROJECT_AUDIT.md`.

**Tech:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, rasterio, numpy/scipy, scikit-learn, OSMnx · React 18, Vite 7, React Router 6, Zustand, Tailwind 3, Framer Motion, Cesium, Recharts · pytest, Vitest, Playwright · Docker.

## Global constraints
- **No mock or simulated data in product paths.** On failure, show the error and a retry.
- No secret in any `VITE_*` var; the browser never sees a secret.
- Every analysis endpoint is authenticated, owner-scoped and quota-limited.
- Every external HTTP call has an explicit timeout, retries on 429/5xx (max 3, backoff), sends a descriptive `User-Agent`, and caches static data on disk.
- Areas are computed geodesically (`cos φ` corrected).
- No Claude co-author trailer on commits (user rule). Commit at the end of every task.

## Review focus (failure modes tested explicitly)
1. **No Sentinel-1 scenes** in a window → `failed` with `code=no_scenes` and a message suggesting wider windows, never a zero-flood "success".
2. **Huge or degenerate bbox** (a country, a point) → 422 before any job starts.
3. **Upstream outage** (Planetary Computer / Open-Meteo / Overpass 5xx or timeout) → `failed` with `upstream_unavailable`; the job never hangs; the UI offers retry.
4. **No OSM admin units / no roads / no facilities** → an explained empty state or fallback, never a crash.
5. **Session expiry mid-poll** → redirect to login with `next`; the job keeps running server-side.

## Agent ownership (max two agents)
| Agent | Owns (exclusive write) |
|---|---|
| **A1 — Lead: backend, ML, integration, QA** (main session) | `backend/**`, `Dockerfile`, `docker-compose.yml`, `.github/**`, root docs, removal of legacy dirs |
| **A2 — Frontend / UX** (one subagent, worktree branch) | `frontend/**` |

A2 builds against ARCHITECTURE §4. Contract changes go through A1, who edits `ARCHITECTURE.md` first. A1 reviews and merges A2's branch.

---

## M0 — Repository hygiene
- [x] Branch `revival` from `origin/main`; env files backed up outside the repo (`../_env_backup_2026-12-21/`).
- [x] Delete junk (`mongo/=2023.0.0`, `__pycache__`, `*.log`, the dangling `ingestion` gitlink); extend `.gitignore` (`.venv`, `*.db`, `.playwright-mcp/`, `backend/.cache/`). — *junk gone, no gitlink, ignores in place*

**Accept:** `git ls-files | grep -E 'pyc|\.log$|=2023|^ingestion$'` → empty.

## M1 — Backend foundation
`backend/app/{main,config,db,models,errors,security}.py`, `routers/{health,auth}.py`, `alembic/`, `tests/`.
- [x] Settings via pydantic-settings; `JWT_SECRET` required unless `ENV=dev` (dev uses an ephemeral secret and warns). — *prod refuses a secret < 32 chars*
- [x] Models per ARCHITECTURE §5 + Alembic initial migration. — *Alembic head `76522728d9dc` applied on SQLite and Postgres 17*
- [x] Error handler producing the contract shape (422 → `details.fields`). — *`test_short_password_rejected_with_field_error`*
- [x] Auth: bcrypt, signup/login/logout/me/PATCH me; cookie `ambrosia_session` (httpOnly, SameSite=Lax, Secure unless dev, 7 days); login limiter (10 failures / 15 min / IP); password ≥ 10 chars; email validated and lower-cased. — *built stronger: per email+IP pair, per IP (/64 for IPv6) and per account; `test_lockout_*`, `test_ip_ceiling_*`*
- [x] Google OAuth with a `state` cookie, enabled only when configured; `/auth/providers`. — *`test_google_disabled`, `test_google_callback_rejects_bad_state`, no auto-linking*
- [x] Request log middleware (method, path, status, ms, request id; never bodies or cookies). — *`request_context` middleware, `X-Request-ID`*

**Tests:** signup→me→logout→me 401 · duplicate 409 · wrong password 401 · 11th failure 429 · short password 422 with `fields.password` · cookie flags · health 200.

## M2 — Jobs, places, analyses API
`app/jobs.py`, `routers/{analyses,places}.py`, `services/places.py`.
- [x] `jobs.submit(id)`: 2-worker pool; `report(stage, progress)`; `AnalysisError(code, message)` → `failed`; stale `running` rows → `failed`/`interrupted` at startup. — *plus plan-priority queue and a 15-min soft cap; `test_restart_*`, `test_paid_plans_jump_the_queue`, `test_runs_past_the_deadline_*`*
- [x] CRUD + files endpoint; owner scoping (foreign id → 404); cursor pagination; per-plan daily quota (free 10 / pro 100 / enterprise 1000). — *keyset paging on `before`; quota claimed atomically, not refunded on delete*
- [x] Per-kind param validation (pydantic discriminated union) with the date and bbox rules of §4. — *`test_invalid_detection_params`, `test_future_window_rejected`, `test_boundary_validation`*
- [x] Places proxy: Nominatim search/reverse, UA, 1 req/s throttle, cache, boundary simplification. — *used live by the workspace search*

**Tests:** create→poll→succeeded via a test-injected runner · foreign id 404 · quota 429 · bad windows 422 · delete cascades files.

## M3 — SAR flood detection (core)
`services/sar/{stac,composite,detect,render,run}.py`.
- [x] `stac.search()` against the PC STAC API; SAS token cached and refreshed. — *live: `test_live_sindh_2022`*
- [x] `composite.median_db()`: VV via `WarpedVRT` onto a fixed EPSG:4326 grid (≤ 4 Mpx, ≥ 20 m), median across scenes, → dB. — *20 m target grid*
- [x] `detect.flood_mask()`: diff = post − pre, 5×5 median; **Otsu** threshold clamped to [−6, −1.5] dB (fallback −3 dB); AND post < −15 dB; exclude JRC occurrence > 50 % and slope > 5°; opening; drop < 9 px patches. — *`test_otsu_*`, `test_permanent_water_*`, `test_speckle_*`*
- [x] Geodesic pixel area; stats, top-25 patches, depth proxy, confidence (original consolidation logic + scene coverage), severity → `Level`. — *`test_levels_confidence_and_depth`, `test_boundary_limits_counted_area`*
- [x] Render overlay.png, panel.png (PIL, no matplotlib), flood.geojson (`features.shapes` + simplify). — *panel labels enlarged after visual QA*
- [x] Comparison with the user's previous overlapping detection. — *verified live on Larkana*

**Tests:** synthetic area ±1 % incl. 60° lat · permanent water excluded · steep excluded · Otsu between two modes · empty scenes → `no_scenes`. **Live:** Sindh 2022 → large high-confidence flood; a dry control → ≈ 0.

## M4 — Forecast model on real events (AI centrepiece)
`backend/ml/{gdacs,build_dataset,train}.py`, `ml/MODEL_CARD.md`, `ml/artifacts/`, `services/forecast/{features,predict}.py`.
- [x] Ground truth: GDACS flood events 2016–2025.
- [x] Case-control: positive = (event point, start date). Negatives = same point, same day-of-year in a non-event year, plus the same point 60–120 days before; exclude dates within ±30 days of any event within 100 km. — *built with negatives at 45 and 80 days before the event*
- [x] Features at day *d*, strictly from data before *d*: precip sums 1/3/7/14/30 d, max daily precip 7 d, soil moisture (two layers, mean + 7-day change), GloFAS discharge *d*−1 and its ratio to the 30-day median, elevation, |lat|. Serving reads the same variables from the forecast APIs (no train/serve skew). — *`test_compute_features_uses_only_history`*
- [x] Response cache on disk; throttle under Open-Meteo limits. — *self-throttles at 4,500 units/h; resumes from cache*
- [x] `HistGradientBoostingClassifier` + isotonic calibration; **grouped K-fold by event**; ROC-AUC, PR-AUC, Brier, reliability; vs. baselines (precip-percentile rule, GloFAS-ratio rule). `MODEL_CARD.md` records the numbers, limitations and intended use. — *trained on 1,400 GDACS events: ROC-AUC 0.733, PR-AUC 0.517 vs 0.706 / 0.462 for 3-day rain; calibration cross-fitted (it was first scored in-sample, caught and fixed); `backend/ml/MODEL_CARD.md`*
- [x] Serving: 7 daily calibrated probabilities → `Level` thresholds from validation; drivers as percentiles vs. the point's 10-year climatology. — *`test_forecast_end_to_end`; without a model the API refuses with 503 before spending quota. Live: Vashi, 22 Dec, peak 8 % (none) in the dry season*

**Tests:** fixture features exact · no-leakage · artifact loads, outputs ∈ [0,1] · monotonic rain sanity. **Accept:** the model beats both baselines on grouped-CV PR-AUC; metrics are served at `/forecast/model`.

## M5 — District risk
`services/risk/{admin,rasters,index,run}.py`.
- [x] Admin units from Overpass (the first level below the place with 3–60 units); fallback to a hex grid labelled "grid cell", never presented as districts. — *built as geoBoundaries first (finest level ≤ 40 units), then OSM, then grid*
- [x] Zonal stats with one raster read per layer: Cop-DEM low-lying & steep %, WorldCover built %, JRC recurrence, HRSL population; batched 72-h rain; flooded % from the latest overlapping detection. — *verified live on Larkana and Kolhapur; flooded % reported, not scored*
- [x] score = 100·(0.5·Hazard + 0.3·Exposure + 0.2·Vulnerability); plain-English drivers; weights documented on `/methodology`. — *weights 0.5/0.3/0.2 in `risk.WEIGHTS`, rewritten Methodology matches*

**Tests:** index maths · grid fallback · single-unit normalisation.

## M6 — Lifeline
`services/lifeline/{graph,facilities,run}.py` (ported from `Flood-infra/Lifeline_Engine`).
- [x] OSMnx drive graph for the bbox (≤ 60 × 60 km), disk-cached. — *roads via our budgeted Overpass client (OSMnx's downloader hung); area ≤ 3,600 km²*
- [x] Flood from a detection's `flood.geojson` **or** a circle; block intersecting edges; `restricted_view` crisis graph.
- [x] Facilities by type from Overpass; hub = the user's point or the bbox centre, snapped outside the flood. — *a defaulted hub inside the flood moves to the nearest dry road (`test_default_hub_moves_to_dry_ground`)*
- [x] Single-source Dijkstra from the hub on both graphs; limited if detour ≥ 1.2; real road geometry for the top-30 routes. — *geometry for up to 80 routes; live Vashi: 20 accessible, 3 limited, 25 cut off*

**Tests:** grid graph with a cut bridge → known statuses and detours · hub inside flood → moved + warning · no facilities → empty summary.

## M7 — Briefings, billing, hardening
- [x] Deterministic briefings with caveats; optional Anthropic rewrite with a number-preservation check. — *deterministic only; the LLM rewrite was not built (no key to verify it against)*
- [x] Razorpay: server orders (REST, no SDK), HMAC-SHA256 verification, plan upgrade, `billing_disabled` without keys. Tests: valid/invalid signature, disabled. — *`test_signature_verification`, `test_verify_is_one_time_*`, `test_orders_disabled_without_keys`*
- [x] Security headers (CSP incl. Cesium/tile hosts, HSTS in prod), CORS = `FRONTEND_URL`, body size limit. — *`test_spa_is_served_with_a_content_security_policy`; 0 console messages on a production build*
- [x] `ruff` clean; `pytest` green; coverage ≥ 80 % on `app/` excluding live-network adapters. — *83 % of `app/`, 90 % without the live-network adapters (http, osm, pc, places)*

## M8 — Frontend rebuild (A2)
- [x] Router per ARCHITECTURE §6; `api/client.js`; session from `/auth/me`; guarded routes; Vite proxy; Spline, mocks and dead code removed; design tokens (ink/gold/ivory + `Level` scale).
- [x] Landing: scroll film kept (lazy, progressive, lighter frames, reduced-motion fallback), real product sections, pricing from `/billing/plans`.
- [x] Auth pages with inline and server field errors; Google button only if enabled. — *`Auth.test.jsx`*
- [x] `/app` workspace: full-bleed Cesium with keyless imagery, place search, four tools with validation, live job progress, result layers (flood overlay/polygons, district choropleth, lifeline routes/facilities, forecast marker), result panel, `?a=` deep link. — *verified in the browser on Vashi, Larkana, Kolhapur*
- [x] Archive, report (charts, tables, briefing, lazy jsPDF export), account (usage, plan, checkout when enabled), methodology (reads `/forecast/model`), 404. — *PDF export checked on a production build*
- [x] Loading / empty / error+retry / success everywhere; keyboard and visible focus; reduced motion; responsive 360–1920 px. — *checked at 390, 768 px and desktop*
- [x] Vitest (client errors, guard, validation) + a Playwright smoke test. — *21 Vitest tests, 4 Playwright smoke tests*

**Accept:** build with no non-lazy chunk > 600 kB · `npm audit --omit=dev` 0 critical/high · Lighthouse a11y ≥ 90 on landing/login.

## M9 — Integration, E2E, deploy
- [x] Merge A2. Journey: signup → detection (Sindh 2022) → flood on globe → lifeline from that detection → risk → forecast → archive → report PDF → logout. — *verified: signup, detection, flood on globe, lifeline from the detection, risk with observed flooding, archive, report PDF, forecast (logout by `test_signup_me_logout_cycle`)*
- [ ] Playwright E2E (auth/guard offline; analysis journey tagged `@live`). — *offline smoke spec exists; the `@live` analysis journey is not written*
- [x] Multi-stage `Dockerfile` + `docker-compose.yml` (app + Postgres); verified with `docker compose up`. — *image smoke-tested; compose with Postgres ran a lifeline end to end*
- [ ] CI: ruff, pytest (offline), vitest, build, npm audit. — *workflow written (ruff, pytest, lint, vitest, build, npm audit, image smoke); it has not run because nothing is pushed*
- [ ] README rewrite; remove legacy `api/`, `mongo/`, `Forecasting_Model/`, `Flood-infra/`, `docs/`, `vercel.json` once ported; Mongo→SQL user migration script. — *README rewritten. Legacy removal waits for the owner's go-ahead; Mongo→SQL user migration not built*

## M10 — Polish & review
- [x] Visual QA at 1440 / 768 / 390 px on every route; consistency fixes. — *768 px walk found results framed behind the side panel (fixed `9b69511`) and doubled periods in briefings (fixed `692931d`)*
- [x] Zero console errors in the main journeys. — *production-build walk (landing, signup, workspace, report, PDF): 0 console messages*
- [ ] Whole-branch review; all five docs updated. — *docs updated 22 Dec; whole-branch review still to do*
- [ ] Optional: a 3D explainer reel (zach-3d-films): *"What if the flood cuts off the only hospital?"* — *not started*
