> Historical record from 22 December 2026. The issues below describe an earlier version; see [IMPLEMENTATION_LOG.md](../../IMPLEMENTATION_LOG.md) for what changed.

# AMBROSIA — Independent product review, round 1

Reviewed against the production build at http://localhost:8020 on 2026-12-22. Viewports walked: 1440×900 and 390×844. 768×1024 was not walked (see section 5). Screenshots are in `.playwright-mcp/` with the prefix `r1-`.
Real runs done: detection (Larkana, 2022 floods), district risk (Kolhapur, Larkana), lifeline (Vashi, circle), forecast (Karachi). Also: PDF export, bad login, unknown analysis id, too-large area, empty search, offline mid-job, Lighthouse (landing), header and cache checks.

## 1. Verdict

AMBROSIA has a distinctive identity and honest bones. The "no simulated data" rule is visible in the copy, results carry caveats, the severity scale pairs colour with a glyph, and the real runs (Larkana detection, Kolhapur risk, Vashi lifeline) produced plausible, well-framed output. A first-time visitor understands the product on one screen. What stops it being trustworthy in the hands of a district official or journalist is a cluster of problems at the edges:

- A job silently freezes forever when the connection drops.
- Detection takes about 4.5 minutes against a "10 s to 2 min" promise, with no cancel.
- Reports omit the date windows, so they cannot be cited.
- The forecast is labelled "probability" in the UI while its caveat says it is not one.
- The lifeline "flood" is a user-drawn circle but is worded as a real flood.
- The search box ranks a building footprint first and then fails with a transient toast.
- The weak-connection and mobile story is thin: a 4 MB uncached, uncompressed globe bundle, a landing header that collides on phones, and no password reset or account deletion.

None of this needs fake data to fix. It is honesty and robustness work.

## 2. Scores (1–10)

| Area | Score |
|---|---|
| First impression | 8 |
| IA / navigation | 6 |
| Workspace UX | 5 |
| Globe | 6 |
| Result clarity | 5 |
| Reports | 5 |
| Trust / methodology | 7 |
| Copy | 6 |
| Visual design | 8 |
| Accessibility | 6 |
| Performance | 4 |
| Resilience | 3 |
| Completeness | 4 |

## 3. Findings (most severe first)

### R1-01 [major] Resilience — Job polling dies on one network error; progress freezes forever with no message
- Where: /app?a=<id>, 1440 (`r1-offline.png`).
- What: I started District risk (Larkana), went offline at ~15% "Reading terrain", then came back online. The panel stayed on "RUNNING … Reading terrain 15%". After 45 s online it was still at 15%. No "connection lost" notice, no retry, no timeout. Reload is the only recovery.
- Who: the Sindh official on a weak phone connection, which is the core persona.
- Evidence: `frontend/src/features/workspace/useJob.js:19-21` — the `catch` sets `error` but never reschedules `poll`. `ResultPanel.jsx:87` only renders the error when `!a`, so with an analysis already loaded the error is swallowed.
- Fix: keep polling with backoff on network errors. Show a persistent "Reconnecting… last update 12 s ago" line. Re-poll on the `online` and `visibilitychange` events. Never leave a spinner that has stopped updating.

### R1-02 [major] Workspace UX — Detection takes ~4.5 min; no ETA, no cancel, wrong expectation
- Where: /app, Larkana detection with the 2022 windows, 1440 (`r1-detect-running.png`).
- What: Observed about 290 s: 3% → 8% → 18% → 29% → 39% → 55% → 65% → done, against "10 s to 2 min". Stage text is jargon: "Compositing 6 before scenes (ascending)". There is no elapsed time, no estimate and no Cancel. The progress bar's 4% minimum width makes 0% look started. The run also spends one of 10 daily analyses.
- Who: anyone in an emergency or on a metered connection.
- Fix: show elapsed time and a typical-duration hint. Add Cancel. Use plain stage names ("Finding radar passes", "Comparing before and after"). Say that the result will be waiting in Archive if the tab is closed.

### R1-03 [major] Result clarity — Forecast says "Probability %" and "Peak 9%" while the caveat says it is not a probability
- Where: forecast result, Karachi, 1440 (`r1-forecast-1440.png`).
- What: The sparkline caption reads "PROBABILITY % BY DAY". The headline reads "Peak 9% on Sat, Dec 26". The real caveat ("It is not the chance that a flood will happen.") sits further down the scrolling panel. The product rule is that the score must say it is not a real-world chance, yet the label beside the numbers says the opposite.
- Who: journalists and residents, who will quote "9% chance of flood". Also NGOs ranking places by it.
- Fix: rename to "Flood signal". Put the one-line disclaimer directly under the headline number. Never use "probability" in the UI, PDF or archive.

