# Testing report

State on 24 December 2026, branch `main`. GitHub Actions runs the lint, tests and builds on every push.

## Automated

| Suite | Command | Result |
|---|---|---|
| Backend lint | `cd backend && ruff check .` | clean |
| Backend tests | `cd backend && pytest -q` | **181 passed**, 1 `live` deselected |
| Backend coverage | `pytest --cov=app` | **83 %** of `app/`; **90 %** excluding the live-network adapters (`http`, `osm`, `pc`, `places`: 24–38 %, exercised by live runs) |
| Live detection | `pytest -q -m live` | `test_live_sindh_2022` passes against Planetary Computer |
| Frontend lint | `npm run lint` | clean |
| Frontend tests | `npm test` | **50 passed** (API client, place search, report map, guard, session, validation, area limits, outline handoff) |
| Frontend build | `npm run build` | passes |
| Dependencies | `npm audit --omit=dev` | 0 vulnerabilities |
| E2E smoke | `npm run e2e` | 4 specs: landing, inline login validation, guard redirect, 404 |

Offline tests use synthetic rasters and graphs with known answers. Some examples:
- a planted flood rectangle must be found in the right place and at the right size;
- permanent water and steep slopes must be excluded;
- speckle must be removed;
- NaN regions must be reported as invalid, not flooded.

Network adapters are monkeypatched; nothing in the default suite touches the internet.

Notable regression tests:
- `test_load_network_errors_instead_of_hanging`: the OSMnx hang.
- `test_default_hub_moves_to_dry_ground`: the default hub was always flooded.
- `test_forecast_without_model_fails_cleanly`: a 503 with no quota spent.
- `test_verify_is_one_time_and_bad_signature_cannot_reset`.
- `test_deleting_analyses_does_not_refund_quota`.
- `test_paid_plans_jump_the_queue`.
- `test_runs_past_the_deadline_fail_at_their_next_stage`.
- `test_restart_fails_running_jobs_and_resumes_queued_ones`.
- `test_spa_is_served_with_a_content_security_policy`.

## Live verification

Run in a browser (Playwright) against the dev and production builds, with real data:

| Check | Result |
|---|---|
| Detection, Larkana District, 2022 (settings before 24 December) | 1,121.6 km² newly flooded (23.1 % of observed land), severe, high confidence; Otsu split −3.17 dB |
| Detection control | Smaller Larkana box: 369 km² in 2022, 0.07 km² in the dry 2021 season (level none) |
| Risk, Kolhapur District (outline) | 12 talukas from geoBoundaries; Shirol first |
| Risk, Larkana District, with the 2022 detection | Flooded now: Gambat 54 %, Larkana 24 %; report table and chart show the column |
| Lifeline, Vashi, default circle | 48 facilities: 20 accessible, 3 limited, 25 cut off; 61 km of road closed; hub moved 1.1 km to dry road and marked on the globe |
| Lifeline from a deep-linked detection | Place and outline carried over |
| Forecast without a model | Inline "model unavailable" message on the form, quota unchanged |
| Forecast, Vashi, 22 Dec 2026, trained model | Succeeded: peak signal 8 % (none) on all 7 days, 0 mm rain forecast; drivers and briefing rendered |
| Model evaluation (grouped CV by event, 5,226 samples) | ROC-AUC 0.733, PR-AUC 0.517; 3-day rain alone 0.706 / 0.462; Brier 0.169 vs 0.196 base rate; overconfident above 0.8 (see `backend/ml/MODEL_CARD.md`) |
| Methodology page | Shows the served card: metrics, baseline, held-out calibration table, limitations |
| Restart of the backend while signed in | "Can't be reached" with retry, no sign-out |
| Production build with CSP (landing, signup, workspace with ion imagery, report, PDF export) | 0 console messages |
| Docker image | Health (db ok), SPA root and deep link 200, signup 201, HSTS and X-Frame-Options present, runs as uid 10001 |
| Compose with Postgres 17 | Migrations to head, signup writes a row, lifeline succeeds (51 s on a cold cache), 187 KB GeoJSON served |
| Layout | Checked at 390 px, 768 px and desktop: landing, workspace idle and with a result, report. The 768 px walk found two defects, both fixed |

## Not verified

- **Lighthouse scores.** Not measured.
- **A repeatable live journey spec.** A scripted journey passed every step on the live site on 24 December 2026: sign-up, all four analyses (forecast 27 s, lifeline 192 s, risk 237 s, detection 78 s), PDFs and map downloads, sharing, privacy between accounts, password change and account deletion; only the four offline checks are in CI.
- **Razorpay checkout against a real account.** The disabled path and signature logic are tested; the live provider is not. Google sign-in was confirmed by hand on the live site.

## Known limitations surfaced by testing

- **Overpass mirrors.** They are slow or refuse requests at times. Analyses then fail with `upstream_unavailable` and a retry, rather than hanging.
- **Flat floodplains.** On very flat ground (Indus plain) the low-lying share saturates at 100 % in every unit, so hazard is then separated by recurrence and rain alone.
- **Facility labels.** They appear only below 4.5 km camera height, to keep dense cities readable.

