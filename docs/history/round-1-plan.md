> Historical record from 22 December 2026. The issues below describe an earlier version; see [IMPLEMENTATION_LOG.md](../../IMPLEMENTATION_LOG.md) for what changed.

# Round 1 plan: fix the review, make it deployable for free

Source: [round-1-review.md](round-1-review.md) (35 findings) plus the free-tier measurements below. Execution is native (one implementer), then a fresh review round against the rebuilt site. Items are ordered by harm to a real user; each names the findings it closes.

## Global constraints
- No fake, simulated or placeholder data. A failure is shown as a failure with its reason.
- Free tiers only. Anything needing a paid service is off by default and hidden until configured.
- Every behaviour change carries a test (pytest or Vitest); UI changes are checked in a real browser at 390, 768 and 1440 px.
- Nothing is pushed or deployed without the owner's go-ahead.

## Free-tier facts measured (22 Dec)
- 512 MB / 0.1 CPU container: one detection OOM-killed the server (exit 137) before memory-aware compositing; startup took 42 s.
- Analysis imports were 3.2 s of 4.6 s startup; now lazy (1.5 s).
- Overpass: all three public mirrors returned 502 within 13 s during the reviewer's runs.

## Review focus (cases no single task's tests exercise)
1. A phone that loses signal mid-job and comes back: progress must resume without a reload.
2. A user who picks the first search result without reading it: the run must not waste a quota slot.
3. A journalist quoting a number from a screenshot: the number must carry its meaning (signal, scenario, observed land) on the same screen.
4. A report opened weeks later: it must say what period it describes.
5. A free host that sleeps: the first visit after idle must explain the wait, not show a blank page.

## A. Jobs that never silently freeze — R1-01, R1-02, R1-15, R1-20
- Polling retries with backoff on network/5xx errors, resumes on `online` and `visibilitychange`, and shows "Reconnecting… last update N s ago". Test: Vitest with a failing then recovering fetch.
- Running state shows elapsed time, a typical-duration hint per kind, plain-language stages, and that the result will wait in Archive.
- Cancel: `POST /analyses/{id}/cancel` marks the job cancelled; the runner stops at its next stage report. Test: pytest.
- Quota refund when a job fails for reasons outside the user's control (upstream, timeout, interrupted, internal); not for user-caused ones. Usage shown in the workspace ("3 of 10 today"). Test: pytest.
- 404/403 analysis pages say so and link to Archive; Retry only for 5xx/network.

## B. Numbers that carry their meaning — R1-03, R1-04, R1-12, R1-13, R1-22, R1-23, R1-25, R1-28
- "Flood signal" everywhere (panel, sparkline caption, archive, PDF); one-line disclaimer under the headline number.
- Circle lifeline = scenario: headline "Scenario: if a 1.1 km circle around Vashi were flooded…", title includes the radius, level shown as a neutral "Scenario" badge, not severity. Test: briefing pytest.
- Detection stats: "Land analysed X km² of Y km² (excluded: permanent water, steep slopes, no radar)", "Radar drop strength (depth proxy)". Test: result fields pytest.
- Risk: report the structural score and the 72 h rain contribution separately with the rain date; one rounding path; "low" uses a neutral colour and the panel says "lowest in this place, not safe".
- Lifeline counts by facility type.
- One date format with year everywhere; plain-language drivers and stages; "Reference period" / "Period to check"; landing claim matches the product.

## C. Search and forms that don't waste runs — R1-05, R1-06, R1-34, R1-25
- Rank places (admin areas, localities, water bodies) above buildings/roads; show type and size per option.
- Clear the list and show "Searching…" on input; the chosen place becomes a chip with a clear button.
- Minimum-area check client-side with an inline message; Run disabled with the reason until valid.
- Detection pre-checks radar availability before queuing (search is cheap) and fails fast without spending quota.

## D. Reports people can cite and share — R1-07, R1-10, R1-11, R1-17, R1-26
- Header, panel and PDF state the analysed periods (detection windows and pass dates, forecast issue date, risk rain date) and a "How this was run" block.
- Per-kind data attribution in the PDF and report.
- Report map: the result over a static basemap; key and scale on the radar panels; patch levels defined.
- Downloads: GeoJSON and CSV per analysis.
- Opt-in, revocable read-only share link (`/s/<token>`). Test: pytest (owner-only create/revoke, anonymous read, revoked = 404).
- Archive: delete, filter by kind, titles with period.

## E. Globe you can operate — R1-14, R1-35, R1-27
- Controls: zoom in/out, reset view, zoom to result. Legend that follows the active layers. Names on hover and tap. "Basemap: current imagery, not from the analysis period".
- Loading state while layers stream in; Cesium credits behind an info button (attribution kept).
- Click the globe to place the lifeline circle centre and hub.

## F. Accounts a person can manage — R1-09, R1-30
- Change password, delete account (cascades analyses), export my data (JSON).
- Password reset by email, enabled only when SMTP is configured (free tiers exist: Brevo, Resend). Tokens single-use, 1 h. Hidden when not configured.
- Session revocation: `token_version` on the user; logout-all and password change bump it.
- Privacy and terms pages, linked from footer and signup.

## G. Accessibility — R1-16, R1-29
- Tabs: arrow keys, roving tabindex, `aria-controls`/tabpanel. Completion announced in the live region and focus moved to the result heading. Attribution link named.
- Helper text and chart axes ≥ 4.5:1 contrast. Reduced motion verified on scroll film and fly-to.

## H. Mobile — R1-18
- Header collapses into a menu under 480 px; workspace sheet opens at ~35% with expand/collapse.

## I. Performance, SEO, hardening — R1-08, R1-21, R1-30, R1-31
- gzip for text responses; `immutable` caching for hashed assets and Cesium; `no-cache` for index.html. Test: pytest on headers.
- Globe loading state.
- `/api/docs` off in prod. OG/Twitter tags, sitemap, robots `Disallow: /app`; 404 view gets `noindex` and its own title.

## J. Landing and IA — R1-19, R1-24, R1-32, R1-33
- Header: Sign in. Footer: Methodology, Data sources, Privacy, Terms, Contact.
- A real result still in the landing (Larkana 2022, from our own run).
- Paid plans hidden when billing is not configured; "Signed in with email".
- Methodology: "How to read these numbers" and events by region.

## K. Deployment on free tiers
- Image passes a full analysis set in a 512 MB / 0.1 CPU container.
- Overpass resilience: longer patient retry across mirrors; shared cache for facilities and roads.
- A "waking the server" screen when the API is cold.
- Deploy targets, ready to run: Render (free web service) + Neon (free Postgres) via `render.yaml`; any VM (e.g. Oracle Always Free) via `docker compose` + Caddy for HTTPS. The owner picks and signs in; I wire the rest.

## Done means
Every item above is either verified in tests and in the browser, or explicitly deferred here with the reason. Then round 2: a fresh reviewer critiques the rebuilt site and this cycle repeats.
