# Validation record

## EDAgent Phase 5 (2026-12-06)

### Chat

The original prompts, expected outputs and failing plans were recovered from the Phase 4B evaluation records.
The new regressions replay those failure classes with small fixtures. The original prompts were also rerun against
the actual checksum-verified catalogue datasets with Groq `openai/gpt-oss-120b` enabled.

| Recorded failure | Phase 5 result |
| --- | --- |
| Bike rentals lost 2012 when breaking the total down by season | All four subtotals use 2012: 321,348, 571,273, 641,479 and 515,476 in season-code order |
| Ranking those seasons lost the year again | Season 1 is lowest, with 321,348 rentals |
| “Chunkiest” silently used bill depth | Asks which measurement to use. With body mass named, Gentoo leads at 5,076.02 g on average |
| Worst (highest) volatile acidity ignored quality-score groups | Quality score 3 has the largest mean, 0.8845 |
| Cultivar pie summed an unrelated measurement | Counts 59, 71 and 48 records for cultivars 1, 2 and 3 |

A developer-authored fresh check covered five turns across Iris, Palmer Penguins and Assessment demo, with expected
values calculated independently in Pandas. Both `origin/main` (`2dc71f1`) and Phase 5 answered 5/5 with the same Groq
model enabled. The Iris ranking follow-up ran locally in Phase 5. The last broad accuracy estimate comes from
the earlier 129-turn evaluation.

### Performance

