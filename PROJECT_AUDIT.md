# AMBROSIA — Project Audit

_Audit date: 2026-12-21. Baseline: `origin/main` @ `255e20f` (2026-03-04), plus the two backend services that existed only on Hugging Face Spaces (source recovered from their public Space repos)._

---

## 1. What the project is

AMBROSIA is a flood-intelligence platform built at a hackathon (HackX, "LastStraw PS-6") by four people over about four days (2026-02-28 → 2026-03-04). The stated problem:

> Floods are increasing in frequency and severity, yet situational awareness — especially for infrastructure planners and emergency responders — remains fragmented and delayed.

It promised four capabilities on a 3D Cesium globe:

| Capability | Intended behaviour |
|---|---|
| **Flood detection** | Pick any region + pre/post dates → Sentinel-1 SAR change detection → flood extent, area, severity, per-patch risk |
| **Flash-flood forecasting** | Pick a location → ML model on live weather → flood probability + alert level |
| **District risk** | Rank the sub-districts of a region by composite flood risk (population, terrain, rainfall, land cover) |
| **Lifeline analysis** | Which hospitals/schools remain reachable by road when an area floods |

It also had a cinematic scroll landing page, email + Google login, a run archive with charts and PDF export, and a Razorpay pricing section.

**The core idea is good and worth finishing:** turn open satellite and weather data into answers a responder can act on. *Where is it flooded, what's coming next, who is exposed, which hospital is cut off.*

## 2. Repository reality vs. the README

| Thing | README says | Reality |
|---|---|---|
| Local branch `jay` | — | Two days stale. `origin/main` is the real final state. The revival branches from `origin/main` → `revival`. |
| SAR detection backend | "Flood Backend (Insights API)" | **Not in the repo.** Lived only on HF Space `aish2005deshmukh/hackx-flood-backend`, now **in error (HTTP 503)**. A dangling `ingestion` submodule gitlink with no `.gitmodules`. Source recovered by cloning the Space. |
| Risk API | "Enhanced Risk API" | **Not in the repo.** HF Space `aishwaryaaaaa/enhanced-risk-api` is up, but needs Google Earth Engine credentials. Source recovered. |
| Forecast API | PyTorch LSTM | In repo (`Forecasting_Model/`); Space up. |
| Lifeline engine | OSMnx + Dijkstra | In repo (`Flood-infra/`); Space up. |
| Auth backend | Vercel serverless | `api/` **and** a near-duplicate `mongo/` (462-line diff of the same routes). |
| Databases | MongoDB | **Three**: MongoDB Atlas (users), NeonDB Postgres (SAR runs, on the dead Space), SQLite (risk runs). |
| Junk committed | — | `mongo/=2023.0.0` (pip output from a mistyped command), `mongo/__pycache__/*.pyc`, an 88 KB `lifeline_engine.log`, an 865 KB `mockLifelineData.js`. |

Five deployables (Vercel + 4 HF Spaces), three databases and two copies of the auth server, for a product with about four screens. The sprawl comes from four people each deploying their own piece, and it is the root cause of most integration failures below.

## 3. What actually works (verified 2026-12-21)

| Check | Result |
|---|---|
| `npm ci` | ✅ (deprecation warnings) |
| `npm audit --omit=dev` | ❌ **9 vulnerabilities: 2 critical, 3 high** (protobufjs via Spline) |
| `vite build` | ✅, but chunks of 2.0 MB (`react-spline`), 2.0 MB (`physics`), 1.0 MB (`index`), 528 KB (`charts`); ~20 MB of landing frames |
| Landing page | ✅ Renders; strong visual identity |
| Deep link to `/globe` | ❌ Lands on `/`: the URL-sync effect pushes `/` before the initial route is read. Back/forward is not handled (no `popstate`). |
| Auth guard | ❌ Client-side only. A hand-forged `localStorage` token unlocked every "protected" page during the audit. The ML APIs need no auth at all. |
| Globe | ❌ Most imagery tiles fail (flat blue). The globe is boxed into a small frame. |
| "Detection" tab | ⚠️ Mislabelled: it calls the weather **forecast** API, not SAR detection. |
| Insights page | ❌ Shows the user a raw `Unexpected token '<', "<!DOCTYPE "... is not valid JSON`. `VITE_INSIGHTS_API_URL` is unset, and the dead Space would fail anyway. |
| Forecast / Risk / Lifeline Spaces | ✅ `/health` 200 (Risk needs GEE for real calls) |
| SAR Space | ❌ 503 "Space is in error" |
| Tests | 4 tiny forecasting tests; Lifeline has only load scripts; **auth, SAR and frontend have zero tests**. |

