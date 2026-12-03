# EDAgent

EDAgent profiles and analyses one uploaded dataset at a time. The backend runs approved pandas operations on the upload. The workspace offers Overview, Quality, Rows, Visualise, Chat and Export. **Try sample dataset** loads five synthetic assessments. In Chat, try “Compare Maya Rao with her classmates” and then “Show this graphically”.

## Import and analytical roles

CSV, TSV, delimited TXT, JSON, JSON Lines and XLSX uploads use the limits in `.env.example`. Excel opens the first sheet by default. An explicitly named sheet must exist. Excel formulas are read as cached values, and the import audit inspects a limited set of formula patterns. It never calculates formulas or follows spreadsheet links.

Overview shows parsed and imported counts, column renames, conversions, leading-zero and large-integer preservation, ambiguous dates and the missing-value policy. Empty delimited cells and JSON nulls are missing. A literal value such as `NA` stays text. Ambiguous month/day strings remain text. Numeric-looking text is converted when the column parses consistently. Large integer identifiers and codes with leading zeros stay text so JSON and the browser retain their digits. Excel can already have rounded a number in the source file, so store long identifiers as text before uploading an Excel file.

Rows keeps imported values and any flagged structural rows. Analysis excludes repeated headers and sparse Excel summary rows backed by cross-row aggregate formulas by default. The audit reports worksheet row numbers and exclusion reasons. Possible notes and less certain summary rows stay in analysis and surface for review. Repeated headers may indicate separate table blocks. EDAgent imports a single table per sheet and does not split arbitrary layouts automatically. A cached same-row addition is unavailable in analysis if an input is missing. The audit identifies the observed formula relation, which explains why an association between a subtotal and a total can be partly mathematical. It does not evaluate other formula types. Flagged structural rows can be included in the Visualise tab or through the analytical plan’s `include_structural` option. Including a header as data can make a quantitative operation unavailable.

Storage type and analytical role are separate. Named identifier columns such as `Sr` and `Roll No` keep that role regardless of a subset’s size or repeated values. Overview allows compatible role overrides, such as choosing an entity label or treating an integer code as a category. Roles persist through subsets and a role change increments the schema version and resets analytical context. Previously saved results retain their original schema version.

## Search and analytical planning

Rows and chat share exact equality, literal contains and prefix matching. Smart matching tries Unicode-normalized, case-folded equality first, then contiguous tokens, ordered noncontiguous tokens, initials, and reordered tokens. Identifiers use equality in Smart mode and display their original digits. A clear spelling match to a single record uses the dataset label and discloses the correction. Lower-confidence or competing matches offer up to four labels for confirmation, and duplicate observations remain separate. Fuzzy matching is limited to columns with at most 10,000 distinct labels. The complete eligible table is searched for exact and token matches.

Recognized questions and suggestions use local plans. With AI planning enabled, the chosen provider can translate other questions into one approved operation with validated arguments. A composite comparison resolves the entity and then computes the cohort and metrics. Malformed planner output receives one format retry. Unsupported operations and comparison plans without reference evidence produce a clear failure. Every analytical finding is rendered by the server from structured fields. The model receives no computed results and supplies no analytical narration.

The session remembers the last successful plan and its result ID. Recognized follow-ups can change the selected metric, require complete measurements, restrict the reference to a top quartile, switch the entity or draw the comparison. A top-quartile follow-up uses the selected metric or an unambiguous total. Entity choices use a structured, single-use clarification ID. For repeated records with the same label, use a record ID or extra filters. Changing the upload or starting a new analysis resets the working context. Free-form follow-ups cover only the supported planner inputs, with local state taking priority for recognized refinements.

