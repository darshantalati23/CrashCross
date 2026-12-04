# Validation record

## EDAgent intelligence upgrade: baseline before changes (2026-12-04)

Measured on `c4a1b44` (Windows 11, Python 3.13.7, Node 22.16.0) before any application change.

- API tests: 208 passed. Node frontend tests: 10 of 10 passed. Production web build succeeded.
- `scripts/verify_site_data.py`: 749 checks passed and 1 failed. The failure is the existing root
  notebook checksum mismatch caused by Windows line endings.
- New black-box benchmark (`python api/tests/benchmark.py`, AI disabled, synthetic data, expected
  values computed with plain pandas): **38 of 124 cases passed (30.6%)**.

  | Category | Passed |
  | --- | --- |
  | Simple numbers | 12 / 17 |
  | Entity spelling and identity | 15 / 26 |
  | Column spelling | 1 / 10 |
  | Multi-turn context | 4 / 20 |
  | Clarification replies | 1 / 12 |
  | Complex intentions | 0 / 20 |
  | Charts and intervals | 0 / 14 |
  | Unsupported requests | 5 / 5 |

  The old local planner mostly declined and asked the user to enable AI. Several chart and complex
  cases expect operations and chart fields that did not exist yet, so those two rows measure
  missing features as well as routing. The same author wrote the benchmark and the upgrade, so it is
  a regression target, not an independent estimate of accuracy on unseen wording.

## EDAgent reliability upgrade (2026-12-03)

- Baseline at `fa8fd04` passed 71 API tests, seven frontend checks and the production build. The
  Windows research verifier passed 749 checks and reported one root notebook CRLF mismatch.
  The root and public notebook paths point to the same Git blob.
- The private workbook was read locally. Independent calculations used the 107 complete assessments
  among 108 named records and 109 imported rows. The old lookup found no abbreviated-name match
  and returned only the total for the exact name. The upgraded workspace completed the original
  comparative question locally and matched independently calculated metric ranks and means.
- The synthetic workbook regression reproduces missed middle names, equal totals, a summary formula and
  a cached zero for missing inputs. The old lookup would miss “Maya Rao”. The upgraded answer resolves
  the name, and returns 27 against a reference mean of 27 with a tied rank of 2 of 4 at the 50th percentile.
- Local Uvicorn through the Vite proxy passed upload, comparison, chart/ZIP parity and session deletion.
  Phone, tablet and desktop browser layout and interactions remain unverified. Node tests cover the
  request contract, cancellation, render output and restoration controller.
- The updated API suite passed 205 tests, including 120 deterministic benchmark cases. All nine
  Node frontend checks passed. The production build and TypeScript check passed.
- Synthetic Groq smoke selected `openai/gpt-oss-120b` and correctly summed East revenue to 10.
  The successful run took 1.59 seconds end to end and made three provider calls, all HTTP 200.
  Initial runs returned a shorthand discriminator. The planner now normalizes the approved shorthand
  before schema validation. Other providers are covered by mocked tests.
- No hosted deployment verification was performed. The production branch and publication bundle were outside the diff.

## Downloadable notebook & HeroArt update (2026-12-01)

- `python scripts/verify_site_data.py`: 750 checks passed, 0 failed (100 published files in
  `web/public/data/site_manifest.json`, including `resources/EDA_IT462_Submission_IPYNB.ipynb`
  matching root SHA-256 `7b00c6442016700b288364e1ec5309f3eb85bcaaa73ca25eb591db8728b7df6e`).
- `api/.venv/Scripts/python -m pytest api/tests -q`: 69 passed (ran outside the sandbox).
- `cd web; npm run build`: succeeded; `web/dist/data/resources/EDA_IT462_Submission_IPYNB.ipynb`
  verified in Vite build output alongside `web/vercel.json` static `/data/` pass-through.

## Final v7 submission candidate (2026-12-01)

- Data gate and verifier: 745 checks passed including all published SHA-256 checks, final report
  figure and table numbering, and representative research values and denominators.
- Production frontend build, 69 API tests and four existing frontend regressions passed. The API
  suite reports one existing Starlette/AnyIO deprecation warning.
