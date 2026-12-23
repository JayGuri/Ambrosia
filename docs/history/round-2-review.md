> Historical record from 22 December 2026. The issues below describe an earlier version; see [IMPLEMENTATION_LOG.md](../../IMPLEMENTATION_LOG.md) for what changed.

# AMBROSIA — Independent product review, round 2

Build reviewed: http://localhost:8020 (commits 4fee580..4156108, branch `revival`), 2026-12-22. Viewports walked: 1440×900, 768×1024 and 390×844. Screenshots are in `.playwright-mcp/` with the prefix `r2-`.

Real runs this round (fresh account `reviewer+r2a@example.org`, all via the UI):
- Detection: Larkana District, 2022 windows (about 3.3 min).
- Lifeline: Vashi, what-if circle (19 s).
- Forecast: Karachi and Dhaka (about 7 s).
- District risk: Kolhapur; Larkana (cancelled).
- Share link opened anonymously, PDF export, the offline-mid-job test, the pre-2015 dates failure path, an unknown analysis id, an unknown path, a bad share token, and Lighthouse (landing, mobile).

Not exercised: a place with no radar scenes (only the pre-2015 case), Google sign-in, Razorpay, SMTP password reset (disabled here: `/api/auth/providers` returns `password_reset:false`), `prefers-reduced-motion` visuals, the Render/VM deployment configs, the "waking" notice (only seen in the code at `Guard.jsx:11`), refund behaviour on a provider failure, and share-link revocation. Neither Docker nor :8030 was touched.

## 1. Verdict

This is a large and real improvement. Most of the round-1 harm is gone. A dropped connection now shows "Connection lost. Reconnecting… last update 0:12 ago" and resumes on its own. Detection shows elapsed time, "usually 2 to 6 minutes" and a working Cancel. The forecast is "flood signal 9/100, not the chance of a flood". The lifeline circle is "Scenario… No flood was observed". Reports carry reference and check periods, per-analysis sources, GeoJSON/CSV and a working anonymous share link. Account management, serving (gzip, immutable assets, a real 404, OG tags) and the phone workspace are all fixed. A first-time visitor can now run a real example from the landing page and trust what they read.

What still stands between this and "I'd send it to a district office":
- The phone landing page is still broken (header collision, no Plans, no menu).
- The headline Larkana example on the landing page cannot be reproduced from the UI, and the tool is far more sensitive to window choice than anywhere stated: 1,122 km² "Severe" there against 276.5 km² "High" in my run of the same place and event.
- Search still ranks an Uzbek village above Navi Mumbai's Vashi and shows OSM jargon such as "County" and "State District".
- Reports still have no map and no key on the radar panels.
- A few globe details remain (the forecast marker label, the legend covering "Map credits").
- There is no recovery or contact path for a locked-out user on a deployment without email.

None of this needs fake data.

## 2. Scores against round 1

| Area | R1 | R2 | Why |
|---|---|---|---|
| First impression | 8 | 9 | Real Larkana run with dates and attribution on the landing page; honest copy; OG tags |
| IA / navigation | 6 | 7 | Footer has Sign in, Privacy, Terms and Data sources; share page; the methodology header and the Contact/Help gap remain |
| Workspace UX | 5 | 8 | Ranked search with types, "Searching…", chip with ×, Run explains why it is off, cancel, quota shown, plain stages |
| Globe | 6 | 7 | Zoom/home/zoom-to-result, legend, hover names, scenario circle. Forecast label box, legend over credits and the missing result auto-focus remain |
| Result clarity | 5 | 8 | Signal N/100, Scenario, "Land analysed", the rain date and "not safe", counts by type. Window sensitivity is not disclosed |
| Reports | 5 | 7 | Periods, sources, downloads, share. Still no map or radar key; PDF drops the table; nested scroll |
| Trust / methodology | 7 | 8 | "How to read these numbers", level thresholds, calibration table. The weak top bin and the missing ROC baseline are not discussed |
| Copy | 6 | 8 | One date format; plain drivers. Small leftovers: "Sept"/"Sep", "Icu…" |
| Visual design | 8 | 8 | Unchanged; the Larkana panel on the landing page is a real asset |
| Accessibility | 6 | 8 | Arrow-key tabs work (verified), focus moves to the result heading, Lighthouse 100, 44 px menu. Not walked end to end by keyboard |
| Performance | 4 | 7 | Globe chunk 4.0 MB → 1.09 MB over the wire; `immutable`; the globe loads fast. Cesium/frames/poster have 1-day caching and `logo.png` is 239 KB |
| Resilience | 3 | 8 | Reconnect, cancel, refunds in policy, 404/403 copy, real 404 status. Server-validation errors are toast-only |
| Completeness | 4 | 7 | Change password, sign out everywhere, export, delete, privacy, terms, share, downloads. No email verification, no reset without SMTP, no contact |