## Free-tier host: 512 MB, 0.1 CPU (22 Dec 2026)

One container, all four analyses in a row on real data, no out-of-memory kill:

| Analysis | At 0.1 CPU | At 1 CPU |
|---|---|---|
| Detection, Larkana 2022 | 128 s | 55 s |
| District risk, Kolhapur | 7 min | 163 s |
| Forecast, Karachi | about 10 s | about 10 s |
| Lifeline, Vashi | about 110 s | 179 s |

Lifeline time depends mostly on how busy Overpass is. Peak memory was 455 MiB at 0.1 CPU and 475 MiB at 1 CPU: the
margin is thin, so keep one job worker. Denser road networks and larger boundary files than these are untested.

## Road network rewrite (24 Dec 2026)

| Check | Before (OSMnx) | After (`services/roads.py`) |
|---|---|---|
| Greater Mumbai, build the network: extra memory | about 1.4 GB | about 110 MB |
| Greater Mumbai, build the network: time on a laptop | 59 s | 1.8 s (3.3 s with flood, routing and ranking) |
| Vashi, distances from three starts, with and without a flood | reference | identical at all 8,258 reachable points |

Vashi in a real browser against a local server: 5 to 7 s from pressing Run to the result, roads downloaded by the browser.

**On a real flood** (Larkana region, August to September 2022, 3,500 km², local server): radar found 951 km² of new water,
and lifeline then took 9 s: 11 of 28 hospitals and health units cut off, and five stretches ranked. The first, 712 m,
reconnects two health units.

**Live site** (`f7b6136`, two full journeys): Vashi took 8 to 21 s (290 s before) and Kolhapur risk 80 s in the second
journey (159 s before). Neither journey was fully clean: screenshots of the globe timed out on three steps in the first and
on one in the second, after the results had loaded. The test browser draws without a graphics card, at about 5 frames a
second; the same detection result ran at 60 frames a second on ordinary Intel graphics.

**Live site** (`c986345`, one full journey on a real graphics card): every step passed, from sign-up to deleting the account.
Forecast 31 s, lifeline 21 s, district risk 105 s, detection 83 s. The only error logged was the normal 401 before signing in.

## Detection against an independent flood map

[Sen1Floods11](https://github.com/cloudtostreet/Sen1Floods11): 5 km tiles whose water was labelled by hand, mainly on Sentinel-2
optical images within two days of the radar pass. The labellers could also see the radar image, so the labels are not fully
independent of it. `backend/validation/sen1floods11.py` runs the app's own steps on them.

Test and Bolivia tiles, never used to choose a setting: 91 tiles, 10 floods, 278 km² of labelled water. The Paraguay tiles are
missing because the archive has no radar scene for that date.

| | Marked pixels that are water | Water found | Overlap (IoU) |
|---|---|---|---|
| New flood water, before | 84 % | 28 % | 27 % |
| **New flood water, now** | **81 %** | **39 %** | **36 %** |
| All water, before | 90 % | 50 % | 48 % |
| **All water, now** | **88 %** | **58 %** | **53 %** |

- **What changed:** the darkness limit went from -15 to -14 dB, the change threshold is capped at 3 dB instead of 6, and a
  majority filter replaced an erosion that removed narrow water. These were chosen on the 75 validation tiles.
- **Why not looser:** -13 dB scored higher (43 % found, 39 % overlap) but marked 2.9 % of a US farmland box as flooded in months
  without a flood; -14 dB marks 1.7 %. Across 24 boxes in quiet months the average went from 0.7 % to 1.0 %, most of it one
  Indian river box in the early monsoon.
- **By flood (overlap):** Nigeria 66 %, Cambodia 65 %, Bolivia 51 %, Spain 44 %, India 24 %, Somalia 18 %, USA 14 %, Pakistan 13 %,
  Ghana 11 %, Sri Lanka 1 %. In Pakistan, Ghana, Somalia and Sri Lanka, 78 to 89 % of the labelled new water is brighter than
  -15 dB, so it does not look like open water in this radar channel.
- **Room left:** the benchmark's own radar map, from the VH channel, scores 48 % on new water. Adding VH to ours gained 3 to 5
  points on the validation tiles and would double the download, so it was left out.
- **Larkana, 2022, same dates:** 1,487 km² (45 m pixels) or 1,372 km² (82 m, as on the free server). With later dates 873 km²,
  where the old settings fell to 277. Same small box: 461 km² in the flood, 0.4 km² in May 2021 (reported as no flood), 6.9 km²
  in August and September 2021 (the old settings gave 3.8).

## Big cities on the free server

The first live run of Delhi crashed the server: it ran out of its 512 MB. Bengaluru failed because its map was too big for the
browser to send and the server's own download was refused. After the fix, in a container with the same limit:

| City | Road points | Peak memory before | Peak now |
|---|---|---|---|
| Mumbai | 336,000 | 252 MB | 203 MB |
| Bengaluru | 437,000 | 327 MB | 251 MB |
| Delhi | 754,000 | 461 MB | 344 MB |

The largest flood the form allows, 20 km around the centre of Delhi, closes 103,000 roads. It used to reach the limit and hang;
it now takes 5 s and 315 MB. Results are unchanged.
