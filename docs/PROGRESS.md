# Progress log (resume point for the next session)

Newest first. Keep short; details live in HANDOFF / VALIDATION.

## 2026-12-06 — EDAgent Phase 5B: audit resolution

- Branch `fix/edagent-production-audit-resolution`; not merged or deployed.
- Selected-column worker now names CRLF, LF and CR terminators, checks widths itself and reports specific, value-free errors; the exact frozen WPRDC CSV prepares 248,810 × 6 (4,223,702 bytes) and matches a strict reference cell by cell.
- Chat: negated scores, “that year”, period grouping, documented catalogue wording, measurement clarification and stale-context guards. Homepage 2024 wording corrected. BYOK confirmed off.
- Backend tests 985 → 1,234 and frontend 23 → 44 (replay, cleaning, limits, charts, chat). Groq was not evaluated live.

## 2026-12-06 — EDAgent Phase 5

- Preserved the 2012 population across bike follow-ups, asked for an ambiguous ranking measure and corrected grouped averages and frequency pies.
- Added a cancellable browser worker to select columns from large delimited files. The server receives the bounded full-record extract.
- Recorded completed calculations against their actual cleaning state and filters. Added offline Python, notebook, JSON and ZIP exports.
- Reran the original catalogue cases, executed exported workflows, measured synthetic large-file and concurrent workloads, and ran local browser checks. See [VALIDATION](VALIDATION.md).

## 2026-12-05 — EDAgent: fewer wrong refusals in chat

- Branch `feature/edagent-plan-checker-accuracy`; not merged or deployed.
- The AI-plan check accepts yes/no columns named in plain words, “daily” in one-row-per-day tables, month columns and
  restated conditions, each with a test that the wrong variant is still refused.
- An unnamed comparison column, or a figure per an unnamed thing, is offered in words and runs only after “yes”.
- Fixed local misreadings: “excluding missing X” selected the missing rows; “higher or lower” read as a column.
- Two independent review passes attacked the loosened rules; their reproduced cases are regression tests.
- New unseen set (129 turns, Groq): 66 correct, 7 silently wrong (two empty-result cases fixed afterwards). Local-only
  unchanged at 19. See VALIDATION.
- Next worth doing: follow-ups that drop the earlier period; the two local silent errors.

## 2026-12-05 — EDAgent Phase 4: grouping, matching and reversible cleaning

- Branch `feature/edagent-intelligent-data-cleaning`; not merged or deployed.
- “Average X by Y” groups by numbers and dates; a lone misspelt value is asked about; the full heading stays with a
  dataset open.
- Quality & Clean: eleven previewed operations, suggested fixes, cleaning from Chat, undo/redo/reset by replay, cleaned CSV
  and step exports, reports that disclose cleaning, saved copies that repeat it.
- Independent evaluation: accuracy targets not met (Groq basic 74%, follow-ups 47%, complex 42%); see VALIDATION.
- Fixed ten findings of an independent code review.
- Next worth doing: loosen `verify.py` where it rejects correct plans, then measure on a new unseen question set.

## 2026-12-05 — EDAgent Phase 3B: matching, compact chat and public datasets

- Branch `feature/edagent-smart-search-and-dataset-library`; not merged or deployed.
- Rows offers Matches, Contains and Starts with on one matching engine. Numbers inside labels are never changed;
  filters substitute only one clear label for “is”, and otherwise ask. Fixed a server error on “average Marks for
  Section 2”.
- Chat is a compact workspace with a composer that stays in reach, a short consent notice and settings behind one button.
- Public library of seven datasets (three bundled, four fetched from UCI with pinned hashes), with preview, provenance,
  examples, saved-copy and expiry support.
- Fixed eight findings of an independent review (search cache race, guessed exclusions in AI plans, units beside
  numbers, filtered-out labels, suggestion cost, late loads, a row note, malformed bodies).
- See VALIDATION for tests, live-source checks and measurements.

## 2026-12-05 — EDAgent Phase 3 practical chat and reports