### R1-04 [major] Result clarity — Lifeline "flood" is a user-drawn circle but is worded as a real flood
- Where: Lifeline, Vashi, default "Circle at place centre", 1440 (`r1-lifeline-1440.png`, `r1-archive-390.png`).
- What: The briefing says "25 of 48 hospitals and schools around Vashi are cut off", "60.8 km of road run through the flood area and are treated as closed" and "24 facilities stand inside the flood area". No flood exists; it is a hypothetical 1,100 m disc. The archive then shows a red "Severe" badge for it. The title "Lifeline access · Vashi" says nothing about scenario or radius.
- Who: a journalist or NGO who screenshots it. It is the closest thing in the product to fabricated impact, even though it is computed honestly.
- Fix: for circles, headline "Scenario: if a 1.1 km circle around Vashi were flooded…". Put the radius in the title and archive row. Use a "Scenario" badge, not a severity level. Default to chaining from a real detection when one exists.

### R1-05 [major] Workspace UX — Search ranks a building first; the run then fails with a transient toast
- Where: /app, search "Vashi", 1440 (`r1-lifeline-form-1440.png`, `r1-lifeline-422.png`).
- What: Result 1 is "Vashi, Vashi Station Road, Vashi, Navi Mumbai…", a ~100 m building. Result 2 is a village in Uzbekistan. The real locality is result 3. Picking result 1 sets radius to 100 and the server answers 422. The only feedback is a toast: "Area is too small — pick a town, district or region." Client `validate()` (`ToolForms.jsx:41-58`) has no minimum-area check, and the error is not inline.
- Who: everyone; this is the brief's own test case.
- Fix: rank localities and admin areas above buildings and roads. Show place type and extent in each option. Add a minimum-area client check with a persistent inline message.

### R1-06 [major] Workspace UX — Stale search results stay clickable while a new query is pending
- Where: /app search, 1440.
- What: After typing a new query the old list stays visible and clickable until the debounce and response complete. I typed "Pakistan", then "Larkana District", and clicked the first option. It selected the stale Pakistan result and the form kept showing "This area spans 2,375,080 km²". The same happened with "Vashi Navi Mumbai", which re-selected the Vashi station. Two runs were wasted, one of them ~5 min.
- Evidence: `PlaceSearch.jsx:17-27` — items are replaced only on response, not cleared on input.
- Fix: clear or dim the list on input. Show a "Searching…" row. Show the chosen place as a chip with a clear button, because the input text and the real selection can disagree today.

### R1-07 [major] Reports — Date windows are absent from the report, panel and PDF
- Where: /app/analyses/:id for Larkana (`r1-report-1440.png`, `r1-report-lower-1440.png`), PDF `ambrosia-detection-507ba432.pdf`.
- What: The header shows "Dec 22, 2026, 12:34 PM", which is the run time. The before window (2022-06-01→07-10) and after window (2022-08-25→09-20) are never stated, nor the pass dates. A 2022 event therefore reads as "newly flooded land" on a 2026 date. The PDF is identical in this respect.
- Who: journalists and researchers, who cannot cite or reproduce it, and anyone opening the archive weeks later.
- Fix: put "Before: 1 Jun–10 Jul 2022 · After: 25 Aug–20 Sep 2022" in the header, panel and PDF, plus a "How this was run" block. Do the same for forecast issue date and the risk rain date.

### R1-08 [major] Performance — 4 MB globe chunk served uncompressed with no cache headers
- Where: `curl -I` on `/assets/GlobeStage-BlezxZU5.js` and `/assets/index-D-U-CBX4.js`.
- What: With `Accept-Encoding: gzip` the response is `content-length: 4004344` with no `content-encoding`. It gzips to about 1.0 MB, so the wire cost is 4× too high. There is no `cache-control` on hashed assets, so nothing is cached as immutable. dist sizes: assets 5.4 MB, `cesium/` 7.7 MB, landing frames 2.5 MB (120 webp requests on `/`). The globe is pure black for several seconds with no loader (`r1-app-1440.png` against `r1-app-1440-b.png`).
- Who: the weak-connection official.
- Fix: add gzip/brotli (or a CDN). Set `Cache-Control: public, max-age=31536000, immutable` on `/assets/*` and `/cesium/*`, `no-cache` on `index.html`. Add a globe loading state. Lighthouse performance was not run (the tool excludes it), so these are header and size measurements.