## 3. Round-1 findings re-checked

Status: **Fixed** / **Partly** / **Not fixed** / **Not re-tested**.

| ID | Status | Evidence |
|---|---|---|
| R1-01 polling dies offline | **Fixed** | Offline 12 s during a detection: "Connection lost. Reconnecting… last update 0:12 ago. The analysis keeps running on the server." After going back online, progress resumed with no reload (`r2-offline-1440.png`; `useJob.js:51-58` wakes on `online` and `visibilitychange`). |
| R1-02 4.5 min, no ETA/cancel | **Fixed** | "RUNNING 0:05 … 8% · usually 2 to 6 minutes. You can close this tab: the result will be waiting in your archive. Cancel analysis". Plain stages ("Combining 6 radar passes from the reference period"). Actual run about 3.3 min, inside the hint. Cancel on a risk run gave "CANCELLED: This analysis was stopped before it finished." in under 3 s (`r2-cancelled-1440.png`). |
| R1-03 "probability" label | **Fixed** | "Highest flood signal 9/100", "FLOOD SIGNAL BY DAY, OUT OF 100", and "It is not the chance of a flood." directly under the headline (`r2-forecast-1440.png`). |
| R1-04 circle worded as real flood | **Fixed (one leftover)** | Title "Lifeline scenario · Vashi · 1.1 km circle", a dashed "Scenario" badge, "What-if… No flood was observed.", "WOULD BE CUT OFF", and the archive badge reads "Scenario". Leftover: the caveat still says "Any road that touches the flood area…" and the legend says "Flood area". |
| R1-05 building first / transient 422 | **Partly** | The Railway result is now last and each option has a type and size. But "Vashi" still returns the Uzbek village first (see R2-04). Server-side rejections still appear only as a toast (see R2-03). |
| R1-06 stale results clickable | **Fixed (partly verified)** | "Searching…" shows while typing; the chosen place becomes a chip with ×. I did not repeat the fast-click race. |
| R1-07 dates absent | **Fixed** | Title "…· 25 Aug – 20 Sep 2022"; "HOW THIS WAS RUN" gives Reference period "Wed 1 Jun 2022 to Sun 10 Jul 2022", Period checked, passes, threshold, resolution. The reference period appears only at the bottom of the report, and the panel title shows only the check period. |
| R1-08 4 MB uncompressed | **Fixed** | GlobeStage 1,085,985 bytes over the wire with `content-encoding: gzip`; `cache-control: public, max-age=31536000, immutable` on `/assets/*`; `no-cache` on the page. Cesium, frames and poster get `max-age=86400`. |
| R1-09 account basics | **Partly** | The Account page has Change password, Sign out everywhere, "Download my data" and "Delete my account…". Privacy and Terms exist. Reset by email is code-complete but off here, so the login page has no recovery. There is no email verification and no contact (R2-08). |
| R1-10 thin report | **Partly** | Added: downloads, share, "How this was run", sources. Still missing: a map of the extent, a key or scale on the radar panels, and the nested scrolling table. The PDF still drops the table and chart. |
| R1-11 PDF over-attributes | **Fixed** | The detection PDF lists only Sentinel-1 RTC/Planetary Computer, JRC GSW and Copernicus DEM. The lifeline report lists OSM/Overpass only. |
| R1-12 risk score/rounding | **Fixed** | "Scores include forecast rain for Tue 22 Dec 2026 to Thu 24 Dec 2026 (up to 12 of 100 points)…"; "'Low' means lowest in this area, not safe."; list and briefing both say Hatkanangle 35; "Little rain is forecast… A wet spell would raise them." |
| R1-13 ambiguous detection stats | **Fixed** | "LAND ANALYSED 1,889 km²", explained as the part of the 1,910 km² place the radar saw in both periods, minus 20.6 km² of permanent water. "RADAR DROP: Strong … not a depth." |
| R1-14 globe controls/legend/labels | **Partly** | Added: + / − / zoom-to-result / home, a layer-following legend, a "Basemap shows today's map or imagery, not the analysis period" note, and hover names ("Goldcrest High School · reachable"). Not fixed: the forecast marker's label is still an unreadable dark box with dashes (`r2-forecast-1440.png`, `r2-forecast-390.png`). New: the legend covers "Map credits" (R2-06). |
| R1-15 failed jobs burn quota | **Fixed in policy (not exercised)** | The form says "Failed runs caused by a data provider do not count." The pre-2015 rejection left the count at "5 of 10". I could not trigger a provider outage. |
| R1-16 tabs / keyboard / focus | **Fixed (mostly)** | ArrowRight on "Flood detection" moved to "Flood forecast" with `aria-selected=true`. After a run, focus lands on the result `<h2>`. aria-controls/tabpanel were not inspected. |
| R1-17 share/export | **Fixed** | "Share link" gave `/s/<24-byte token>`. The anonymous page shows the full read-only report with a "Run your own analysis" link. The API payload had no user fields. Files: anonymous `GET /api/analyses/:id/files/…` → 401, `/api/shared/:token/files/…` → 200. A bad token shows "This link does not work". Revocation was not tested. |
| R1-18 mobile | **Partly** | The app is fixed: a 44 px "Menu", a bottom sheet at 354 px with "Show map", and a controls column. The landing header is not (R2-01). |
| R1-19 IA | **Partly** | The footer has Methodology · Data sources · Privacy · Terms · Sign in. The landing header still has no Sign in. The methodology header is still only "Open workspace". There is no Help or Contact anywhere. |
| R1-20 unknown id | **Fixed** | "This analysis does not exist, or it belongs to another account." with "Open your archive". |
| R1-21 soft 404 | **Fixed** | HTTP 404; title "Page not found · Ambrosia"; `noindex`. |
| R1-22 copy | **Fixed (small leftovers)** | One date format. "Wettest day in last 7: 0.3 mm, below what is usual on days without floods." Leftover: "20 Sept 2022" in the report against "20 Sep" in the title. |
| R1-23 landing over-promise | **Fixed** | "…which days ahead look like past floods, and who it would cut off." |
| R1-24 methodology readability | **Partly** | The "How to read these numbers" table gives level thresholds per analysis; the model card has a calibration table; the text explains why 60/100 is not 60%. The weak top bin is not discussed (R2-09). |
| R1-25 date wording | **Fixed** | "Reference period (normal conditions)" / "Period to check", plus the Custom-dates tip. |
| R1-26 archive | **Fixed** | Search, type and status filters, per-row ✕ delete, titles carry place and period. |
| R1-27 lifeline dead end | **Partly** | Circle centre and routes-start can be set with "Place on globe". For Larkana the chain is still a dead end: "Lifeline access needs an area under 3,600 km²; run a detection on a smaller place to check roads." |
| R1-28 counts/names | **Partly** | "Cut off by type: 17 of 26 hospitals, 8 of 22 schools." and a full facility table with CSV in the report. The briefing still truncates "…Lotus Multispeciality Hospital and Icu…". |
| R1-29 contrast/motion | **Not re-tested visually** | Lighthouse a11y 100. Helper text looks better in the screenshots. I did not verify `prefers-reduced-motion` visuals (an emulated run showed 0 CSS animations on `/`). |
| R1-30 security | **Partly** | `/api/docs` and `openapi.json` are disabled when `env == "prod"` (`main.py:117-118`). This instance is not prod, so both are 200. I could not verify prod. Sign out everywhere exists (token revocation). The Cesium/Bing keys are still client-visible; domain-restrict them. |
| R1-31 SEO/social | **Fixed** | `og:*`, `twitter:card`, a dynamic sitemap (6 URLs), `robots.txt` with `Disallow: /app`, `/s/` and `/reset-password`. |
| R1-32 visual/template | **Partly** | The real Larkana panel replaces the generic hero. The Plans section is unchanged (R2-12). |
| R1-33 plans/account | **Partly** | "Signed in with email and password" fixed. The landing still shows ₹399/₹799 with "Billing not configured" ×2 and "Sovereign". |
| R1-34 / R1-35 polish | **Fixed / partly** | Run explains why it is off ("Search for and choose a place first."). The late-polygon indicator was not re-checked. |