- Groq is offered in Chat with first-use consent. Local planning runs first and interpretation has its own consent.
- Fixed the reported marks filtering questions on a synthetic workbook and preserved selected rows through sorting and averages.
- Moved role explanations into the import audit. Profile observations now appear in Overview.
- Detailed reports add missingness patterns, objective-focused associations, and eligible categorical and time analyses.
- See VALIDATION for test results and the limits of the synthetic evaluation.

## 2026-12-04 — EDAgent Phase 2: accuracy, generalisation and production readiness

- Branch `feature/edagent-production-hardening`; not merged or deployed.
- Plans are checked for dropped conditions and invented ones; the chosen AI provider is never swapped; conversation and
  clarification replies, statistics, report wording and AI-interpretation grounding were tightened.
- Fixed upload denial-of-service cases, unmasked private text sent to providers, a CSV misread that shifted every value
  (present in Phase 1), and memory that could exceed the free server (maths threads, large workbooks, upload bursts).
- Planner split into smaller modules; usability and keyboard fixes.
- 582 API tests pass. Sealed evaluations were far below the development sets and the targets were not met; see
  VALIDATION.

## 2026-12-04 — EDAgent intelligence, analysis and reliability upgrade

- Branch `feature/edagent-intelligence-and-analysis-upgrade`; not merged or deployed.
- Groq is the default planner. Unified name and column resolution, bounded conversation memory, answerable
  clarifications and multi-step plans.
- Analytical roles and date formats, automatic analysis, more chart types with explicit bins, shared global filters,
  offline EDA reports, state across tabs, optional saved copies and server work limits.
- The local planner no longer drops part of a question; it declines instead.
- 439 API tests, 10 frontend tests and the build pass. Independent question sets scored 73.3% and 71.9% on their
  first runs, below the targets for unseen wording. See VALIDATION.

## 2026-12-03 — EDAgent identifier display and spelling correction

- Display roll numbers and other identifiers verbatim in lookups, Rows, and HTML exports.
- Resolve clear spelling slips against the uploaded data and disclose the matched label. Close alternatives
  and weaker matches still require confirmation. The reported mean-and-median question now runs locally.

## 2026-12-03 — EDAgent reliability

- Added full-table entity resolution, separate cohort comparisons, stable roles and a structural import audit.
- Shared aggregation semantics across analyses and charts. Chat now supports local prompts, comparison
  follow-ups, structured ambiguity handling and server-rendered findings.
- Made provider use opt-in in the web workspace, bounded model checks, reduced provider inputs, and
  fixed passive session retention. Added a demo dataset and reproducible evidence in exports.
- Verified synthetic and private comparisons locally. The synthetic Groq smoke passed on
  `openai/gpt-oss-120b`. See VALIDATION for scope and the pre-existing notebook checksum mismatch.

## 2026-12-03 — GroqCloud provider for EDAgent
- Added GroqCloud model discovery and completions with `GROQ_API_KEY` and the existing per-request key option.
- Added mocked coverage for a server key, Auto model fallback, and the grounded chat path.
- All 71 API tests and the web production build passed. The site-data verifier passed 749 checks and found one pre-existing Windows checkout mismatch: the root notebook is CRLF and the published copy is LF. Git stores identical bytes for both.

## 2026-12-02 — Overview Act 03 copy & favicon cache-bust sync
- Removed the `All classifiers remain NOT_APPROVED_FOR_PRODUCTION.` line from the `Act 03 · Post-Crash Ranking` card in `web/src/pages/Overview.tsx` while keeping all boundary/retrospective ranking wording and manifest `review_status` intact.
- Updated `web/index.html`, `web/src/components/Layout.tsx`, and `web/vercel.json` to reference `/favicon.svg?v=2` and exclude `favicon.svg` from the SPA rewrite so browser tabs sync with the current header CrashCross logo.
- Verified `web` production build (`tsc -b && vite build`) and `web/dist/favicon.svg`.