### R1-09 [major] Completeness — No password reset, email verification, password change or account deletion
- Where: /login, /signup, /app/account; `backend/app/routers/auth.py`.
- What: Only signup, login, logout, me, PATCH me and Google exist. A forgotten password is a permanent lockout. There is no "Forgot password?" link, no password change, no delete account, and no data export. Signup accepts any email-shaped string with no verification and no terms or privacy line.
- Fix: a free transactional email tier covers reset and verification. Add account deletion and short privacy and terms pages linked from the footer and signup.

### R1-10 [major] Reports — Thin report: no map, no legend on radar panels, nested scroll table, chart adds little
- Where: /app/analyses/:id, 1440 (`r1-report-lower-1440.png`).
- What: The four radar panels have no scale, axes or key; the red/blue change image is unexplained. There is no map of the extent. The only chart is the top 12 patch areas, with bare numeric x labels 1–12 and blue-on-black axis numbers. The 25-row patch table scrolls inside the page scroll. "Level: Moderate" on a 7.5 km² patch is never defined. The PDF drops the chart and table, and its header repeats the title three times.
- Fix: add a static AOI map with the flood to report and PDF. Add a key and scale to the radar panels. Chart flooded area by admin unit or land cover. Offer GeoJSON/CSV download. Define patch levels.

### R1-11 [major] Trust — PDF footer lists sources the analysis did not use
- Where: PDF for detection.
- What: "Data: Copernicus Sentinel-1, GloFAS, ERA5, OpenStreetMap, GDACS." A detection uses Sentinel-1 plus masking layers (per the methodology page), not GloFAS, ERA5 or GDACS. Also "276.5 km2" lacks the superscript used in the first line.
- Fix: build the attribution per analysis kind.

### R1-12 [major] Result clarity — Risk scores vary with today's rain and can understate flood-prone districts
- Where: Kolhapur District risk, 1440 (`r1-risk-1440-b.png`).
- What: Top is Shirol 45 "Moderate"; the other 11 sub-districts, including Karvir (Kolhapur city), are "Low". Kolhapur is notoriously flood-prone (2019, 2021). The methodology says 25% of hazard is forecast 72 h rain (full at 150 mm), so a dry December run scores lower than a monsoon run. The panel never says the score includes next-72-hour rain or on which date. The list shows "Hatkanangle 35" while the briefing says "Hatkanangle (34)" (list uses `Math.round` at `ResultPanel.jsx:64`; briefing uses another path). "Low" is drawn green, which reads as "safe".
- Fix: show the structural score and the rain modifier separately, with the rain date. Fix the rounding mismatch. Use a neutral ramp for low. Say "lowest in this district, not safe".

### R1-13 [major] Result clarity — Detection stats are ambiguous: "Area", "Of area", "observed land", "deep"
- Where: detection panel (`r1-detect-result-1440.png`).
- What: The panel shows "Flooded 276.5 km²", "Of area 14.6 %", "Area 1,910 km²". The briefing says "14.6% of observed land". The Larkana polygon looks much larger than 1,910 km², so the reader cannot tell that 1,910 is the observed land after exclusions. I could not confirm the exclusion share (unconfirmed). "Depth class: deep" has no unit and reads like metres of water; the methodology calls it a proxy.
- Fix: "Land analysed 1,910 km² of N km² (excluded: steep, permanent water, no data)". Rename depth to "Radar drop strength (proxy for depth)" with a tooltip. Use one term throughout.

### R1-14 [major] Globe — No controls, no on-map legend, no labels, unreadable label box
- Where: all four analyses, 1440 (`r1-detect-result-1440.png`, `r1-risk-1440-b.png`, `r1-forecast-1440.png`).
- What: There are no zoom, home or zoom-to-result buttons. There is no map legend: the blue flood colour is unexplained, risk polygons have no names or colour key, and the dotted grey normal routes are unlabeled. The forecast marker's label is an unreadable dark box with dashes. The basemap is current Bing imagery under a 2022 flood overlay, with no note that it is not from the analysis period. Cesium's "Upgrade for commercial use." sits on the product surface. Facility markers' hover names were not confirmed (unconfirmed).
- Fix: add a control cluster (zoom, reset, zoom to result). Add a legend that follows the active layer. Add names on hover and tap. Label basemap imagery as context.