## 4. New and remaining issues, ranked by harm to a real user

### R2-01 [major] Landing page on a phone is still broken (R1-18 not fixed here)
- Where: `/` at 390 (`r2-landing-390.png`).
- What: The "AMBROSIA" wordmark overlaps "Methodology", "Plans" has 0×0 size (hidden), and "Open workspace" wraps onto two lines. There is no menu. The app got a proper Menu; the landing did not.
- Who: the phone first-visitor, which is the most likely first contact (a link shared on WhatsApp). The first screen looks broken.
- Fix: reuse the app's menu pattern below ~480 px (Methodology, Plans, Sign in, Open workspace), and make the CTA one line ("Open workspace" at 14 px or "Open app").

### R2-02 [major] Landing example is not reproducible and the tool's sensitivity to the chosen windows is undisclosed
- Where: `/` "A real run" panel (`r2-landing-1440-s4600.png`) against my Larkana run (`r2-detect-result-1440.png`).
- What: The landing shows "1,122 km² newly flooded land · 23.1% · Severe · −3.17 dB" for "June 2022 compared with 25 August to 10 September 2022". My run of the same district and event, reference 1 Jun–10 Jul and check 25 Aug–20 Sep, gives 276.5 km² · 14.6% · High · −2.46 dB. That is about a 4× difference in area and one severity level, from a 10-day change in the second window. Neither the landing text ("June 2022") nor the methodology says results move this much with the windows. The landing does not give the exact reference dates, so a visitor cannot reproduce the example.
- Who: a journalist who re-runs the example and gets a different headline; an official comparing two runs a week apart.
- Fix: give the exact windows under the example, with a "Try this run" button that pre-fills the form. Add a Limitations bullet and a one-line "Results depend on the windows you choose; compare like with like" in the result panel. Consider showing a sensitivity band (for example, the result with the two nearest-window variants) before presenting a single number.