- Browser: desktop and mobile navigation, representative exact-value hover, drag zoom, reset,
  final figures and maps, Book and Scroll, corrected PDF contents links, Appendix H and the final
  PDF download. The downloaded PDF matched the root checksum.
- Synthetic CSV through the Vite API proxy: three profiled rows, one missing cell, two matches for
  a full-table filter and an Alpha chart total of 10. The browser file picker timed out. Grounded
  AI paths use the fake planner in the tests. A live provider call was not made.
- The exact notebook is excluded, so there is no public notebook checksum comparison. See HANDOFF.

## Full-table lookup round (milestone 9, historical v6)

- Final checks passed: `python scripts/verify_site_data.py` (763 checks),
  `api/.venv/Scripts/python -m pytest api/tests -q` (69 tests), `cd web; npm run build`,
  and `node --test scripts/test-api-timeout.mjs` (4 regressions). API tests ran outside the sandbox
  so local asyncio sockets worked. One existing Starlette/AnyIO deprecation warning remains.
- Lookup regressions cover a named record outside the top 20, a match at row 200,000, case/space
  normalization, literal substring matching, leading-zero and large numeric IDs, duplicate names,
  missing marks, typed filters, AND/OR, sorting before pagination, zero matches vs empty pages,
  subset statistics, rejected malformed queries, no-AI row search, deterministic chat/export output,
  partial-table summaries, and retaining computed results when explanation quota is exhausted.
- Supplied XLSX: loaded with the existing parser and verified the corrected full-table lookup
  and server-written answer against its actual cell values. Read-only; private records are not in Git.
- No live provider calls: planning is tested with fake responses; Gemini/Grok transports remain
  covered by mocked HTTP. The user's Render key is not available to this workspace. Actual host
  deployments and every possible natural-language interpretation are not verified by these tests.

## Gemini provider/model round (milestones 7–8)

- Milestone 7: Vercel's TypeScript failure reproduced locally, resolved by deleting unused
  `supplementary.tsx`; 763 data/UI checks, 30 API tests and production build passed (`2aa147e`).
- Multi-provider chat: provider adapters and mocked transport checks added (`9f687b6`).
- Milestone 8: Gemini 3.1 Flash Lite default plus free-tier presets checked against Google's
  official pricing; explicit checks bypass listing, Auto is bounded at 20 s server-side, browser
  check/body timeout is 25 s, cancellation/stale responses covered. 763 data/UI checks, 43 API tests,
  3 frontend regressions and production build passed (`d2853c2`).

## QA-fix round (milestone 6)

- `python scripts/verify_site_data.py`: 763 passed, 0 failed (adds 14 UI regression checks: explicit axis
  types, layout cloning, magma_r stops, grid-map reset, removed panels/sections, no dead repo link, PDF link
  resolution and page clamp).
- `pytest api/tests`: 30 passed (adds: HTML+ZIP export escaping, leading zeros, no silent coercion,
  identifier vs measurement, bins/top_n/heatmap edge cases).
- `npm run build`: success.
- Browser (desktop and 627×690): 23 charts on Visualization with no numeric data on category axes; Fig 3.2
  annual line spans 9,863–12,908 (= CSV); Fig 3.3 linear axes; Ch5 calibration points equal
  `calibration_bin_counts.csv` and the diagonal is a line; Fig 2.2 magma_r. Report: contents link →
  §3.1 opens spread 16–17 (`?page=17`); list-of-tables link → page 13; scroll mode link → page 25 at top;
  page-50 external links open in a new tab; `?page=51` → 50; zoom buttons disable at limits. Figures 4.1/4.2
  crops render from the PDF and enlarge in a dialog. EDAgent UI: leading-zero ZIPs kept with a note,
  `record_id` identifier, exported report has 3 script elements and no raw injected markup.
- Not verified: fullscreen (needs a real user gesture); the PDF has no internal link that points to an
  earlier page, so a backward *link* could not be clicked; backward navigation was exercised via toolbar.

## Earlier record


Environment: Windows 11, Node 22.16.0, Python 3.13.7, Chromium (Claude desktop browser pane).

## Export run

