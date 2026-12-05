# EDAgent

EDAgent profiles and analyses one uploaded dataset at a time. Every number comes from approved pandas operations on the
server. The workspace has Overview, Quality, Rows, Visualise, Chat and Reports. **Try sample dataset** loads five
synthetic assessments; in Chat, try “Compare Maya Rao with her classmates” and then “Show this graphically”.

Everything except AI planning and AI interpretation works without any AI key.

## Import and analytical roles

CSV, TSV, delimited TXT, JSON, JSON Lines and XLSX uploads use the limits in `.env.example`. Excel opens the first sheet
unless another is named. Formulas are read as cached values; the import audit inspects a limited set of formula patterns
and never calculates formulas or follows links. Empty delimited cells and JSON nulls are missing; a literal `NA` stays
text. Large integer identifiers and codes with leading zeros stay text. Rows keeps imported values and flagged structural
rows (repeated headers, formula-backed summary rows); analysis excludes them unless asked.

Overview shows record counts, missingness, data types, column summaries and a few observations computed from the profile.
Open **Review import audit and column roles** for storage types, role explanations, overrides and date formats. An identifier needs more evidence than distinct values, such as an
identifier-like name (`Roll No`, `Order ID`, `zip`), or an ordered run of integers in the first or a row-number column.
Unique, consecutive test scores or prices therefore stay measurements. Any role can be corrected in Overview.

Dates written as `03/04/2026` are ambiguous and stay text until a day/month order is chosen in the import audit. The uploaded
values are never rewritten. Changing a role or date format raises the schema version, drops conversation state that used
those columns, and marks earlier results **outdated**, each with a Recompute button.

## Global filters

One set of filters (up to 10 conditions, all or any) applies to Rows, Visualise, Chat and reports. The active filters and
the number of rows in view are shown above every tab, and each result records the filters it was computed under. Column
roles stay as profiled on the whole file, so a filtered subset is never retyped. Filters that match no rows are refused.
A chart may add its own filters or ignore the global ones.

## Charts

Bar (grouped, stacked or percent-stacked), pie, donut, histogram, line over time, scatter with an optional trend line,
box, violin, cumulative distribution (ECDF), correlation heatmap and missing values. The builder sets X, Y, grouping,
aggregation, sort order, top-N, filters, title, axis labels and colour; the same specification can be created and
changed in Chat.

**Bins are explicit.** `bin_width: 10` (“intervals of 10”) gives bands ten units wide; `bins: 10` gives ten equal bands;
`bin_edges` (“0-40, 40-60, 60-100”) gives exactly those bands. A band includes its lower edge and excludes its upper one,
except the last, which includes both. Values that are missing or outside the bands are counted and reported. Histograms,
banded bar and pie charts, band tables and Chat share this definition (`api/app/bins.py`). A histogram with no binning
requested gets one bar per value over a small range of whole numbers, and otherwise about √n bars, between 5 and 30.

Colour groups are limited to 8. Scatter plots draw a seeded sample of at most 5,000 points, and violin outlines and long
ECDF curves are thinned to 1,000 points; each chart says so, and its statistics and table use every value. “Values plotted
in this chart” lists exactly what is drawn, or a summary when the figure draws raw points.

## Chat

### Local planner and entity resolution

Recognised questions become validated plans without an AI call: summaries, grouped and ranked results, counts, banded
tables, charts, comparisons of one record with the others, correlations, associations, group differences, outliers,
missing values, the best or worst day, week, month, quarter or year of a date column, and the automatic analysis.
Exclusions (“except East”, “all customers but Globex”) become “not equal” filters.

Row questions such as “Who got 38 marks?”, “Which transactions had Revenue above 100?” and “Who scored at least 30?”
return identifiers and measurements, with exact counts. “Above” is strict and “at least” includes the cutoff. Score
shorthand uses a clearly named overall measure when available and asks for a column when choices are plausible. For a
truncated filtered listing, ask “Show the next page.” “Sort them by marks” and “What is their average?” retain the
filtered population, including rows outside the preview. “How many scored below average?” first computes the average
of recorded values in the active view, then counts rows below it.

The planner answers only when the whole question is carried into the plan: every meaningful word accounted for, every
named column, value, name and identifier used, and no qualifier dropped (a share such as “top 10 percent”, a period such
as “last month”, a comparison with an average or another column). Otherwise it asks, or hands the question to AI
planning when that is allowed. This lowers, but cannot rule out, a misread; each result shows the plan and filters it ran.

Which rows a question speaks of (negation, bounds and ranges, periods, missing values, thresholds on group totals, “and”
or “or”) is read in one place, `conditions.py`, for every kind of request; logic it cannot express is reported, never
dropped. The planner is `intent.py` (tables), `intent_charts.py` and `intent_compare.py`, with shared readings in
`intent_slots.py`. An AI-written plan must also pass `verify.py`: it is checked against the question and the data for the
rows analysed, invented conditions, and a missing ranking, threshold, summary or grouping.