## 4. Critical findings

### 4.1 Fake results presented as real (most serious)
- `RegionForm.jsx`: on forecast API failure, a 4-second "Falling back to simulated run" toast appears. It then animates a fake pipeline and shows a hard-coded **72 % HIGH** alert (made for Kerala) **for whatever region the user picked**.
- `LifelinePanel.jsx`: on failure it loads an 865 KB canned Navi Mumbai dataset for any location. Its `showNotification` is a stub that only `console.log`s, so the user never sees the warning.
- `apiStore.js` / `data/endpoints.js`: an "API terminal" that types out canned JSON for a non-existent `api.cosmeon.io`. `data/districts.js` generates random "history".
- The README markets "20 GADM districts of the Bangladesh Delta" and "< 30 min latency". Neither exists.

### 4.2 The forecasting "AI" learns a synthetic rule, not floods
- The training label `Flash_Flood_Risk` is "already computed in dataset_gen.py" (`run_ingest_real.py` docstring). It is a **programmatically generated label** over 5.8 M weather rows, with imbalance 1:893.
- Evidence: in the team's own model comparison, **Ridge regression matches the 2-layer LSTM** (PR-AUC 0.952 vs 0.951, ROC-AUC 0.926 vs 0.926). A linear model matching a sequence model means the label is a near-linear function of the inputs, i.e. a rule.
- So the model answers "does this weather match the generator's rule", not "will this place flood". This is the *AI as marketing* failure the revival must remove.
- Serving fetched live Open-Meteo weather. That instinct is good and worth keeping.

### 4.3 The district risk "districts" are invented
`get_district_subdivisions()` hard-codes neighbourhood lists for 7 Indian cities and 6 states. Every other place becomes the strings `"North X"`, `"South X"`, `"East X"`, `"Central X"`, which are **geocoded through Nominatim** and padded to 8 × 8 km boxes. The composite is a hand-tuned additive point system shown without explanation. Everything requires Google Earth Engine service-account credentials that this project never had configured.

### 4.4 The lifeline engine's best part is unused
The engine does real graph analysis: OSMnx road network, flood mask on edges, a `restricted_view` crisis graph, dual-pass Dijkstra, `FULLY_ACCESSIBLE / LIMITED_ACCESS / CUT_OFF` and detour factor. **The frontend never calls it.** It only calls `/flood-infrastructure`, which lists buildings in a circle and marks **every** one `flood_risk: true`. The flood zone is always a hypothetical circle, never the flood SAR actually detected. Defaults are hard-coded to Navi Mumbai, with a hard-coded fallback facility list.

### 4.5 SAR detection: sound core, real bugs
`flood_analyzer.py` is the strongest code in the project. It does log-ratio change detection, JRC permanent-water exclusion, connected components, consolidation-based noise confidence and a depth proxy. Problems:
- **Area bug:** `pixel_area_km2 = (deg_w·111.32)·(deg_h·111.32)` ignores `cos(latitude)`. Flood areas are over-estimated by ~10 % at 25° and ~55 % at 50° latitude.
- It uses a fixed `-1.25 dB` threshold for every place and season (the README promised Otsu; never implemented). There is no absolute post-event water test and no terrain mask, so radar shadow on slopes reads as flood.
- Hard dependency on **Google Earth Engine** with an unconfigured service account. The Space is dead.
- Output is only statistics plus a matplotlib PNG. **There is no geometry**, so the globe can't draw the flood and lifeline can't use it.
- Runs are global and anonymous: `GET /runs` exposes every user's runs.