- `analysis/v6-export-20261120-08/COMPLETE.json` present, no `INCOMPLETE.json`; status
  `validated_with_documented_report_differences`; `required_checks_passed: true`.
- Manifest SHA-256 recomputed by the build script and equal to COMPLETE.json.
- Report PDF in the repository root has the export's baseline hash (`1e429cee…`).
- Only one run exists locally; the catalogue mentions an earlier `-06` run path as provenance only.
  No missing or failed required artifacts. 4 documented report differences (see DATA_MAPPING).

## Data bundle — `python scripts/verify_site_data.py`

`749 checks passed, 0 failed (55 frontend data references checked)`:
hash of every published file vs `site_manifest.json` and vs the export manifest (byte copies);
access class of every file; no internal artifacts; representative report values, including
248,810 rows / 191 fields / 205,544 known outcomes, annual low 9,863 (2020) and high 12,908 (2016),
77,476 common-era records and 3,233 serious/fatal, pedestrian 496/1,846 = 26.87%, night 5.86%,
OR 10.63 and dark/no-streetlight q 0.077, rear-end OR 0.45, χ² 3159.84 / V 0.2020,
HGB AP 0.1548 / AUC 0.6921, LR AUC 0.6990, RF-no-collision 0.0517 / 0.5461, queue 310/1,385,
cluster sizes 38,811/17,472 and shares 3.16–5.28%, silhouette 0.1172, 2024 valid hours 387,
speed-limit completeness 94.64%, coordinate audit 4.16 m / 36.91 m / 2,146, grid maxima 2,409 and 472;
every data path referenced in `web/src` exists. Notes raised: two CI roundings in the report prose
(pedestrian upper 12.10 vs 12.0946; rear-end lower 0.40 vs 0.3949) — shown on the site.

## API — `api/.venv/Scripts/python -m pytest api/tests -q`

`24 passed`: health/limits (no key leakage); CSV upload, kinds, missing counts, mean equals pandas;
JSON (3 layouts), JSONL, TSV, XLSX with sheet list; invalid type/empty/bad JSON/bad layout/bad XLSX/oversize;
7 valid chart specs and value equality with pandas group sums; 7 invalid chart combinations with clear
messages; chat disabled without key (503); chat with fake model: grounded answer, ungrounded numbers
withheld, decline, clarify, unknown column, non-approved operation ("exec_python") refused; BYOK refused
when disabled; HTML/JSON/ZIP exports; idle expiry → 404 `session_not_found`; delete; CSV formula-injection
guard; rate limiter; validation error shape.

## Frontend

- `npm run build` (tsc + vite): success. Plotly cartesian chunk 1.40 MB (479 KB gzip), pdf.js 364 KB, app ≈ 62 KB gzip.
- Production preview (`vite preview`): every tab loads; 23 Plotly charts on Visualization; data,
  manifest and SPA fallback return 200; EDAgent connects through the proxy.
- Responsive: at 375×812 no tab has page-level horizontal scroll; charts use compact margins on phones.
- Report reader: book mode at 1440×900 shows spreads (16–17 → 18–19 with page-turn leaf); `?page=17`
  deep link opens the right page in scroll mode; page counter follows scrolling; text layer present;
  pdf.js failure path displays the native viewer (observed during a dev-server race, since fixed).
- EDAgent in the browser: upload (CSV via file input) → overview with automatic date conversion →
  bar/line/histogram charts → session restored after reload → chat disabled notice → exports downloaded
  (HTML with 4 charts, ZIP 10 KB) → unknown session returns 404.

## Not exercised

- Live Anthropic, Gemini and Grok API calls (no keys in this environment). Gemini/Grok are tested only against
  mocked HTTP (`api/tests/test_providers.py`: key headers, model discovery, Auto, invalid key, unavailable model, grounding). The Anthropic SDK call path
  (`providers.Anthropic.complete`, refusal handling, fallbacks parameter) is untested against the real service.
- Actual Vercel and Render deployments (instructions only; no accounts used).
- Screen-reader walkthrough and reduced-motion emulation (code paths reviewed, not tested with AT).
- Very large uploads near the 200k-row limit on a 512 MB instance.