Column names, category values and names are resolved in one place (`entities.py`, `reading.py`): exact, then same words
ignoring case and accents, words in order, initials, any order, and finally spelling. A spelling correction is applied
only when one label is clearly ahead and the difference looks like a typing slip, and the answer says so. **Anything
containing digits, such as a roll number or order ID, is matched exactly and never corrected.** Ambiguous names offer the
candidates; records sharing a name are told apart by identifier and by the categories in which they differ.

Wording that can mean two things is handled by stated assumptions. “Top 3 customers by Revenue” totals each customer;
“which student has the lowest Total” ranks individual rows, because student names are nearly unique.

### Conversation memory and clarifications

Each session keeps the last 8 exchanges and, apart from them, the analytical state: the record under discussion, the last
comparison, table and chart, and any open question. Follow-ups change only what they name (“make it a pie chart”, “use
intervals of 5”, “and for East?”, “what is his Attendance?”, “now only against the South section”). “How many of them…”
keeps the conditions of the previous result, and is declined when those rows cannot be restated as filters (a top-N
list, or “their” after grouped results). A new subject replaces the old one. `reset`, a new upload or
a deleted session clears everything, and a role change drops state that used that column. Nothing is shared between
sessions.

A word that points elsewhere is never ignored. “His”, “her” or “its” must lead to a particular record or to the leading
group of the question before it in the same message; “them” or “those” need something earlier to refer to. After a
message that got no answer, such words are not read as older context; a follow-up that does build on the earlier answer
says so and names the message it skipped.

A clarification can be answered by clicking an option or in words (“yes”, “the second one”, “the one in East”, “the
male one”, or just the identifier). An
unanswered question is repeated once; after that the first option is used and the assumption stated. Unsupported requests
(forecasts, causes, editing data, sending files, writing code) say so at once and, where possible, offer the closest
supported analysis.

One message may hold up to 4 steps (“which region sold most, and how is it split across products”), and a later step may
use a label found by an earlier one. Steps run in order under a 20-second budget.

## AI providers

Chat offers Groq and the configured Auto model (`GROQ_MODEL=openai/gpt-oss-120b`). Select **Allow Groq assistance** once
for the analysis session. Questions first use the local planner and use Groq when the local planner needs help.
**Use local chat only** withdraws that consent. Switching providers requires a new consent. API clients must send
`allow_ai: true` to permit a planning request. If the configured Groq model is withdrawn or rate limited, one other
supported Groq model is tried and the answer identifies its planner. The selected provider stays the same.
Other configured providers remain selectable. The interface shows each provider as not configured,
configured, working, rate limited, invalid model, authentication failed, timed out or unavailable.

**What is sent for planning:** the question, column names (shortened and stripped of markup) and roles, the row count,
and the operation and column names of the previous step. No filename, rows, cell values, earlier questions or results.
Before it is sent, record names and identifiers found in the file (including recognised misspellings), email addresses
and numbers of ten or more digits in the question are replaced by `ENTITY_n`. The planner also masks quoted or capitalised
names after explicit cues such as “named”. Other names and free text can still reach the provider, and column names and
category values can themselves be revealing. A provider's reply must name approved operations with valid parameters, and the server runs
it. Model output is never executed as code or SQL.

**AI interpretation** is a separate switch. It sends the computed figures of the results (never record listings, but
including those of a record being compared) and category labels, with record names and the values of private columns
(names, identifiers, contact details, free text) replaced by `ITEM_n`. The reply is shown beside the computed findings
only if `grounding.py` accepts it: each number must belong to the group, column and statistic the sentence gives it, and
rankings, comparisons, signs and strength words must be true of the evidence; claims of causes, predictions or
significance are refused. The check is a strict filter on common mistakes, not a proof, and it withholds some correct
replies.

Keys live in backend environment variables; `api/.env` is ignored by Git. Bring-your-own-key is off by default; when
enabled, a key must name its provider, is used for one request and is never stored or logged. When AI fails, local
analyses, charts and reports keep working.

## Automatic analysis