### R2-03 [major] Server-side form rejections are a toast only
- Where: Detection with 2010 dates (`r2-precheck-toast-1440.png`).
- What: The API correctly refuses ("Sentinel-1 data starts in 2015 — choose later dates." HTTP 422) and the quota is not spent (still "5 of 10"). But the message is a transient toast; the date fields are not marked, and the button gives no persistent reason. Nothing in the form tells the user before submit that 2010 is impossible. The planned "radar pre-check" is not visible in the form. A user on a slow phone can miss a 4-second toast.
- Fix: a client check for the 2015 limit. Persist any server `fields` error next to the field (the API already returns `details.fields.params`). Keep the toast as secondary.

### R2-04 [major] Search ranking and place-type vocabulary
- Where: "Vashi", "Karachi", "Larkana", "Dhaka" (`r2-search-vashi-1440.png`, `r2-search-390.png`).
- What: For "Vashi" the order is: "Village · 1 km², Vabkent District, Uzbekistan"; "Suburb · Navi Mumbai"; "Railway · Vashi Station Road". The Uzbek village outranks the 1.2-million-people Navi Mumbai node. Type labels are OSM jargon that mislead: "County · 1,902 km²" for a Pakistani district, "State · 20,412 km²" for Dhaka Division, "State District", "City" for a division including sea (Karachi Division, 5,840 km², polygon extends into the Arabian Sea). A first-time user in Navi Mumbai will pick the wrong one half the time.
- Fix: rank by Nominatim `importance`/population, then type. Map admin levels to plain words ("District", "Division", "Locality", "Village"). Show the country as a separate bold token so "Uzbekistan" is visible on the first line.