### R1-15 [major] Resilience — Failed jobs consume daily quota
- Where: `backend/app/security.py:199-204`, `routers/analyses.py:54`.
- What: Quota is claimed at creation and is not refunded on failure. I used 7 of 10 in about 30 minutes, some on wasted runs. An upstream outage costs the user analyses. The signup copy says "daily analyses" without the number, and the count is visible only on the Account page.
- Fix: refund on failures caused by upstream errors. Show "7 / 10 today" in the workspace.

### R1-16 [major] Accessibility — Tab pattern incomplete; unnamed link; completion not announced
- Where: tool tabs (`ToolForms.jsx:90-94`), 1440.
- What: `role=tablist/tab` is used but ArrowRight does not move focus or selection (verified: focus stayed on "Flood detection"). There is no `aria-controls` or `tabpanel`. The globe is `role=application` with no keyboard alternative. The Cesium "Data attribution" link has no accessible name in the snapshot. Completion is only a vanishing toast, and focus is not moved to the result.
- Fix: implement roving tabindex and arrow keys, or use buttons with `aria-pressed`. Announce completion in the live region and focus the result heading. Name the attribution link.

### R1-17 [major] Completeness — Results cannot be shared or exported
- Where: /app, report.
- What: Every analysis is private to the account (`owned()` in `analyses.py`). There is no share link and no CSV/GeoJSON export, only a PDF that drops the table. An NGO needing to send a district map to a logistics lead must screenshot.
- Fix: add an opt-in revocable read-only share link and GeoJSON/CSV download. Both fit a free tier.

### R1-18 [major] Visual design / mobile — Landing header collides on phones; workspace sheet covers ~60% of the globe
- Where: / at 390 (`r1-landing-390.png`), /app at 390 (`r1-app-390.png`).
- What: The wordmark overlaps "Methodology", "Plans" disappears and "Open workspace" wraps to two lines. In the app the wordmark is hidden and four nav words crowd the bar. The bottom sheet opens at ~60% height so the globe is a sliver under Cesium credit text. By my count 10 controls on /app are under 40 px in a dimension.
- Fix: collapse the header into a menu under ~480 px. Open the sheet at ~35% with snap points. Move Cesium credits behind an info button, keeping attribution compliant.

### R1-19 [minor] IA — Landing header has no Sign in; no help, contact, privacy, terms or status links
- Where: / at 1440 (`r1-landing-1440.png`).
- What: Header is Methodology · Plans · Open workspace. "Sign in" appears only in the footer. A returning user clicks "Open workspace" and gets bounced to /login. The Methodology header has only "Open workspace".
- Fix: add Sign in to the header and a real footer with Help/Contact, Privacy, Terms and Data sources.

### R1-20 [minor] Resilience — Unknown analysis id offers "Try again"
- Where: /app/analyses/not-a-real-id (`r1-report-unknown.png`).
- What: "Analysis not found / We could not find that. / Try again". A 404 is not retryable, and "that" is vague.
- Fix: for 404/403 say "This analysis doesn't exist or belongs to another account" and link to Archive. Keep Retry for 5xx and network errors.

### R1-21 [minor] SEO / Resilience — 404 page is served as HTTP 200 with the landing title
- Where: /zzz (`r1-404-390.png`).
- What: The custom "Off the map" page is good, but it returns 200 and the title "Ambrosia: flood intelligence". Soft 404s hurt SEO. Expired-session behaviour was not tested (unconfirmed). Signed-out /app correctly redirects to `/login?next=%2Fapp`.
- Fix: add `noindex` and a distinct title on the 404 view, or return a real 404 status for unknown paths.

### R1-22 [minor] Copy — Mixed date formats, jargon and awkward phrases
- Where: forecast and detection panels.
- What: One forecast panel shows "Sat, Dec 26", "Sat 26 Dec" and "2026-12-22". "Rain on the day (0 mm, 35th percentile of non-flood days) lowers the signal" is unintelligible to a resident. "Compositing 6 before scenes (ascending)" is jargon. The headline ends "…(14.6% of observed land): high flooding." The risk heading is singular ("HIGHEST RISK SUB-DISTRICT") above five rows. The job title repeats directly under itself. The "New" text button is unclear. "Of area" is a fragment.
- Fix: one locale-aware date format with year. Plain-language drivers. Rename "New" to "New analysis".