| Operation | Evidence and conventions |
| --- | --- |
| Overview, describe, missingness, value counts | Row and valid-value counts, coverage, descriptive statistics and null categories kept distinct from the literal label `(missing)`. |
| Aggregate and group aggregate | Up to 12 metrics and three group dimensions. Row count, non-null count, missing count and distinct valid count are separate. Sums over all-missing values are unavailable. Quantiles use linear interpolation. Percentage contribution uses the complete, nonnegative additive group total before display limits. |
| Compare entity | Target values, per-metric cohort size and exclusions, sample standard deviation, quartiles, differences, z-scores, higher/equal/lower counts, rank and percentile. The cohort includes rows with a nonblank entity that meet the selected filters. The target contributes by default if eligible. `include_target: false` excludes it and leaves rank unavailable. Target disambiguation filters never filter peers. Higher values rank first and ties share rank `1 + above`. The percentile is `100 × (below + equal/2) / valid reference n`. Relative difference is shown only when the mean is positive. Zero variance makes z-scores unavailable. |
| Ranking and outliers | Top/bottom competition ranks preserve ties, with at most 100 output records. Tukey 1.5×IQR fences flag unusual values. A zero IQR makes both fences equal and values outside can still be unusual. |
| Correlation and cross-tab | Pearson or Spearman with pairwise n and at least three valid observations per pair. Correlation considers up to 40 quantitative columns within a 100 million row × column² budget. Heatmaps allow up to 15 columns. Cross-tabs exclude rows with a missing value in either dimension and include row and table denominators plus descriptive Cramér’s V. Associations do not establish causes. |
| Charts and time | Histograms, aggregate bars and lines, scatter, box and heatmaps. Calendar intervals are day, week, month, quarter or year. Coloured bars are ordered using the pooled observations. Scatter uses a disclosed sample up to 5,000 points and computes the shown correlation from all eligible pairs. |

Counts, truly empty populations and undefined statistics remain distinguishable. Comparison samples measure rows. Repeated entities contribute multiple rows unless the user filters the cohort to one observation per entity. Arbitrary multi-step transformations, general formula evaluation and inferential hypothesis testing are outside the approved operation catalogue.

## Privacy, providers and retention

The browser asks for consent to send questions for AI planning. The provider receives the current question, column names and roles, row count and limited prior operation metadata. It receives no filename, cell examples, previous questions, entity values from previous requests or result tables. Questions and column names can themselves contain private information. Local suggestions and named comparisons that the local router handles require no provider call.

Configure Anthropic, Gemini, Groq, or xAI through backend environment variables. `api/.env` is ignored by Git and the local Uvicorn command in README loads it. Provider settings show the difference between a configured key and a checked model. Explicit model checks skip discovery. Server-managed validation results are cached for five minutes, and Auto reuses a verified model. BYOK is off by default. A BYOK key is used for one request and is neither logged nor cached. Explicit provider choice is respected when a provider fails. Model validation, provider timeouts and rate limits surface in the workspace while local analyses remain available.

The API applies upload limits, per-IP and per-session request limits for chat, a per-process AI workflow budget, three concurrent provider workflows, two concurrent analysis workers, and bounded provider deadlines. Disconnecting cancels pending provider work once detected. A pandas operation already in a worker thread may finish, and a detected disconnect skips saving the result. Production uses one API process and keeps uploads and results in memory. The default idle timeout is 60 minutes. Passive restoration and polling preserve the idle timer. Deletion, process restart and least-recently-used eviction can clear sessions. Result retention includes a count limit, 2 MB per result and 8 MB of encoded results per session. The shared budget accounts for DataFrames and encoded result size. Python object overhead and temporary calculation buffers make actual process memory higher.

## API and exports

Existing routes remain under `/api`. `POST /api/sessions/{sid}/rows/search` accepts `match: "smart"`. `POST /api/sessions/{sid}/roles` replaces the override map. `POST /api/sessions/{sid}/chat` accepts `allow_ai`, `reset`, and a paired `clarification_id` / zero-based `choice`. For compatibility, callers that omit `allow_ai` allow planning. The web app sends an explicit value. Passive `GET /api/sessions/{sid}` returns retained results without touching last activity. The browser keeps a transient failure distinct from a confirmed expiry or deletion.

HTML, JSON and ZIP exports include computed findings, available tables, chart data, import audit and computation details. Saved chat results include their validated parameters, cohort conventions, evidence and schema version. JSON omits overview cell examples. Explicit row lookups and labelled plots can contain uploaded values. Review those results before sharing an export. The ZIP contains escaped CSV tables with spreadsheet formula protection. Tables and findings render offline in the HTML report. Interactive Plotly charts require the CDN. HTML displays up to 50 rows per table and links that limitation to the full table in the ZIP/JSON.

## Local checks

Run from the repository root.

```powershell
api/.venv/Scripts/python -m pytest api/tests -q
node --test web/scripts/test-api-timeout.mjs
npm.cmd --prefix web run build
python scripts/verify_site_data.py
```

`api/tests/test_intent_benchmark.py` evaluates 120 local question and schema combinations against independently specified expected operations and values. The benchmark covers deterministic routing, while mocked provider checks exercise the provider boundary. The opt-in live smoke uses a synthetic filtered sum and prints the selected model, actual result, elapsed time and provider-call statuses.

```powershell
api/.venv/Scripts/python api/tests/live_groq_smoke.py
```