### 4.6 Security
| Issue | Where |
|---|---|
| **Razorpay key material in `VITE_*` vars.** Vite inlines every `VITE_*` var into the public bundle, and `VITE_RAZORPAY_KEY` holds a non-`rzp_` value (likely the key secret). | `.env`, `frontend/.env`, `SubscriptionSection.jsx` |
| **Cloudinary API key (full) and secret prefix committed** in the README env table → **rotate** | `README.md` @ `e0627c1` |
| "Payments" are frontend-only: no server order, no signature verification, plan never updated. Anyone can "upgrade" free; real payments change nothing. | `SubscriptionSection.jsx` |
| Default JWT secret `"your-secret-key-change-in-production"` is used when the env var is unset | `api/auth.py` |
| Google OAuth has no `state` (login CSRF), and the JWT is returned in a URL query string | `api/index.py` |
| Token kept in `localStorage`; payload decoded client-side and trusted | `useAuth.js`, `main.jsx` |
| Logout blacklist is an in-memory `set()` that resets every cold start | `api/auth.py` |
| No rate limiting, no password policy, `email: str` unvalidated | `api/index.py` |
| ML APIs: `allow_origins=["*"]` and no auth, so anyone can trigger expensive jobs | all Spaces |
| The same secrets `.env` is copy-pasted into **3 files** | root, `frontend/`, `mongo/` |
| 2 critical / 3 high npm vulnerabilities | Spline dependency tree |

Apart from the Cloudinary key, git history contains only placeholder secrets.

### 4.7 Frontend architecture
- Hand-rolled tab routing with `pushState`. `react-router-dom` is installed but unused, and deep links and the back button are broken.
- Monolithic pages: `FloodInsights.jsx` 45 KB, `CesiumGlobe.jsx` 23 KB. Inline styles fight Tailwind.
- Dead code: `cosmeonApi.js`, `apiStore.js`, `mapStore.js`, `districts.js`, `endpoints.js`, `SatelliteOrbit`, `DistrictHexMap`, `LogFeed`, `useScrollNavigation`.
- Spline (≈4 MB JS, and the source of the npm criticals) exists only as a login background.
- Emoji used as UI icons, colour-only status, missing focus styles, no skeletons, raw error strings.
- The identity (ink black, gold, ivory serif, mono labels, cinematic Earth film) is distinctive and **is kept**.

### 4.8 Ops / DX
The README's setup instructions don't work end to end: they start servers whose code isn't in the repo. There is no CI, lint config, formatter or docker-compose. There are five deploy targets and three env schemas.

## 5. Keep / replace decisions

| Component | Decision | Why |
|---|---|---|
| Visual identity, landing film | **Keep, optimise** | Distinctive; needs lazy loading and lighter frames |
| Cesium globe as the workspace | **Keep, rebuild** | Product's centre of gravity; needs full-bleed layout, working imagery and real layers |
| SAR change-detection algorithm | **Keep, fix** | Sound approach; fix area, add adaptive threshold, terrain mask and polygon output |
| GEE ingestion | **Replace** → Microsoft Planetary Computer STAC (Sentinel-1 RTC, JRC GSW, Copernicus DEM, ESA WorldCover) | Same satellites, **no credentials**, verified working 2026-12-21 |
| LSTM + synthetic dataset | **Replace** | New model trained on **real GDACS flood events** with ERA5 antecedent weather and GloFAS discharge, evaluated against baselines |
| Live weather fetch (Open-Meteo) | **Keep** | Extended with GloFAS river discharge (Open-Meteo Flood API, verified) |
| Risk pipeline | **Replace** | Real OSM admin boundaries; transparent hazard × exposure × vulnerability index with drivers |
| Lifeline engine (`engine.py`, `utils_geo.py`) | **Keep, integrate** | Real graph logic; connect it to detected flood polygons and expose routes |
| `api/` + `mongo/` auth | **Replace** | One auth module: httpOnly cookie, OAuth `state`, rate limits |
| Mongo + Neon + SQLite | **Consolidate** → SQLAlchemy (SQLite dev/test, Postgres prod) | One store with ownership relations and migrations |
| Razorpay frontend flow | **Replace** with server-side orders, signature verification and plan quotas, disabled honestly when keys are absent | Current flow is fake and leaks keys |
| Spline login background | **Remove** | 4 MB and the npm criticals, purely decorative |
| Mocks, API terminal, random districts | **Delete** | Fake functionality |

## 6. Root causes

1. **Distributed ownership without integration:** four people, five services and no shared contract, so the frontend papered over gaps with mocks.
2. **Closed-credential data source (GEE):** the core pipeline only ran on its author's Space.
3. **No ground truth for the ML:** the team needed labels, so it generated them.
4. **No tests:** nothing caught the area bug, the routing bug or the fake fallbacks.