`api/app/eda.py` produces ranked findings, each with its columns, method, population, table, chart and caveats. It powers
“key insights” in Chat, suggested questions and reports. It checks missing values, constant and derived columns, exact
duplicates and inconsistent spellings; skew, dominant categories and unusual values (robust z-score from median and MAD);
Pearson and Spearman correlation and group differences (Mann-Whitney or Kruskal-Wallis with ε²). Detailed adds category
associations (chi-square with bias-corrected Cramér's V) and monotonic trends over time when supported.

A tested relationship is reported only when its effect is material and, where a p-value exists, it survives
Benjamini-Hochberg adjustment across the tests run. Chi-square p-values are withheld when expected counts are too small.
Pairs that are related by construction (a total and its parts) are not ranked as discoveries. An optional objective
moves findings about the columns it names to the top and prioritises those columns for screening. Quick screens up to
8 numeric and 6 grouping columns. Detailed screens up to 25 numeric and 12 grouping columns. Group columns can have up
to 12 levels. Screening uses a fixed random sample above 50,000 rows and a 12-second budget.
p-values use large-sample approximations implemented in NumPy and checked against SciPy reference values.

## Reports and exports

**Generate EDA report** runs the automatic analysis from the current data view without an AI provider. **Quick** covers
quality, typical values, selected distributions and standout patterns. **Detailed** adds co-missingness patterns,
more systematic unusual-value checks, categorical associations and time trends where the data support them. Name a
measure or category in the optional objective to add a focussed comparison of associated columns with effect sizes,
sample sizes, adjusted p-values where available and flags for mathematical dependencies. The HTML
is self-contained (static SVG charts, no scripts, works offline) and **Print or save as PDF** uses the browser's print
styles, so no PDF service is involved. It states filters, populations and methods. The same report is served from memory
until the filters or column settings change.

**Export session** is a record of what was done: overview, quality checks, saved charts and chat answers, as HTML
(static charts, interactive when online), JSON, or ZIP with every result table as CSV. CSV cells that a spreadsheet
would read as formulas are escaped. Reports and exports can contain uploaded values; review them before sharing.

## Sessions, saved copies and privacy

Uploads and results live only in server memory. A session is deleted after 60 minutes without activity, on **Delete
session**, on memory-pressure eviction, or when the server restarts. While a session is open, the chat draft, messages,
pending question, AI settings and report survive switching tabs.

Nothing is stored in the browser unless the visitor chooses **Save a copy on this device**. That stores the uploaded file,
column settings, global filters and the descriptions of up to 30 saved results (at most 5 copies) in IndexedDB. API keys,
AI-written text, results and conversation context are not stored. **Resume** uploads the file again and
`POST /api/sessions/{sid}/restore` recomputes every result; items that cannot be rebuilt are listed. Copies can be
deleted from the upload page or Reports. Anyone using the same browser profile can open them.

## Limits on the free tier

Defaults: 10 MB, 200,000 rows and 300 columns per upload, and a workbook may expand to at most 50 MB; 8 sessions within
a 240 MB data budget; 100 saved results, 2 MB each and 8 MB encoded per session. One upload is parsed at a time, and
before it is read the sessions idle longest are dropped until at most half the budget is held. Analyses run on 2 worker
threads with at most 24 queued (then `429 server_busy`), and NumPy uses one maths thread. Request bodies over twice the
upload limit (2 MB for other requests) are refused as they arrive, uploads are rate limited per client and in total, and
chat, provider calls and reports are rate limited. Production must use one API process. On a free server a large file
takes minutes to read, especially a large workbook; the page waits up to six minutes.

A file such as one of 248,810 rows × 191 columns is far beyond these limits and is not supported: reading all of it needs
about 1 GB. Keep only the columns and rows needed and upload that extract. [VALIDATION.md](VALIDATION.md) gives the
measurements behind these limits and the options considered for larger files.

## API

All routes are under `/api` and return errors as `{"error": {"code", "message"}}`.

| Route | Purpose |
| --- | --- |
| `GET /health` | Status, provider readiness and limits |
| `POST /sessions`, `GET`/`DELETE /sessions/{sid}` | Upload, restore the view (does not extend the idle timer), delete |
| `POST /sessions/{sid}/roles`, `/filters` | Column roles and date formats; global filters |
| `GET /sessions/{sid}/rows`, `POST /rows/search` | Page through and search rows |
| `POST /sessions/{sid}/charts`, `/chat`, `/report` | Charts, questions, EDA report |
| `POST /sessions/{sid}/results/{rid}/recompute`, `DELETE …/results/{rid}` | Update or remove a saved result |
| `POST /sessions/{sid}/restore` | Rebuild a saved workspace on a fresh upload |
| `GET /sessions/{sid}/export/{report.html,results.json,bundle.zip}` | Session export |
| `POST /models` | Check a provider's model |

## Testing

```powershell
api/.venv/Scripts/python -m pytest api/tests -q
```

```powershell
api/.venv/Scripts/python api/tests/benchmark.py -v
```

```powershell
node --test web/scripts/test-api-timeout.mjs
```

```powershell
npm.cmd --prefix web run build
```

`api/tests/datasets.py` builds synthetic tables (students, sales, sensors, flowers and others); expected answers are
computed with pandas, independently of the application. `benchmark.py`, `holdout.py`, `holdout2.py` and `devset.py` are
question sets that have all been inspected during development, so they measure regressions, not generalisation.
`measure_memory.py` times a session on files near the limits and `measure_large.py` the options for a much larger table.
Two opt-in scripts call Groq with synthetic data using the key in `api/.env`: `live_groq_smoke.py` and
`live_groq_benchmark.py` (compares models). Results are recorded in [VALIDATION.md](VALIDATION.md).