## 2026-12-01 — Milestone 11: downloadable notebook and Overview hero animation
- Authorized and published `EDA_IT462_Submission_IPYNB.ipynb` (`public_candidate_reference`, byte copy
  in `web/public/data/resources/`) via `scripts/v7_publication_manifest.json` and `build_site_data.py`,
  removed the root `.gitignore` exclusion, and added the `Download .ipynb` action on Resources.
- Added `web/src/components/HeroArt.tsx` to `Overview.tsx`: a combined loop of topographic contours,
  road corridors with moving nodes, and intersection ripples in the CrashCross palette (`>= 1280px`,
  hidden on coarse-pointer/touch devices and respecting `prefers-reduced-motion`).
- Verified `verify_site_data.py` (750 checks), 69 API tests, `web` production build, and `dist/` asset placement.

## 2026-12-01 — Milestone 10: final v7 submission candidate
- Transcribed six chapters and Appendices A–H against the 68-page PDF. Rebuilt 25 analytical
  figures from the saved v7 numerical outputs and included 46 tables with the report’s display values.
- Replaced the v6 public bundle with 98 classified aggregates and the exact final PDF. Added a
  hash-pinned publication manifest and omitted individual score columns and review-only artifacts.
- Retained the existing routes and EDAgent upload pipeline. Updated PDF navigation and Resources.
- Validated 745 data, hash and figure-wiring checks, 69 API tests, four frontend regressions and the
  production build. Exercised responsive navigation, plot hover/zoom/reset, PDF navigation and the
  exact PDF download in the browser. A synthetic upload through the local API proxy verified
  profiling, missingness, filtering and chart values.
- Release blocker remains: the exact notebook has record-level output in cell 8. It was fingerprinted
  and excluded from the public bundle. The local candidate was not deployed.

## 2026-11-20 — Milestone 9: full-table lookup and no-AI search
- Fixed the observed lookup failure: named records now have an approved `lookup_rows` operation,
  and the planner is told not to substitute a top-N aggregation or infer absence from examples.
- Added typed, bounded AND/OR filters over the full upload before statistics/sorting/pagination;
  row counts, duplicate matches and truncated outputs are explicit. Lookup/partial results use
  exact server-written summaries. Unsupported parameters are rejected rather than ignored.
- Rows tab now searches by column/value without a provider key or API quota. Search values use
  a POST body, not URLs. Existing upload/session limits and publication rules are unchanged.
- Reproduced the supplied workbook failure locally and verified the corrected lookup; the workbook
  was unchanged and no real student records were committed. Regressions use synthetic data,
  including a last-row match at the 200k-row limit, duplicate names, missing values and large IDs.
- Updated EDAGENT, FEATURES, ARCHITECTURE, DEPLOYMENT, VALIDATION, README and HANDOFF to cover
  the changes in this chat, including the Gemini presets and Render key/deployment workflow.
- Final checks: 763 data/UI checks, 69 API tests, 4 frontend regressions and production build pass.
  Delivery target is the personal repository's `main`; live provider planning/deployment status is
  not independently verified here because the key and host dashboards are managed externally.

## 2026-11-20 — Milestone 8: Gemini presets and bounded model checks
- Gemini defaults to `gemini-3.1-flash-lite`; presets also include `gemini-3.5-flash-lite` and
  `gemini-3-flash-preview`, with published free-tier pricing checked against Google's official page.
- Presets render before discovery. Explicit checks skip model listing; Auto prefers the requested
  default. Checks stop after 20 s server-side / 25 s client-side, can be cancelled, and ignore stale results.
- Fixed shared HTTP timeout cleanup: keep the timer active through response-body parsing.
- Checks: 763 data/UI checks, 43 API tests, 3 frontend regressions and production build all pass.
- No live provider test performed: the Render-managed key is not available in this workspace.
- Delivered on personal-repository `main` as `d2853c2`.

## 2026-11-20 — Milestone 7: Vercel TypeScript build fix
- Removed unused `web/src/research/supplementary.tsx`, left behind after the supplementary index
  was removed from Appendices. It still imported the deleted `useCatalogue` hook, causing TS2305
  and cascading TS18046 errors because TypeScript checks every file under `src`.
