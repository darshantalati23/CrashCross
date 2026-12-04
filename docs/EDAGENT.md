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

Storage type and **analytical role** are separate. Roles are numeric, categorical, entity, identifier, text, datetime and
boolean, each shown with the reason it was chosen. An identifier needs more evidence than distinct values: an
identifier-like name (`Roll No`, `Order ID`, `zip`), or an ordered run of integers in the first or a row-number column.
Unique, consecutive test scores or prices therefore stay measurements. Any role can be corrected in Overview.

Dates written as `03/04/2026` are ambiguous and stay text until a day/month order is chosen in Overview. The uploaded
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
banded bar and pie charts, band tables and Chat share this definition (`api/app/bins.py`).

Colour groups are limited to 8. Scatter plots draw a seeded sample of at most 5,000 points, and violin outlines and long
ECDF curves are thinned to 1,000 points; each chart says so, and its statistics and table use every value. “Values plotted
in this chart” lists exactly what is drawn, or a summary when the figure draws raw points.

## Chat

### Local planner and entity resolution

Recognised questions become validated plans without an AI call: summaries, grouped and ranked results, counts, banded
tables, charts, comparisons of one record with the others, correlations, associations, group differences, outliers,
missing values, the best or worst day, week, month, quarter or year of a date column, and the automatic analysis.
Exclusions (“except East”, “all customers but Globex”) become “not equal” filters.

The planner answers only when the whole question is carried into the plan: every meaningful word accounted for, every
named column, value, name and identifier used, and no qualifier dropped (a share such as “top 10 percent”, a period such
as “last month”, a comparison with an average or another column). Otherwise it asks, or hands the question to AI
planning when that is allowed. This lowers, but cannot rule out, a misread; each result shows the plan and filters it ran.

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

A clarification can be answered by clicking an option or in words (“yes”, “the second one”, “the one in East”, “the
male one”, or just the identifier). An
unanswered question is repeated once; after that the first option is used and the assumption stated. Unsupported requests
(forecasts, causes, editing data, sending files, writing code) say so at once and, where possible, offer the closest
supported analysis.

One message may hold up to 4 steps (“which region sold most, and how is it split across products”), and a later step may
use a label found by an earlier one. Steps run in order under a 20-second budget.

## AI providers

Groq is the default (`DEFAULT_PROVIDER`, `GROQ_MODEL=openai/gpt-oss-120b`) and has a free tier. If the configured Groq
model is withdrawn or rate limited, one other supported Groq model is tried and the answer says which planned it. A
provider is only used when the visitor has switched AI planning on, and the one chosen is never swapped for another; only
a request that names none, on a server without a Groq key, goes to the first provider that has one. Anthropic, Gemini and
xAI remain selectable when their server keys are set. The interface shows each provider as not configured,
configured, working, rate limited, invalid model, authentication failed, timed out or unavailable.

**What is sent for planning:** the question with record names and identifiers replaced by `ENTITY_n`, column names
(shortened and stripped of markup) and roles, the row count, and the operation and column names of the previous step. No
filename, rows, cell values, earlier questions or results. A provider's reply is only a plan: it must name approved
operations with valid parameters, and the server runs it. Model output is never executed as code or SQL.

**AI interpretation** is a separate switch. It sends summary statistics of one result (never record listings; labels
replaced by placeholders). The reply is shown beside the computed findings and is withheld if it quotes a number that is
not in the evidence or claims causes, predictions or significance.

Keys live in backend environment variables; `api/.env` is ignored by Git. Bring-your-own-key is off by default; when
enabled, a key must name its provider, is used for one request and is never stored or logged. When AI fails, local
analyses, charts and reports keep working.

## Automatic analysis

`api/app/eda.py` produces ranked findings, each with its columns, method, population, table, chart and caveats. It powers
“key insights” in Chat, suggested questions and reports. It checks missing values, constant and derived columns, exact
duplicates and inconsistent spellings; skew, dominant categories and unusual values (robust z-score from median and MAD);
Pearson and Spearman correlation; group differences (Mann-Whitney or Kruskal-Wallis with ε²); category associations
(chi-square with bias-corrected Cramér's V); and monotonic trends over time.

A tested relationship is reported only when its effect is material and, where a p-value exists, it survives
Benjamini-Hochberg adjustment across the tests run. Chi-square p-values are withheld when expected counts are too small.
Pairs that are related by construction (a total and its parts) are not ranked as discoveries. An optional objective
moves findings about the columns it names to the top. Bounds: 25 numeric and 12 grouping columns (12 levels at most),
a fixed random sample of 50,000 rows for tests, and a 12-second budget; any bound reached is listed in the limitations.
p-values use large-sample approximations implemented in NumPy and checked against SciPy reference values.

## Reports and exports

**Generate EDA report** runs the automatic analysis itself, with no earlier questions and no AI. Quick or detailed, with
an optional objective. Sections: executive summary, overview, data quality, distributions, relationships, group
comparisons, trends, outliers, statistical findings, key insights, limitations, conclusions and reproducibility. The HTML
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

Defaults: 10 MB, 200,000 rows and 300 columns per upload; 8 sessions within a 240 MB data budget; 100 saved results,
2 MB each and 8 MB encoded per session. One upload is parsed at a time, analyses run on 2 worker threads with at most 24
queued (then `429 server_busy`), request bodies over twice the upload limit are refused before being received, and
uploads, chat, provider calls and reports are rate limited. Production must use one API process. A file such as the
research extract (248,810 × 191) exceeds these limits and is not supported. Measured times and memory are in
[VALIDATION.md](VALIDATION.md).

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

`api/tests/datasets.py` builds synthetic students, sales, sensors and flowers tables; expected answers are computed with
pandas, independently of the application. `benchmark.py` is the development question set. `holdout.py` and `holdout2.py`
were written without reading the application; `measure_memory.py` times a session on files near the limits. Two opt-in
scripts call Groq with synthetic data using the key in `api/.env`: `live_groq_smoke.py` and `live_groq_benchmark.py`
(compares models). Results are recorded in [VALIDATION.md](VALIDATION.md).