Windows 11, Python 3.13.7, Node 22.16.0. The frozen source CSV was unavailable. The test used deterministic
synthetic fixtures. Render's free plan gives 0.1 CPU and 512 MB. The local Windows timings are unconstrained by
that CPU cap. Docker's Linux engine was unavailable and production received smoke requests only.
[Render compute plans](https://render.com/docs/compute-plans).

The synthetic 248,810 × 191 fixture weighed 370.81 MB. `measure_large.py` measured 976 MB peak for a whole,
typed Pandas read (14.9 s), 166 MB for 20 selected columns (2.8 s), and 96 MB for exact chunked group sums and
counts (1.9 s). A Node run of the actual browser-worker code selected five columns across all 248,810 records in
145.36 s at 223.7 MB process peak. The 3.42 MB extract uploaded to the loopback API and profiled in 2.0 s.
The worker measurement includes Node and bundle preparation, and excludes Chrome's other processes.

`api/tests/measure_projection.py` measures server import with profiling, global filtering with reprofiling, grouped
aggregation and chart rendering. Peak MB is the Windows process working-set peak. These are synthetic examples at
different widths and text cardinalities, so their times are not controlled comparisons.

| Rows × uploaded columns | Mode | CSV MB | Import/profile s | Filter/profile s | Group s | Chart s | Peak MB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 200,000 × 7 | Standard | 2.98 | 8.92 | 1.49 | 0.12 | 0.18 | 199 |
| 248,810 × 5 | Selected | 2.71 | 2.69 | 0.67 | 0.06 | 0.14 | 198 |
| 500,000 × 3 | Selected | 3.45 | 3.87 | 1.28 | 0.11 | 0.29 | 214 |
| 750,000 × 2 | Selected | 3.68 | 5.91 | 2.74 | 0.53 | 1.18 | 229 |
| 1,000,000 × 1 | Selected | 2.91 | 1.85 | 0.16 | 0.05 | 0.12 | 210 |

Three concurrent standard uploads (200,000 × 7 each) finished in 8.51 s, peaked at 249 MB and retained three independent
sessions totalling 58.8 MB. The parser serialises the imports. The output is bounded by the existing 10 MiB upload
limit and a 1.5 million-cell cap, so higher cardinality, longer text and cleaning can reach the memory budget sooner.

DuckDB-Wasm offers worker execution and Parquet column projection. The measured npm unpacked size for version 1.30.0
was 141.5 MB across its bundle variants. The pinned `csv-parse@6.1.0` package is 1.44 MB unpacked. The chosen browser
worker ships about 86.1 kB minified (24.8 kB gzip), loaded when needed.
The DuckDB-Wasm runtime was assessed from its published worker and isolation requirements and package metadata.
The measured browser extraction path avoids a second implementation of filters, statistical functions, chart populations
and historical replay. Parquet, in-browser queries and datasets whose selected columns cannot fit the server budget
remain outside this release. [DuckDB-Wasm deployment](https://duckdb.org/docs/stable/clients/wasm/deploying_duckdb_wasm).

### Reproducibility and checks

The standalone scripts ran with isolated Python from a temporary directory. The notebook passed `nbformat`
validation and executed in a fresh Jupyter kernel using the local development packages. Replayed historical tables
and underlying figures matched the live API results, including renamed columns, dropped records, median fill, a
derived column, strict filters, grouped means, a contextual follow-up, tied ranks and interval endpoints. Undo,
redo and reset were recorded. The public-file replay
matched the chart result and refused a modified input checksum. The selected-column workflow preserved records
whose selected values were missing. Two downloads of the same ZIP were byte-identical.

| Check | Result |
| --- | --- |
| API suite | 985 passed |
| Frontend suite | 23 passed |
| Production build | Passed |
| Research verifier | 749 passed; one pre-existing Windows notebook line-ending mismatch |
| Headless Chrome | Standard upload, selected-column flow, cancellation and workflow manifest exercised locally. Rows, Chat and Reports fit at 390, 768 and 1440 px with the full heading |

Production Python grew from 13,356 to 13,817 lines and EDAgent TypeScript from 3,752 to 4,016 lines. The EDAgent
route bundle grew from 36.34 to 37.17 kB gzip, and the initial website JS from 105.96 to 105.98 kB gzip. The separate
column-picker UI is 1.65 kB gzip. Render uses its existing requirements. The tracked code and test changes add about
52 kB before the validation notes and benchmark harness. The implementation reuses the same chart population logic
in server and exported workflows, and the same replay operations for cleaning history.

The deployed site served EDAgent. Its public API loaded two catalogue sources, confirmed Groq planning, reproduced the
earlier bike breakdown defect, built a chart and a quick report, previewed and applied a rename, undid it and resumed
both sessions by id. Both sessions were deleted after the check. The live health response reported BYOK enabled.
The [deployment instructions](DEPLOYMENT.md#edagent-phase-5-rollout) describe the required dashboard setting.

## EDAgent: fewer wrong refusals in chat (2026-12-05)

| Check | Result |
| --- | --- |
| API tests | 972 passed (857 before) |
| Frontend tests, build | 21 passed; build passed (no frontend files changed) |
| `verify_site_data.py` | 749 passed, 1 known notebook line-ending failure |

Two passes of an independent review attacked the loosened rules before measurement. The first reproduced eight ways to
a wrong or misdescribed answer and the second six; each is now a regression test. The fixes from the second pass were
not reviewed again.

### New question set

A separate author without repository access wrote 129 turns over the seven catalogue datasets, with expected answers
computed in pandas. Code was frozen at `dd6e7e6` before the questions were opened. Every Groq-run turn graded wrong was
reviewed by hand; one grading error (a year-and-month ranking) is corrected below.

| Outcome (129 turns) | Local, `3afc300` | Local, `dd6e7e6` | Groq enabled, `dd6e7e6` |
| --- | ---: | ---: | ---: |
| Correct | 19 | 19 | 65 |
| Correct after a clarification | 0 | 0 | 1 |
| Clarification that did not lead to the answer | 0 | 0 | 12 |
| Declined | 108 | 108 | 40 |
| Partial or differently shaped than asked | 0 | 0 | 4 |
| Silently wrong | 2 | 2 | 7 |

With Groq, correct answers (including after a clarification) were 53/86 basic (62%), 7/21 follow-ups (33%) and 6/22
complex (27%). The previous code was not run with Groq on these questions, and the Phase 4 set was different, so **this
does not measure an improvement with AI**. Local-only accuracy did not change. 27 of the 40 declines were the plan check
rejecting the provider's plan.

Silently wrong with Groq:

| Question (shortened) | What happened | Origin |
| --- | --- | --- |
| “monthly totals for 2011” | year filter written as 2011 on a 0/1 column; empty result | **introduced by this change**, fixed after |
| “females only: bar chart … on each island” | filter `sex = F` matches no label; empty chart | old check accepts it too; fixed after |
| “break that down by season”, “which of those was the lowest” | the earlier year was dropped | old check accepts the plan too; open |
| “which species is the chunkiest” | bill depth used for size | provider's column choice; open |
| “worst volatile acidity on average” per score | summary over all rows | local planner, also on `3afc300`; open |
| “pie of how the wines split between cultivars” | sums an unrelated column | local planner, also on `3afc300`; open |

After measurement, a plan whose filters match no rows is refused unless the question's own conditions match none. That
fix is covered by tests and by re-checking the two plans offline; the set was not rerun.

### Seen questions (regression only)

Local-only on the 135 Phase 4 turns: two more correct, none worse. Replaying logged Groq plans for 24 turns of
previously refused conversations: 16 answered correctly, one of them after “yes”.

## EDAgent Phase 4: grouping, matching and reversible cleaning (2026-12-05)

Windows 11, Python 3.13.7, Node 22.16.0. Baseline `4da90c8` re-run before any change: 702 backend tests, 18 frontend tests
and the production build passed. Nothing from this branch was deployed or run on Linux or Render.

| Check | Final |
| --- | --- |
| API tests | 857 passed |
| Frontend tests, build | 21 passed; build passed |
| `verify_site_data.py` | 749 passed, 1 known failure (see below) |

### Defects reproduced and fixed

- “What is the average alcohol by quality?” returned two separate averages (still so on the deployed site, checked the
  same day). It now returns one row per rating; pandas gives the same figures.
- “early” was silently read as “yearly”, “county” as “country” and “casual” as “causal” in filters and chat. All now ask.
- The heading shrank to one line once a dataset was open (231 px to 49 px). It now measures the same before and after at
  1440 px (232 px), 768 px and 375 px.

### Independent question set

A separate author, working without access to the repository, wrote 117 conversations (135 turns) over the seven
catalogue datasets with expected answers computed in pandas (15 re-checked with other code). The candidate was frozen at
`cb58b1a` before the questions were opened. Answers were graded automatically and every non-pass reviewed by hand; one
grader error (a count chart without an explicit aggregation) is corrected below. Local-only ran all turns; Groq
(`openai/gpt-oss-120b`) ran every second conversation (59, 69 turns) to stay inside the free quota.

| Outcome | Local, `4da90c8` (135) | Local, `cb58b1a` (135) | Groq enabled, `cb58b1a` (69) |
| --- | ---: | ---: | ---: |
| Correct, including expected clarifications and refusals | 34 | 37 | 41 |
| Correct only after a clarification | 0 | 0 | 0 |
| Clarification that did not lead to the answer | 3 | 3 | 3 |
| Declined although an answer was expected | 95 | 92 | 17 |
| Provider error / timeout | – | – | 1 / 0 |
| Silently wrong | 2 | 2 | 4 |
| Partial or broader than asked, shown as the answer | 1 | 1 | 3 |

| Correct by kind of turn | Target | Local, `cb58b1a` | Groq enabled, `cb58b1a` |
| --- | ---: | ---: | ---: |
| Basic statistics, filtering and grouping | 95% | 28/66 (42%) | 26/35 (74%) |
| Follow-ups | 90% | 5/27 (19%) | 7/15 (47%) |
| Complex | 85–90% | 4/42 (10%) | 8/19 (42%) |

**No target was met, and silent wrong answers were not zero.** Of the 45 Groq-run turns that produced a computed answer,
38 were right, 3 showed the right figure inside a broader table or only part of what was asked, and 4 were wrong without
saying so. Most missed turns are safe refusals: with Groq on, 17 were declined, mostly because the plan check
(`verify.py`) rejected the provider's plan. Every figure in a correctly planned answer matched pandas. Median Groq turn
1.7 s, longest 11 s.

Silent errors seen: a phrase (“internet at home”) read as another column's value; “split that one by season” after
unanswered messages, answered as an average over all rows, and the chart that followed; “average acidity” answered for one
of several acidity columns. Fixes for these and for two unnecessary refusals were then made. Rerunning the same 135 turns
locally gives 38 correct, 0 silently wrong and 1 partial: **a regression figure on seen questions, not a new accuracy
estimate.** The Groq run was not repeated.

### Targeted live Groq checks

`live_groq_cleaning.py`: 18 synthetic cases (10 cleaning requests worded beyond the local reader, 4 that must change
nothing, 4 grouping questions). First run **7 of 18**: wording not starting with a verb went to the analysis planner,
which refused it, and “altogether” gave a mean locally. After the fixes, the same cases: **17 of 18**, with no unwanted
change in either run. The remaining case (“for every term number”) is refused by the local planner before Groq is tried.
The proposals of that run were re-checked offline against the proposal rules tightened after the review.

### Independent code review

A second, independent reviewer probed the cleaning code and reported ten reproduced defects, all fixed with regression tests in
`test_cleaning_review.py`: “remove all but …” inverted; `!=` and `<>` read as equality; conditions half-applied; a
condition written into filled gaps as text; AI proposals able to reverse keep and remove or change an unnamed column;
timestamps losing fractions and zones; integers turned to decimals when a value became missing; role settings lost on
undo and restore; a search racing a change; and server errors from unencodable text, name collisions and zoned dates.
It found no way to run code, and undo, redo, reset, stale previews and session isolation held.

### Browser

Isolated built-in browser pane, no sign-ins, local API and web server, synthetic CSV and the Wine Quality catalogue file:
heading before and after loading; suggested fix preview and apply; a derived column by hand; undo and redo; Chat proposals
including a two-step one and a proposed undo; a report with Data preparation; save, delete and resume with the change
repeated. No page-level horizontal overflow on any tab at 375, 768 and 1440 px; arrow keys move between tabs; no
unlabelled input was found on Quality & Clean. These browser checks preceded the last round of backend fixes. Not tested:
other browsers, screen readers, physical devices, the print dialog.

### Deployed site (previous release)

On `https://crashcross.vercel.app/edagent`: API connected with a Groq key; a bundled and a downloaded dataset opened; one
Groq-planned question gave correct medians; a report was generated; the session survived a reload and was then deleted.
Provider failures were not provoked there, and no load was applied.

### Resources

`measure_memory.py` on this machine (no CPU cap); peaks include the test client.

| File | Upload | Peak before cleaning | Slowest change (apply, undo, redo, reset) | Peak after cleaning |
| --- | --- | ---: | ---: | ---: |
| 200,000 rows × 7 columns, 6.8 MiB | 2.0 s | 238 MB | 3.5 s | 298 MB |
| 20,000 rows × 121 columns, 6.7 MiB | 4.7 s | 258 MB | 3.0 s | 281 MB |

Previews took under 0.4 s and the cleaned CSV under 1.6 s. Three sessions of 200,000 rows cleaned at the same moment
finished in 5.6 s with the figures pandas gives, held 165 MB of the 240 MB data budget and peaked at 319 MB; two
simultaneous applies of one preview gave one success and one refusal. Render's 0.1 CPU would be many times slower; that
was **not** measured for cleaning.

### Size

| Production code (lines) | `4da90c8` | Phase 4 |
| --- | ---: | ---: |
| `api/app` | 10,482 | about 12,970 |
| `web/src/edagent` | 3,042 | about 3,750 |

Most of the growth is the new feature (engine, history, chat wording, forms). Cleaning reuses the matching engine,
filters, condition reader, profile and report; one preview component serves suggestions, manual cleaning and Chat. No new
dependency, dataset or data file; tracked files grew by about 0.3 MB.

### Windows notebook checksum

The one `verify_site_data.py` failure is line-ending conversion. Both notebook paths are the same Git blob
(`48db809…`); `core.autocrlf=true` checks the root copy out with CRLF (SHA-256 `397072ca…`) while
`web/public/data/**` is marked `-text` and stays LF (`7b00c644…`, which the blob and the manifest record). Adding
`EDA_IT462_Submission_IPYNB.ipynb -text` to `.gitattributes` and re-checking out the file would resolve it. That touches
the research files' handling, so it is left for a separate change.

## EDAgent Phase 3B: matching, compact chat and public datasets (2026-12-05)

Windows 11, Python 3.13.7, Node 22.16.0. Baseline `efd6c3c`: 602 backend tests, 11 frontend tests and the build passed;
the site verifier reported 749 passes and the known notebook checksum mismatch. Final results are in the table below.
Nothing was deployed, nothing ran on Linux or Render, and no live AI provider was called; chat language understanding
was not re-evaluated and no accuracy claim is made.

| Check | Final |
| --- | --- |
| API tests | 702 passed |
| Frontend tests, build | 18 passed; build passed |
| `verify_site_data.py` | 749 passed, 1 known failure (unchanged) |

### Matching

New tests cover typed variations of one name, accents, shared names, ambiguity, literal Contains/Starts with with
separate suggestions, strict mode, numbered labels, codes and identifiers, short input, long text, filter substitution
and choices, recomputation under other filters, chat exclusions, search paging, and students, sales and survey labels.
Two defects found on the way were fixed: “Section 2” could resolve to “Section 25” through the initials stage, and “average
Marks for Section 2” recursed until the server answered with an error (both reproduced on the baseline).

On 200,000 rows with 9,000 distinct names, a search took 34 ms exact and about 0.2 s with spelling on this machine
(0.6 s and 3 s under the CPU cap below); the next page of the same search took under 10 ms from the stored positions.

### Public datasets (live sources)

`live_library_smoke.py` fetched and opened all seven from their real sources: hashes and shapes matched, every example
question was answered without AI, and Quick and Detailed reports carried provenance (Detailed longer in every case).
Loader failures (missing file, web page, damaged or wrong archive, changed content, oversize with and without a declared
length, redirects elsewhere, loops, timeouts, concurrency, rate limit, unknown ids, version mismatch) are tested with
mocked replies.

| Dataset | Table in memory | First load | From memory | Under 0.1 CPU cap |
| --- | ---: | ---: | ---: | ---: |
| Palmer Penguins (bundled) | 0.07 MB | 0.21 s | 0.18 s | 2.3 s |
| Iris (bundled) | 0.02 MB | 0.13 s | 0.14 s | 1.2 s |
| Assessment demo (bundled) | < 0.01 MB | 0.12 s | 0.13 s | 1.7 s |
| Student Performance | 0.40 MB | 1.97 s | 0.35 s | 8.9 s |
| Bike Sharing | 0.10 MB | 4.70 s | 0.27 s | 8.3 s |
| Wine Quality (red) | 0.17 MB | 1.84 s | 0.19 s | 6.6 s |
| Wine Recognition | 0.02 MB | 1.43 s | 0.24 s | 6.6 s |

“First load” includes the download, whose time depends on the network. The capped run used a Windows job object limiting
the process to about 0.1 CPU and 512 MB: with all seven open and their questions asked, peak memory was 155 MB (213 MB
after also uploading 200,000 rows), and Detailed reports took 4 to 7 s. This approximates Render's free tier; it is not a
measurement of it. Starting the application under the cap took about a minute.

Added to Git for the library: 20,126 bytes of data (largest file 15,241 bytes) and a 13 KB manifest.

### Independent review of the branch

A separate reviewing agent probed the branch with synthetic data and a stub in place of any provider. Its eight findings
were reproduced or confirmed, fixed and covered by tests:

- A global filter applied while a row search ran could cache rows from outside the filter.
- An AI plan for a misspelt exclusion passed the review and could answer for the excluded rows only.
- Unit words beside numbers were respelled (“10 mg” to “10 mcg”), and decimals or signs were split from numbers.
- Under global filters, a real label that was filtered out could be replaced by a similar one.
- “Starts with” suggestions on long text could occupy a worker for tens of seconds.
- A library load finishing late could replace a dataset opened in the meantime.
- Rows said that partial-search rows shared one label.
- Some malformed filter bodies caused a server error.

It also found one wrong column note (study failures), now corrected.

### Browser

Built-in browser pane against the local API and Vite (an isolated profile, no sign-ins), at 375, 768 and 1440 px. The
API ran with a made-up Groq key whose requests were answered by a local mock, so consent, an assisted answer and a
rate-limit failure could be exercised without any external call. Checked: consent notice and its replacement by the
status line; settings as a side panel and as a bottom sheet, Tab order, Escape and focus return; the composer visible
on first view and through a long conversation, not covering the latest message or the footer; a wide result table
scrolling inside its box; draft and conversation kept across tabs; Rows modes and suggestions; library preview, a live
UCI download, a reference-only saved copy, the expired-session reload and resume. No page scrolled sideways.

### Code size

Lines including comments and blanks: `api/app` Python 10,010 → 10,482; `web/src/edagent` 2,574 → 3,042. The growth is
the loader (about 170 lines), the matching rules and filter choices, the library interface, and the chat settings
panel; the Rows tab moved out of the page file, and chat's duplicated consent and entity-pinning paths were merged.

### Not verified

Production (Render, Vercel), Linux, real phones and their keyboards, screen readers, a live Groq call, and the public
sources at any later date. Local chat still reads “average X by Y” as two averages when Y is a number that is not
documented or set as a category.

## EDAgent Phase 3 practical workflows (2026-12-05)

Baseline `330cd7f927fda21d17d95dc1de87a6c863ba49f9` passed 582 backend tests, 10 frontend tests and the build.
Phase 3 passed 602 backend tests, 11 frontend tests and the build. After removing a duplicate report chart, all 46
report and practical workflow tests passed again.
The new workflow checks use synthetic data. The original workbook was unavailable in the repository.
On the synthetic XLSX, the reported equality question returned 2 records with Total 38. The strict greater-than
question returned 5 records, excluding Total 28 and the missing value. “What is their average?” returned 33.2.
The workflow tests also compare range, inclusive cutoffs, paging, ranking, grouping, chart creation, signed transactions,
partial names, spelling and corrections against pandas. The scripted chat workflows recorded 19 directly correct local
turns, one correct answer after a necessary column choice, and one unfamiliar question declined before consent and
answered by a mocked provider afterward. There were zero unnecessary clarifications, provider errors or silently wrong
answers in these scripts. The provider regression suite also exercises timeout, rate-limit and configuration errors.
These are development regressions. Phase 3 has no new independently authored accuracy estimate.

The live Groq smoke used synthetic sales data with `openai/gpt-oss-120b` and returned the independently expected Revenue
sum of 10. The isolated Chrome check covered XLSX upload, Overview, consent before and after submitting, both marks
questions, their follow-up, chart creation, the two report depths, a focused report, offline HTML and browser PDF print.
Overview and Chat fit at 390px. These checks used Windows and the local API, frontend and configured free-tier key.

Report comparisons used four synthetic datasets. Each example association below was recomputed from pairwise complete
rows and matched the Detailed HTML. The sales report flags the Units association as built in because Revenue uses Units.

| Dataset | Rows | Added Detailed investigation | Recomputed Spearman ρ (usable rows) |
| --- | ---: | --- | --- |
| Grades | 30 | Co-missingness and associations with Total | Attendance −0.28852 (28) |
| Sales | 240 | Associations with Revenue and arithmetic links | Units 0.66280 (240) |
| Sensors | 362 | Temperature trend and associations with Temperature | Humidity −0.02500 (316) |
| Survey | 160 | Categorical screening and associations with Satisfaction | Monthly Spend 0.37086 (142) |

Production line counts include comments and blank lines under `api/app` and `web/src/edagent` only. The API grew from
9,802 lines to 10,010 for shorthand queries, validation and report investigations. The EDAgent frontend
went from 2,585 to 2,574 lines by simplifying provider controls and moving role explanations into the import audit.
The site verifier still reports 749 passes and the existing Windows checkout checksum mismatch. Both notebook paths
point to the same Git blob. The notebook was not executed. No production deployment was tested or triggered.

## EDAgent Phase 2: accuracy, generalisation and production readiness (2026-12-04)

Branch `feature/edagent-production-hardening`. “Phase 1” below is `main` at `297489a`. Windows 11, Python 3.13.7,
Node 22.16.0, synthetic data only. Nothing was deployed, and nothing was run on Linux or Render.

### Summary

| | Phase 1 (`297489a`) | Phase 2 final |
| --- | --- | --- |
| API tests | 439 | 582 |
| Frontend tests, build | 10 / 10, passed | 10 / 10, passed |
| `verify_site_data.py` | 749 passed, 1 known failure | 749 passed, 1 known failure |
| Sealed set 1, no AI, correct | 17.6% | 30.6% for candidate `a7f8d19` (the final code is not independent on set 1) |
| Sealed set 2, no AI, correct | 2.7% | 2.7% |
| Sealed set 2, Groq (50 cases), correct | not run | 29.1% |
| Backend code lines | 6,106 | 7,859 |

The known failure is the root notebook checksum mismatch caused by Windows line endings. **The accuracy targets were not
met, and silent wrong answers remain possible.**

### Independent evaluation

Two sealed question sets were each written by a separate agent told not to read the application, with expected answers
computed independently with pandas. The author did not read either set before the runs scored on it. That separation was
by instruction, not enforced technically. 95% Wilson intervals; turns within one conversation are not independent, so
the intervals are optimistic. “Silent wrong” is an answer that does not give what was asked and does not say so.

- **Set 1** (153 cases, 219 turns, 8 synthetic datasets), run against the frozen candidate `a7f8d19`. SHA-256 of the
  harness: `cases.py` 28bb16d3…, `datasets.py` 4fa8df5a…, `checks.py` a32e8fb3…, `run_eval.py` 2646e0d8….
- **Set 2** (99 cases, 130 turns, 6 datasets), written after set 1 had been read, to judge the later fixes. `cases.py`
  d3c1ca34…, `datasets.py` d3804c8c…; `checks.py` and `run_eval.py` unchanged. The harness self-check reports only that
  the set is smaller than set 1's required size.

**Set 1, supported turns correct, and silent wrong answers**

| Configuration | Correct (supported turns) | Silent wrong (all turns) | Silent wrong (of answers) | Unnecessary decline | Unnecessary clarification |
| --- | --- | --- | --- | --- | --- |
| Phase 1, no AI | 34 / 193 (17.6%, 12.9–23.6) | 8 / 219 (3.7%) | 8 / 43 (18.6%) | 149 / 193 | 2 / 193 |
| Candidate, no AI | 59 / 193 (30.6%, 24.5–37.4) | 16 / 219 (7.3%, 4.5–11.5) | 16 / 76 (21.1%) | 116 / 193 | 2 / 193 |
| Candidate, Groq, random 40 cases (58 turns) | 20 / 50 (40.0%, 27.6–53.8) | 9 / 58 (15.5%, 8.4–26.9) | 9 / 29 (31.0%) | 13 / 50 | 7 / 50 |
| Candidate, interpretation subset (52 turns) | 33 / 52 (63.5%, 49.9–75.2) | 7 / 52 (13.5%, 6.7–25.3) | 7 / 40 (17.5%) | 9 / 52 | 3 / 52 |

The Groq model was `openai/gpt-oss-120b` throughout; one provider error in the 58-turn sample counted against
correctness; none in the interpretation run. The interpretation subset is a different, easier selection, so its row is
not comparable with the others. The full Groq configuration was not completed.

By target, on set 1 (candidate, no AI): spelling and context follow-ups 9 / 17 entity and 14 / 66 context (9 / 19 when
every earlier turn had succeeded) against a target of 95%; complex intentions 1 / 10 against 90%; **zero silent wrong
answers was not achieved.** Unsupported requests were all declined or clarified (15 / 15).

**What the 16 silent wrong answers were.** Nine followed a message that had been declined: “them”, “his”, “that” or
“its” then fell back to older context or to the whole table, or a follow-up built silently on an older answer. The other
seven dropped part of the question: a yes/no condition (“with a scholarship”) answered with a list; a threshold on
totals applied to single rows; one of three requested figures left out; “cumulative over time” drawn as a distribution;
“both combined” drawn split; “weekly spend” (a column) read as a weekly period; “order count” (a column) read as a row
count. Probing the fixes also showed that “…and what is its average Midsem?” after “which section has the highest…” had
averaged every section.

**Fixes after set 1** (general rules, in the commit after `a7f8d19`): pointing words must be resolved or the question is
declined; after an unanswered message they are never read as older context, and other follow-ups say what they build
on; a count is never answered with a listing; a threshold on totals, a running total over time or a request to combine
series is refused when the plan would not apply it; words inside column names are not read as periods or bins; “its”
after a ranking follows the leading group; a named count column is not replaced by counting rows. **Set 1 results
after these fixes would not be independent and are not reported.**

**Set 2** (run after set 1 was read; the final code is `5851076`)

| Configuration | Correct (supported turns) | Silent wrong (all turns) | Silent wrong (of answers) | Unnecessary decline |
| --- | --- | --- | --- | --- |
| Phase 1, no AI | 3 / 110 (2.7%, 0.9–7.7) | 1 / 130 | 1 / 4 | 105 / 110 |
| Candidate `a7f8d19`, no AI | 3 / 110 | 2 / 130 | 2 / 5 | 104 / 110 |
| Final, no AI | 3 / 110 | 1 / 130 | 1 / 4 | 105 / 110 |
| Final, Groq, random 50 cases (65 turns) | 16 / 55 (29.1%, 18.8–42.1) | 4 / 65 (2.4–14.8%) | 4 / 20 | 22 / 55 |

Without AI, every version declined about 95% of this author's wording: the local planner covers little of unfamiliar,
conversational phrasing, and how much depends heavily on who writes the questions (30.6% on set 1). All versions
declined or clarified all 11 unsupported requests. The samples of answered turns without AI are far too small to compare
silent wrong rates.

With Groq on the final code, 13 of 55 supported turns got an unnecessary clarification, context follow-ups were 3 / 13,
intent, column and entity wording together 9 / 28, and every unsupported request was refused (6 / 6). **All four silent
wrong answers came from AI-written plans** that passed the plan check; the code was left unchanged after reading them, so
this row stays independent. Two provider errors are counted against correctness; two replies came from the
`openai/gpt-oss-20b` fallback while the default model was rate limited. The remaining 49 cases were not run.

### Groq models (development questions)

`live_groq_benchmark.py` on the final code: 11 questions the local planner passes to AI, each asked of every model,
requests spaced for the free tier. These questions were read during development.

| Model | Passed | Wrong answers | Provider errors | Mean time |
| --- | --- | --- | --- | --- |
| `openai/gpt-oss-120b` | 9 / 11 | 0 | 0 | 1.5 s |
| `openai/gpt-oss-20b` | 8 / 11 | 0 | 1 | 1.5 s |
| `qwen/qwen3.8-27b` | 8 / 11 | 0 | 0 | 1.5 s |

`openai/gpt-oss-120b` remains the default; the difference is one question and does not separate the models. All three
had the same two plans rejected by the stricter plan check (“more than 85 percent of the time” read as a share, “on a
typical day” read as a period), which Phase 1's Groq path answered, and one further question that Phase 1 sent to AI
(“in each of the teaching groups”) is now declined locally. These are over-cautious refusals to fix next. One planning
request returns every step of a multi-part question (at most 4), with at most one retry.


**Interpretations.** In set 1's interpretation run, 15 of 40 answers showed an interpretation; all 117 numbers in them
traced to computed results. Reading all 15: one made a false statement the check does not cover (“only 150 rows were
searched, not the entire dataset” for a 150-row file), and several closed with an empty “limitation” or used field names.
The prompt no longer asks for a limitation. That change has not been re-measured.

**Regression sets** (all read during development, so they measure regressions only): `benchmark.py` 124 / 124,
`holdout.py` 75 / 75, `holdout2.py` 62 / 64, `devset.py` 119 / 120 with no silent wrong answer. The gap between these
and the sealed sets shows how little development sets say about unfamiliar wording.

</content>

### Statistics and reports

- An independent recomputation with SciPy 1.18.0 and pandas of 699 reported values over 10 synthetic datasets found no
  mismatches. SciPy was used only for this check; the application does not depend on it.
- 17 degenerate files (empty, constant, single row, all missing, extreme values and so on) were each analysed or refused
  with a readable reason.
- Fixed: p-values are now adjusted (Benjamini-Hochberg) across every test run, trends report their test and caveat,
  correlations carry a confidence interval, whole-number histograms have one bar per value, and missing values are
  reported once.
- Reports were read as HTML and as PDFs printed by headless Edge.

### AI interpretation grounding (development checks)

Live `openai/gpt-oss-120b` replies on development questions, no provider errors. Rechecked against the final checker
(the replies were produced with earlier prompts): 15 / 22, 12 / 18 and 12 / 20 accepted. Withheld replies mostly claimed
significance or causes; some quoted wrong or invented figures; some were false alarms of the strict check.

### Privacy and security

Fixed and covered by tests: a file under 100 KB could stall delimiter detection for more than a minute; deeply nested
JSON or very long numbers caused server errors; a very wide header took seconds to refuse; bodies sent without a length
were not limited; a spoofed proxy address could evade the per-client upload limit (a total limit now applies); the rate
limiter grew without bound; unexpected errors could log uploaded values; misspelled names, email addresses and long
numbers in questions were sent to the AI provider unmasked; and the interpretation could include values of private
columns. **Still true:** a name that is not in the file, and any other free text typed in a question, is sent to the
provider as written, and column names and category values can be revealing.

A separate correctness bug found while testing: a CSV whose data rows ended in a delimiter (`name,score` / `Ann,90,`)
was read with every value one column to the left, without a warning (present in Phase 1). Such files now load correctly,
and rows with real surplus values are refused.

### Time, memory and concurrency

Render's free web service gives 0.1 CPU and 512 MB, sleeps after 15 minutes without traffic and takes about a minute
to wake ([compute plans](https://render.com/docs/compute-plans.md), [free instances](https://docs.render.com/free),
checked 2026-12-04). The figures below come from **one API process in a Windows job object** capping committed memory at
512 MB and, where stated, CPU at 0.1 core. This is a simulation: Linux accounts memory differently.

| Situation | Before | After |
| --- | --- | --- |
| Idle process on a 12-core machine, committed | 497 MB (17 threads) | 125 MB (6 threads) |
| 8 uploads of 30,000 × 12 at once | 7 failed with 500, 1 refused | all succeeded, median 3.1 s |
| 40 mixed requests, 12 at a time, over 8 sessions | not reached | all succeeded; chat, chart, report and insights medians 0.9–2.7 s |
| 12 near-limit uploads one after another | process crashed | all succeeded, peak committed 406–429 MB |
| 1 MB workbook expanding to 146 MB | peaked at 535 MB | refused (limit 50 MB expanded) |

At 0.1 CPU: a 200,000 × 7 CSV took 15 s to upload, a 20,000 × 8 workbook 37 s, and the largest accepted workbook
(65,000 × 26) 310 s; chat, chart, report and insight requests took up to about 5 s when ten arrived together. The web
page now waits six minutes for an upload.

Without a cap, `measure_memory.py` after the changes: tall file (200,000 × 7) upload 1.5 s, peak 247 MB; wide file
(20,000 × 121) upload 2.2 s, peak 258 MB.

### Larger files

`measure_large.py` on a synthetic 248,810 × 191 table (371 MB as CSV), one process per approach:

| Approach | Time | Peak memory | Note |
| --- | --- | --- | --- |
| Read all columns with types and categories | 6.7 s | 976 MB | cannot fit in 512 MB |
| Read 20 chosen columns | 2.1 s | 165 MB | needs the choice before upload |
| Group one measure in chunks | 1.9 s | 96 MB | one fixed question per pass |
| Load into on-disk SQLite, then query | 12.9 s | 74 MB | 511 MB database; a second analysis engine |

Reading every column as text, as uploads are read, peaked at 361 MB for a quarter of the rows, so about 1.2 GB for all
of them (extrapolated). **Recommendation:** keep the server limits. The practical route is to reduce the file before
upload; the best later option is selecting columns and rows in the browser (for example with DuckDB-Wasm, **not
measured here**) and sending only the extract, which also keeps the rest of the file on the visitor's device. Raising
limits or adding a disk database on the free server is not recommended.

### Code size and complexity

Non-blank, non-comment lines in `api/app`; McCabe complexity per function.

| | Phase 1 | Phase 2 before refactor | Phase 2 final |
| --- | --- | --- | --- |
| Backend files / code lines | 27 / 6,106 | 30 / 7,653 | 33 / 7,859 |
| Largest module (code lines) | 1,082 (`intent.py`) | 1,335 (`intent.py`) | 867 (`intent.py`) |
| Functions with complexity over 10 / over 20 / maximum | 105 / 41 / 78 | 135 / 60 / 84 | 147 / 61 / 68 |
| Test code lines | 2,807 | 3,664 | 3,739 |

The brief asked for substantial simplification; **overall the code grew**, mainly for the new checks (conditions, plan
verification, grounding). The refactor split the planner and decomposed its worst functions with identical behaviour on
1,267 recorded outputs, 2,520 random conversation turns and 786 chart drawings.

### Browser

Built-in browser pane, local API behind the Vite proxy, desktop and a 375 px viewport: upload of the sample file,
section tabs from the keyboard (arrow keys, Home, End), chat answers with focus kept in the input, histogram, consent
texts, no horizontal overflow, no unlabelled form controls, and no console errors apart from the expected ones after
restarting the API. **Not done:** screen reader, real mobile devices, Safari, Firefox.

### Not verified

Anything on Render, Vercel or Linux; Docker (the daemon was not running and nothing was downloaded); live Anthropic,
Gemini and xAI calls.

## EDAgent intelligence upgrade: results (2026-12-04)

Final code on `feature/edagent-intelligence-and-analysis-upgrade`. Windows 11, Python 3.13.7, Node 22.16.0. All
datasets are synthetic. Nothing was deployed.

### Automated checks

- API tests: 439 passed (208 before the upgrade), with one existing Starlette/AnyIO deprecation warning.
- Frontend tests (`node --test scripts/test-api-timeout.mjs`): 10 of 10. Three failed after the interface gained new
  modules; the test loader was updated, and one expectation changed because the server now writes suggestions.
- Production web build and type check: succeeded.
- `scripts/verify_site_data.py`: 749 passed, 1 failed (the existing notebook line-ending mismatch).

### Chat understanding without AI

| Question set | Written by | First run | After fixing against it |
| --- | --- | --- | --- |
| `benchmark.py`, 124 cases | the author of the upgrade | 38 / 124 on the old code (30.6%) | 124 / 124 |
| `holdout.py`, 75 cases | an independent agent that did not read the application | 55 / 75 (73.3%) | 75 / 75 |
| `holdout2.py`, 64 cases | a second independent agent, after those fixes | 46 / 64 (71.9%) | 62 / 64 |

One wrong expected value in the first holdout was corrected (54 / 75 before the correction). First runs by category:

| Category | Holdout 1 | Holdout 2 |
| --- | --- | --- |
| Simple numbers | 11 / 15 | 5 / 7 |
| Entity spelling and identity | 9 / 10 | 7 / 10 |
| Column spelling | 6 / 8 | 6 / 7 |
| Multi-turn context | 10 / 12 | 5 / 8 |
| Clarification replies | 6 / 7 | 4 / 7 |
| Complex intentions | 3 / 10 | 7 / 10 |
| Charts | 6 / 8 | 5 / 8 |
| Unsupported requests | 4 / 5 | 7 / 7 |

Against the targets:

- **Deterministic numbers and chart specifications:** every test that asserts them passes. That covers the tested
  cases, not every phrasing.
- **At least 95% on unambiguous spelling and context follow-ups: not met on unseen wording.** First runs were 25 / 30
  (83%) and 18 / 25 (72%).
- **At least 90% on complex intentions: not met on unseen wording.** First runs were 3 / 10 and 7 / 10.
- Scores after fixing are regression results. No unseen set has been run since the last fixes.

**Wrong answers.** The most serious failures were questions answered with a number for something else: one in the first
holdout and three in the second. Further probing and browser use found more: “excluding East” returned East only,
“last month” returned the all-time total, “above the average” returned the average, “top 10 percent” returned ten rows,
and on the sample file “in which month was total Quiz the highest” returned two maxima. All are fixed and covered by
tests. The planner now rejects a plan that drops part of a question, which lowers the risk without removing it; each
answer shows the plan and filters it ran.

The two remaining holdout 2 cases are deliberate or declined: “farhan aly” asks “Did you mean Farhan Ali?” (a changed
letter is suggested, not assumed), and “Stark Industrys” is declined without AI.

### Live Groq planning

`live_groq_benchmark.py`, local key, free tier, synthetic data: 13 questions, 12 of which the local planner declines.

| Model | Passed | Wrong answers | Mean time |
| --- | --- | --- | --- |
| `openai/gpt-oss-120b` | 11 / 12 | 0 | 2.1 s |
| `qwen/qwen3.8-27b` | 10 / 12 | 0 | 2.3 s |
| `openai/gpt-oss-20b` | 8 / 12 | 0 | 2.0 s |

Every failure was a plan rejected by validation. After two planner instructions about parameter shape, and dropping
null parameters, `openai/gpt-oss-120b` passed 12 / 12 (mean 1.6 s). The questions are the same, so this confirms the
fix and does not estimate accuracy. It remains the default.

AI interpretation was tried live on two synthetic results (a grouped mean and a correlation) with
`openai/gpt-oss-120b`. Both replies passed the checks. The first attempt quoted long unrounded decimals in quotation
marks, so the evidence is now rounded before it is sent; the repeat read normally. Two replies do not measure how
often the model is accepted or useful.

### Time and memory

`measure_memory.py`, two local runs, including the in-process test client. Baseline process memory was 145–147 MB.

| File | Upload and profile | Global filter | Detailed report | Peak memory |
| --- | --- | --- | --- | --- |
| 200,000 × 7 (6.8 MiB) | 1.9–3.6 s | 0.9–1.7 s | 0.8–1.2 s | 238–246 MB |
| 20,000 × 121 (6.7 MiB) | 5.1–5.4 s | 0.6–1.4 s | 1.1–1.9 s | 257 MB |

Charts, chat questions and ZIP export took under 0.2 s; automatic analysis 0.3–0.8 s. Render’s free Linux instance,
its slower CPU and concurrent users were not measured. A 248,810 × 191 file exceeds the limits and is not supported.

Upload compared with `main` (`c4a1b44`) on the same files in one process, two uploads each: 200,000 × 7 took 3.9–4.0 s
on `main` and 1.4–1.5 s here; 20,000 × 121 took 9.5–12.4 s and 2.1 s. These come from a different run than the table,
so compare them only with each other. An intermediate version of this branch was slower than `main` (12.5 s and 22.9 s)
until import checks were changed to run on distinct values.

### Browser

Built-in browser pane with the local API behind the Vite proxy:

- Chat draft and answers survived tab switches. `/`, `/introduction`, `/visualization` and `/resources` loaded without
  console errors.
- A global filter showed “22 of 30 rows” and applied to a violin chart.
- Save a copy, delete the session and Resume restored filters and chart; deleting the copy emptied IndexedDB.
- A broken `.xlsx` and a `.pdf` upload showed readable errors. A role override marked an old answer outdated and
  Recompute updated it.
- At 375 px there was no horizontal overflow on the EDAgent tabs and chat worked; tabs switched from the keyboard.
- After an API restart the expired-session notice appeared and the sample file could be loaded and questioned.
- A detailed report printed by headless Edge (temporary profile, network blocked) gave 11 A4 pages with charts and
  tables intact.

### Not verified

Hosted Render and Vercel behaviour; live Anthropic, Gemini and xAI calls (mocked tests only); a screen reader; Safari
and Firefox, including their print dialogs.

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

## Phase 5B: independent production audit resolution (2026-12-06)

Baseline before any change: 985 backend and 23 frontend tests passed at `7ba8252`. Candidate: **1,234 backend tests
passed (1 skipped without the real Bike file, 1 expected failure for an undisclosed duplicate-header rename), 44
frontend tests passed**, `npm run build` succeeds, and `scripts/verify_site_data.py` reports 751 checks passed (two are new) and the
one documented Windows notebook line-ending mismatch. No research notebook was run and no research artefact changed.

### Findings and where they are resolved

| ID | Cause | Fix | Evidence | Status |
| --- | --- | --- | --- | --- |
| D01 | csv-parse autodetected one record delimiter from the header, so CRLF header + LF records failed and LF header + CRLF records left `\r` in values | `record_delimiter: ['\r\n', '\n', '\r']`, widths checked in the worker | `web/scripts/test-projection.mjs` (23 tests), full-file harness, browser | Verified locally; production verification after deploy |
| D02 | Render's live `ALLOW_BYOK` was true; repository (`render.yaml`, code default false) was already correct | none in code; owner set it false | `/api/health` read on 2026-12-06 reports `byok_allowed: false`; `test_provider_configuration.py` | Verified in production (read-only health check) |
| D03 | no scoring-verb negation, row nouns, “that year”, or granularity check; verifier accepted plans dropping the year | see Chat notes in [EDAgent](EDAGENT.md) | `test_audit_chat.py` | Verified locally |
| D04 | superlative with no measurement was executed with a guessed column | measurement clarification, never assumed | `test_audit_chat.py` | Verified locally |
| D05 | selected-column mode was strict about everything with a generic message | named categories, empty surplus fields accepted, strict otherwise | worker tests | Resolved; UTF-8-only is a documented difference |
| D06 | 10,228 is the number of 2024 reports, not hours | wording “387 of 10,228 crash reports had a valid recorded hour (3.78%)” | `verify_site_data.py` | Verified in the browser |

### D01 acceptance on the exact frozen WPRDC CSV

Source `2c13021f-74a9-4289-a1e5-fe0472c89881.csv`: 116,560,683 bytes, SHA-256
`c58a3901ee9aa845f5b33a9a3e930a2b95027367e5b2fef0225d4539db884511` (equal to the audit and the input-validation table),
248,810 records × 191 columns, unmodified. The original worker failed on it (reproduced). The final worker, run by
`web/scripts/check-projection-source.mjs` and compared cell by cell with a strict Python reader
(`scripts/verify_projection_extract.py`):

| Selected | Records | Cells | Extract bytes | Mismatched records | Node seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 (CRASH_MONTH) | 248,810 | 248,810 | 746,442 | 0 | 35 |
| 5 (the six without HOUR_OF_DAY) | 248,810 | 1,244,050 | 3,477,260 | 0 | 27 |
| 6 (CRASH_MONTH, DAY_OF_WEEK, TIME_OF_DAY, HOUR_OF_DAY, ILLUMINATION, WEATHER) | 248,810 | 1,492,860 | 4,223,702 | 0 | 27 |
| 7 (adds `_id`) | refused: “more than 214,285 data records, the limit for 7 selected columns” | | | | 23 |

The audit's five-column column choice could not be recovered (many selections give 3,722,463 bytes), so the five-column
size is the independently calculated one. The six-column extract (SHA-256
`2899899f84d27360046850a0c49e0f740ec2288d8894ce4f177223a4729e028c`) uploaded through the real API gives 248,810 × 6,
24,146 records in December and 10,228 missing ILLUMINATION values. The same worker in the isolated browser pane
(development build, one run) prepared the six columns in 36 s with the identical SHA-256; Node timings are a worker
harness on Windows, not Render or a user's browser, and depend on the machine.

### Other checks

- Review and replay by independent agents: 15 workflow-replay and 22 cleaning/session tests (including exported Python
  run outside the checkout, source-checksum refusal before computing, historical versions, undo/redo/reset, restoration
  after expiry or eviction for uploads, catalogue datasets and selected-column extracts). Jupyter was **not** launched in
  a fresh kernel; the notebook was checked as nbformat-shaped JSON whose code cells compile.
  One replay defect was fixed (replay used the analysis view that live chat does not) and one recompute defect
  (`_run_saved`) was fixed.
- 150 import-limit and chart-population tests: record caps for 1–20 columns, 200,000/500,000/1,000,000 records, byte
  limits, malformed JSON, parity and deliberate differences between importers, ties, bands, all-missing groups,
  sampling. Peak Python allocations (tracemalloc, Windows) were 17–97 MiB for these; they are not Render measurements.
  Fixed: NUL in ordinary uploads, label sort of a missing category, undisclosed overflowed sums. Open: duplicate headers
  are renamed without a note (strict expected failure).
- Browser (isolated pane, no sign-ins) at 375, 768 and 1440 px: 191-header search, selection kept across searches,
  capacity text, progress, Stop, and specific errors (invalid UTF-8, extra field, quoting, wrong delimiter, 214,286
  records for seven columns); no horizontal overflow; every control has an accessible name; the API-key field is absent
  with BYOK off; Chat clarification and its result. This is not a screen-reader test. No Docker/Linux resource run was
  possible; Render memory and latency remain unmeasured.
- Fresh matched evaluation: 36 questions on Penguins, Iris and Bike written by a separate agent that had not seen the
  code, answers computed with pandas, local mode, same questions on `7ba8252` and on the candidate: correct 3 → 9 of
  36, unnecessary refusals 27 → 19 (the rest are declines that were right, a clarification that was right, or one
  question needing a manual check), correct clarification 0 → 1, **no silent wrong answer** in either. One new answer
  (“plot the average daily rentals by month”) was a different but valid reading (24 monthly means). Groq was **not**
  evaluated: there is no key in the local environment and the live key belongs to the owner. This is a small,
  unequal, known set and not an accuracy estimate; local mode still declines much free phrasing, and the manual
  analysis interfaces are unchanged.
- Independent adversarial review: 8 findings, all reproduced. Findings 1–7 and the blank-run and unknown-column parts of
  8 were fixed with regression tests (commit “address review findings”). Left as designed: a one-column header that
  contains another delimiter is reported as a delimiter problem, an unquoted inch mark is a quoting error, and a
  provider plan for “per day of the week” (a weekday column) is now refused where the local reader declines, so it is
  retried or declined rather than answered with the wrong grouping.

### Not verified

Groq-assisted behaviour live; Jupyter kernel execution; Linux/Docker free-tier resource limits; production behaviour of
the new build (not deployed); a screen reader; the browser run on the full file in more than one browser.