- No active UI, report text, public data or API behavior changed.
- Validation: 763 data/UI checks, 30 API tests and `web/npm run build` all pass. API tests required
  running outside the sandbox because its socket restrictions stalled asyncio initialization.
- Delivered on personal-repository `main` as `2aa147e` to
  `origin/main` (`darshantalati23/CrashCross`); live Vercel deployment was not verified here.

## 2026-11-20 — Milestone 6: QA fixes and requested removals (local commits on D:, not pushed/deployed)
- Source: `analysis/CrashCross_QA_Evidence/` (21 findings). D-01 (CORS) already fixed upstream; not touched.
- Removed: per-figure Data/How computed/Compare panels; Overview Data provenance; Resources public
  downloads, data dictionary/codebooks, field inventory; Appendices supplementary index, contribution/bio/
  references and evidence-gate topic; dead links to the non-public CrashCross repo.
- Fixed: axis-type leakage (Plotly mutated a shared layout) in Figs 3.2/3.3 and Ch5 diagnostics; PDF
  internal links (named destinations) in book + scroll modes; `?page=51`; render/zoom feedback; HTML
  export JSON escaping (incl. ZIP); leading zeros; identifier detection; Fig 2.2 colour scale; grid-map
  reset; Figures 4.1/4.2 sharp crops from the public PDF + enlarged view; jargon; accessibility.
- Checks: 763 data/UI checks, 30 API tests, production build — all pass. Browser-verified.

## 2026-11-20 — Milestone 5: deployment readiness (Vercel Hobby + Render Free)
- Fresh-clone build without `analysis/` ✅; Render install in fresh 3.13.7 venv ✅; start command
  (`--workers 1`) served `/api/health` ✅; CORS allow/deny ✅.
- Memory: session-data budget (240 MB) with LRU eviction + 413, serialised parsing, MAX_SESSIONS 8.
- vercel.json no longer rewrites `/data/*`/`/assets/*`; loader rejects HTML as data; health timeout 95 s.
- `render.yaml` without AI key; `api/.python-version`; `web/.nvmrc`; DEPLOYMENT.md rewritten.
- Waiting on: personal GitHub repo URL from the user; no deployment performed.

## 2026-11-20 — Milestone 4: documentation, verification, production checks
- Docs: README, AGENTS.md, ARCHITECTURE, DATA_MAPPING, EDAGENT, DEPLOYMENT (platform limits checked
  2026-11-20), FEATURES, VALIDATION, HANDOFF, ATTRIBUTION.
- Grid map axis fix; production preview verified; render.yaml MAX_SESSIONS=5 for 512 MB.
- Open: live AI chat untested (no key); not deployed.

## 2026-11-20 — EDAgent: Gemini and Grok providers
- `api/app/providers.py`: small provider interface (`list_models`, `complete`) for Anthropic, Gemini, Grok; planner/explanation in `chat.py` use it unchanged.
- `POST /api/models` discovers a key's models and validates the selection (or Auto) with a minimal request; chat takes `X-LLM-Provider` / `X-LLM-Model`.
- Chat tab: provider selector, model selector (Auto + discovered), generic password key field. 40 API tests (`test_providers.py` added).

## 2026-11-20 — Milestone 3: verification + polish
- `scripts/verify_site_data.py` (749 checks). Found 2 undocumented report CI roundings; noted on site.
- Plotly cartesian bundle; correlation colours fixed; phone layouts; report reader scroll/page fixes.

## 2026-11-20 — Milestone 2: EDAgent
- `api/` FastAPI (in-memory sessions, ingest, profile, charts, grounded chat, exports), 24 tests.
- `web/src/edagent/` UI; verified end to end in the browser (without live AI).

## 2026-11-20 — Milestone 1: research site
- Export `v6-export-20261120-08` verified and published via `scripts/build_site_data.py`.
- Overview, chapters 1–6, Appendices, Report reader, Resources.