### R2-05 [major] Reports still have no map, no key on the radar panels, nested scroll
- Where: `/app/analyses/:id`, 1440 and PDF (`r2-report-detect-1440.png`, `r2-report-detect-mid-1440.png`, `ambrosia-detection-45795754.pdf`).
- What: A shared or PDF report has no map of the place or the flood; the four radar panels have no colour key or scale (what do red and blue in "Change" mean?); the 25-row patch table scrolls inside the page; the PDF drops the chart and table and breaks "How this was run" across pages 1–2 with a title orphan ("2022"). The only chart is still patch area by rank.
- Who: anyone using the report outside the globe, which is the whole point of sharing.
- Fix: put a static map (flood polygons over the basemap) in the report and PDF. Add "Red = darker after (more water), blue = brighter" and a scale. Replace the nested-scroll table with a "Show all 25" expander, and include the table in the PDF.

### R2-06 [minor] Legend sits on top of "Map credits" (attribution partly hidden)
- Where: /app at 1440 with any result (`r2-forecast-1440.png`, `r2-risk-1440.png`). "Map credits" is a faint link at the bottom right, overlapped by the legend card.
- Fix: move the legend left of the controls or above credits, and give credits a solid background.

### R2-07 [minor] Forecast marker label on the globe is unreadable; sparkline has no day labels
- Where: forecast result at 1440 and 390 (`r2-forecast-1440.png`, `r2-forecast-390.png`).
- What: The label above the marker is a dark box showing only seven dashes. The sparkline in the panel has the values (8 8 8 8 9 9 9) but no weekdays, so "9/100 on Sat 26 Dec" cannot be located on it.
- Fix: label it "Dec 22–28: highest 9/100" in light text, and put weekday initials under the bars.

### R2-08 [minor] No recovery or contact path on a deployment without email
- Where: /login (`r2-login-1440.png`), footer.
- What: With SMTP unset, `password_reset:false` hides "Forgot password?" entirely. A locked-out user sees nothing. The footer has no Contact or Help. `/reset-password` without a token says "This link is incomplete. Ask for a new link" (the link target depends on the same hidden flow). No email verification either.
- Fix: when reset is off, say "Password reset needs email, which this deployment has not set up. Ask the operator at <address>." Add a Contact line to the footer (a mailto is free).

### R2-09 [minor] Model card: weak top bin and the advertised baseline are not shown
- Where: /methodology.
- What: The calibration table shows the 0.8–1.0 bin with 49 rows, mean predicted 0.88 but observed 0.63. The levels table still calls 80 and above "severe". The ROC-AUC baseline for "3-day rain alone" (0.706, the number in the product brief) is not on the page; only PR-AUC 0.462 is shown against 0.517. The model is stamped "TRAINED 22 DEC 2026 · 11:00".
- Fix: add a line saying the top bin is sparse and over-confident, and show baseline ROC-AUC beside the model's. Consider capping the top level at "High" until the bin has enough rows.