### R1-23 [minor] Copy / Trust — Landing over-promises "where it is heading"
- Where: / hero.
- What: "see where the water is, where it is heading, and who it cuts off." There is no flood propagation model; the forecast is a 7-day matched-sample signal. The honest evidence (ROC-AUC 0.733 vs 0.706) lives only in the methodology model card.
- Fix: "where the water is, which days look flood-like, and who it cuts off". Add one line on forecast skill.

### R1-24 [minor] Trust — Methodology is honest but not readable for non-experts
- Where: /methodology, cross-checked with `Methodology.jsx`.
- What: Weights, thresholds and limitations are explicit and match what the run output showed (Otsu threshold -2.46 dB, scene medians, 20% detour rule). ROC-AUC, PR-AUC and Brier are shown with no plain reading, so a journalist cannot tell whether 0.73 is good. The regional mix of the 1,400 events is not shown, though Limitations claims regional bias. DEM/WorldCover/JRC sources appear here but not on the landing. I did not verify every coefficient against `backend/app/services` (partly unconfirmed).
- Fix: add a short "How to read this" box and per-region event counts.

### R1-25 [minor] Workspace UX — Detection form assumes a flood and gives no help choosing windows
- Where: detection form (`r1-app-1440.png`).
- What: The default "Last 30 days vs. 30 days before" is labelled "Before flood" and "After flood" although no flood is established. "Each window must be 6 to 60 days" has no explanation, and nothing says a 2022 event needs custom dates. There is no pre-check that radar scenes exist before a multi-minute run.
- Fix: rename to "Reference period" and "Period to check". Add guidance. Check scene availability before queuing.

### R1-26 [minor] Workspace UX — Archive has no search, sort or delete; titles are not distinguishable
- Where: /app/archive at 390 (`r1-archive-390.png`).
- What: Rows are readable, with level badge, kind, status and time. Delete exists only inside a report. Repeated runs share identical titles, and the analysed period is not in the title. The meta line wraps awkwardly ("DEC 22, / 2026, 12:34 PM"). The lifeline "Severe" badge is misleading (R1-04).
- Fix: include place and period in the title. Add delete, search and sort.

### R1-27 [minor] Workspace UX — Lifeline chaining is a dead end for large areas; hub and circle cannot be placed
- Where: Lifeline form; detection result.
- What: The circle is the default source even right after a detection. For Larkana, the chain button is replaced by "Lifeline access needs an area under 3,600 km²; run a detection on a smaller place to check roads." with no way to pick a sub-area. The circle and hub cannot be moved on the globe.
- Fix: let the user draw or drag the circle and hub. When the area is too large, offer a sub-district from the result.

### R1-28 [minor] Result clarity — Lifeline counts mix hospitals and schools; names truncated
- Where: lifeline result (`r1-lifeline-1440.png`).
- What: "25 of 48 hospitals and schools … are cut off" does not say how many are hospitals. The names list ends "…Lotus Multispeciality Hospital and Icu…", cut mid-word, and names are not clickable. A facility table in the lifeline report was not checked (unconfirmed).
- Fix: break counts down by type, make names fly to the facility, and include a CSV.

### R1-29 [minor] Accessibility — Low-contrast helper text; motion unverified
- Where: site-wide.
- What: Lighthouse on `/` (mobile): Accessibility 100, Best Practices 100, SEO 100. By eye, the faint helper text (e.g. "Each window must be 6 to 60 days…"), the mono labels and the blue chart axis numbers look low contrast. `prefers-reduced-motion` for the scroll film and fly-to was not tested (unconfirmed). Severity badges do not rely on colour alone (good).
- Fix: raise helper text to ≥ 4.5:1. Verify reduced-motion handling.