### R2-10 [minor] Lifeline level "High if any is cut off"
- Where: /methodology "How to read these numbers" (lifeline row). Real-flood chain from a detection was not run.
- What: One cut-off school among 48 facilities gives the same level as 25. For real floods this inflates severity and makes the badge uninformative.
- Fix: scale by share cut off, or show the badge as "N of M cut off" without a severity word.

### R2-11 [minor] Mobile sheet stays small after a result; the briefing is below the fold
- Where: /app at 390 after a forecast (`r2-forecast-390.png`).
- What: The sheet stays at ~354 px; the result headline fits, but the briefing and caveats need a manual drag. The marker label also overlays the map (R2-07).
- Fix: on success, expand to half height and keep the map visible above it.

### R2-12 [minor] Plans block on the landing page
- Where: `/` bottom.
- What: Prices (₹399, ₹799) with disabled "Billing not configured" buttons, shown to a public visitor. "Sovereign" is still the top tier name.
- Fix: collapse to "Free for now: 10 analyses a day" until billing is configured.

### R2-13 [minor] Facility names truncated; not clickable in the panel
- Where: lifeline briefing at 1440: "…Lotus Multispeciality Hospital and Icu…".
- Fix: truncate on word boundaries, and make names buttons that fly to the facility.

### R2-14 [minor] Reference period appears only at the bottom of the report; the panel title shows only the check period
- Where: detection report and panel.
- Fix: show "Reference 1 Jun–10 Jul 2022 · Checked 25 Aug–20 Sep 2022" in the header block.

### R2-15 [polish] Assets and tablet layout
- `logo.png` is 239 KB for a 26 px mark. `frames/*.webp` are gzip-encoded (wasted CPU, no gain). Non-hashed static files (Cesium, frames, poster) are cached 1 day only.
- At 768 the globe is centred in the full viewport and is half-hidden behind the panel (`r2-app-768.png`); re-centre it in the visible area.
- The daily limit is still 10. In about an hour of normal review I used 5, and the signup copy still says only "daily analyses".
- Unconfirmed: the consent line on signup ("By creating an account you agree to the terms and privacy notice.") may not be linked; I could not check while signed in.

## 5. Keep this

- The "Connection lost. Reconnecting… last update 0:12 ago" line and the resume behaviour.
- The elapsed-time/typical-duration/Cancel running panel, and "Failed runs caused by a data provider do not count."
- "Flood signal N/100" with its disclaimer directly beneath, the Scenario badge and "No flood was observed.", and "Land analysed … minus … permanent rivers and lakes."
- The risk panel's "Scores include forecast rain for Tue 22 Dec 2026 to Thu 24 Dec 2026 (up to 12 of 100 points)… 'Low' means lowest in this area, not safe."
- "How this was run" with explicit periods, scene counts, threshold and per-analysis sources; GeoJSON and CSV downloads; the anonymous share page.
- The "How to read these numbers" table with the exact level thresholds.
- The real Larkana panel on the landing page, with Copernicus attribution (once R2-02 is addressed).
- The account page: change password, sign out everywhere, data export, delete account; the clear Privacy and Terms pages.
- Search results with type and size, "Searching…", the place chip, and Run that says why it is off.
- 404 with real status and `noindex`; the clear "does not exist, or belongs to another account" message; the sitemap and OG tags; gzip and immutable caching.
- Lighthouse on `/` (mobile): Accessibility 100, Best Practices 100, SEO 100, Agentic 100.

## 6. Top 5 to fix next

1. R2-01: phone landing header (menu).
2. R2-02: make the landing example reproducible and disclose window sensitivity.
3. R2-04: search ranking and plain place types.
4. R2-03: persistent field-level errors for server rejections.
5. R2-05: map and key in the report and PDF.