### R1-30 [minor] Security / privacy — Public API docs, exposed provider keys, stateless sign-out
- Where: `/api/docs` returns 200; network log.
- What: Swagger UI is live in production. The Cesium ion token and Bing Maps key are visible in requests (normal for Cesium, but they must be domain-restricted and quota-capped). Headers are otherwise strong: CSP with `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `nosniff`, referrer policy, httpOnly SameSite=Lax cookie, bcrypt, throttling and a generic 401 body. `script-src` includes `'unsafe-eval'` (Cesium) and `style-src 'unsafe-inline'`. Sign-out is stateless, so a stolen JWT stays valid until expiry (`security.py`, `issue_session`).
- Fix: disable or auth-gate `/api/docs` and `/api/openapi.json` in prod. Restrict the provider keys. Add a `token_version` for revocation.

### R1-31 [minor] SEO / social — No Open Graph or Twitter tags, no sitemap
- Where: `/` head.
- What: Only viewport, theme-color and description meta. No `og:*`, no `twitter:card`, no canonical. `/sitemap.xml` returns the SPA HTML with 200. `robots.txt` is `Allow: /` with no sitemap line and no `Disallow: /app`. Lighthouse SEO is still 100.
- Fix: add OG/Twitter tags with a share image (`poster.jpg` exists), a real sitemap, and `Disallow: /app`.

### R1-32 [minor] Visual design — Strong identity; a few templated spots
- Where: landing, workspace.
- What: Cormorant + DM Sans + mono on near-black with gold reads premium. Weak points: the plans section is a generic three-tier SaaS layout with "Billing not configured" repeated; the hero has a widowed "off." (`r1-landing-1440.png`); the landing never shows a real result image although Larkana would be a perfect hero. The full-page capture shows a ~1,600 px blank band for the scroll film, so I could not judge the film itself (unconfirmed).
- Fix: show a real result still on the landing. Hide paid tiers until billing works.

### R1-33 [minor] Completeness — Plans and account wording
- Where: landing Plans, /app/account (`r1-account-390.png`).
- What: Honest, but a public page showing ₹399 and ₹799 with disabled buttons looks unfinished and conflicts with the free-tier constraint. "Signed in with local" is odd wording. The Name field is empty by default. "Sovereign" is an odd plan name for a relief tool. Razorpay was not testable.
- Fix: "Signed in with email". Rename or hide paid plans until payments work.

### R1-34 [polish] Copy and controls — small items
- "Open workspace" appears twice in the hero view. "How it works" is a low-contrast ghost button. "Run flood detection" is enabled with no place chosen and then errors, instead of being disabled with a reason. The "Workspace" nav link had an empty `href` before hydration. Spelling "analyse" sits beside US-style dates.

### R1-35 [polish] Globe — Late geometry and short toast
- The risk polygons appear 2–3 s after the panel results with no indicator (`r1-risk-1440.png` shows only an outline; `r1-risk-1440-b.png` shows the fills). The "Analysis complete" toast sits over the globe and disappears quickly.

## 4. What's already good — keep it

- The "no simulated data" stance is visible in the copy: "Nothing is simulated, and when a provider is down you get the failure and a retry, not invented numbers."
- The severity scale: five levels, each with a label and a bar glyph, consistent across panel, archive and report.
- Briefings: plain headline, bullets, then a separate Caveats box on every analysis. The lifeline note "The place centre is flooded, so routes start from the nearest dry road, 1.1 km away" is the kind of honesty to keep.
- Client-side area-limit validation mirrors the server with a useful message ("This area spans 2,375,080 km². Detection supports up to 25,000 km², so choose a smaller place.").
- The detection result is excellent visually: the blue overlay inside the Larkana outline reads instantly. The PDF export works and is a clean one-pager.
- The methodology page states formulas, weights and limits, and loads the live model card (events, samples, AUCs, calibration).
- Security basics: CSP, X-Frame-Options, httpOnly SameSite cookie, bcrypt with a timing equaliser, layered login throttling, uniform "Email or password is incorrect."
- The custom 404 ("Off the map"), skip link, labelled fields, Lighthouse 100/100/100 on `/`.
- Detection → lifeline chaining and the `?a=<id>` deep link. Lifeline and forecast ran in ~6 s; risk in ~30 s.

## 5. Not covered / unconfirmed

- 768×1024 not walked. Lighthouse performance not run (the tool excludes it). Lighthouse covered `/` only, since the audit browser is unauthenticated.
- Not exercised: a "no radar scenes" place, expired-session mid-use, Razorpay, Google sign-in, the signup UI (API validation checked via curl), lifeline-from-detection chaining, report pages for risk, forecast and lifeline, a full keyboard-only walk, `prefers-reduced-motion`.
- Unconfirmed items are marked inline (R1-13 area figure, R1-14 marker hover, R1-21 expired session, R1-28 facility table, R1-29 reduced motion, R1-32 scroll film).
