# EDAgent

EDAgent profiles, cleans and analyses one dataset at a time: a file you upload, or one from its small public library.
Every number comes from approved pandas operations on the server. The workspace has Overview, Quality & Clean, Rows,
Visualise, Chat and Reports. In the library's synthetic **Assessment demo**, try “Compare Maya Rao with her classmates”
in Chat and then “Show this graphically”.

Everything except AI planning and AI interpretation works without any AI key.

## Public dataset library

The landing page offers **Upload your dataset** and **Explore public datasets**. Each card shows size, delivery, licence
and source; **Preview** shows three sample rows, column notes, example questions and the citation without loading
anything. **Analyse** opens an ordinary session: every tab, report, export and limit works as for an upload. The session
bar names the source, Overview holds the documentation, and reports and exports record variant, licence, citation and the
file's SHA-256. After a session expires, one click opens the same dataset again; a saved copy keeps only its id and
version.

| Dataset | Variant | Rows × columns | Data file | Licence | Delivery |
| --- | --- | ---: | ---: | --- | --- |
| Palmer Penguins | `penguins.csv`, palmerpenguins commit 156daa4 | 344 × 8 | 15,241 B | CC0 1.0 | bundled |
| Iris | UCI `data.csv` export | 150 × 5 | 4,615 B | CC BY 4.0 | bundled |
| Assessment demo | synthetic records written for EDAgent | 5 × 7 | 270 B | CC0 1.0 | bundled |
| Student Performance | UCI `student-mat.csv` (mathematics course) | 395 × 33 | 56,993 B | CC BY 4.0 | fetched |
| Bike Sharing | UCI `day.csv` (daily totals) | 731 × 16 | 57,569 B | CC BY 4.0 | fetched |
| Wine Quality | UCI `winequality-red.csv` | 1,599 × 12 | 84,199 B | CC BY 4.0 | fetched |
| Wine Recognition | UCI `wine.data`, column names from `wine.names` | 178 × 14 | 10,782 B | CC BY 4.0 | fetched |

No restaurant or retail table is included: no small one was found whose licence for reuse could be verified.

### How loading works

`api/app/public_data/catalogue.json` is the only manifest; `api/app/library.py` is the loader. The browser sends a
catalogue id, never an address. Listing the library reads the manifest only; data is read or fetched when chosen.
Downloads use HTTPS to approved hosts (currently `archive.ics.uci.edu`), re-check every redirect, allow 3 redirects, 45
seconds and 2 MB (counted while streaming), and refuse web pages. A ZIP is opened in memory and only the named member is
read. The data file must match the manifest's SHA-256 and shape, so a changed source is reported, never analysed.
Verified downloads are cached in at most 1 MB of memory and shared by people who choose them together; nothing is written
to disk. Loading counts against the same rate limits, one-file-at-a-time parsing and session memory budget as an upload.

Some files need a little care, all stated in the manifest: penguins marks missing values as `NA`; `wine.data` has no
header row; some integer codes (bike season and weekday, study-time bands, wine cultivar) are documented as categories,
which you can still change. The bike archive's readme labels season codes differently from what its dates show; the
column note follows the dates.

### Adding a dataset

1. Check the licence on the source's own page, not only that the file downloads, and keep the citation. Prefer data
   without personal details.
2. Pin a source: a commit or versioned address, or the publisher's archive. A new host must be added to `ALLOWED_HOSTS`.
3. Keep data files well under 2 MB. Bundle a file in `api/app/public_data/` only if it is tiny and may be redistributed
   (all bundled data is about 20 KB); `.gitattributes` keeps its bytes exact.
4. Add one entry: the SHA-256 and size of the data file itself (the ZIP member, if used), rows, columns, filename, three
   preview rows copied from it, and only where needed `header`, `missing`, `roles` and `column_notes`.

   ```powershell
   (Get-FileHash -Algorithm SHA256 .\data.csv).Hash.ToLower()
   ```

5. Write three to five example questions with real column names. The local planner must answer each without AI.
6. Run `test_library.py` and `live_library_smoke.py` (below) and check the column roles in Overview.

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

## Quality & Clean

The tab shows the automatic checks, suggested fixes, a manual cleaning form, the history and the working data against
the file as imported.

**The import is never changed.** Confirmed changes make a separate working copy, which Overview, Rows, Visualise, Chat,
global filters, reports and exports then use. A public dataset's file and its checksum are never altered. When cleaning
starts, rows the import audit marked as structural (repeated headers, formula totals) are not part of the working data;
Reset brings the original view back.

### Operations

| Operation | What it does | Safeguards |
| --- | --- | --- |
| Fill missing values | mean, median, most frequent value, a given value, previous or next value | tied modes and empty columns are reported; forward and backward fill need a date or numeric order column |
| Remove rows with missing values | missing in any or all chosen columns | |
| Remove duplicates | all columns or chosen ones; keep first, last or none | matching on columns without an identifier must be acknowledged: a shared name is not a duplicate |
| Tidy text | trim, collapse spaces, change case | identifiers keep their case; case changes next to units must be acknowledged |
| Replace or merge labels | exact values only | changing a number or code inside a label must be acknowledged |
| Convert type | number, text, true/false, date | unreadable values refuse the change unless you choose to leave them missing; leading zeros and more than 15 digits are reported; ambiguous dates need a day/month order |
| Rename, keep, remove or reorder columns | | names stay unique ignoring case |
| Remove or keep rows by condition | the same conditions as filters | a label that is not exactly in the data is offered as a choice, never guessed |
| Create a column | sum, average, difference, product, ratio, percentage, scale, round, numeric bands | a missing input or division by zero leaves the result missing |
| Unusual values | cap or remove at bounds you give, or remove chosen records | Tukey fences are only a starting suggestion |

There are no formulas, expressions or scripts: each operation is a fixed function with checked parameters
(`api/app/transforms.py`). No threshold, currency, unit or conversion is assumed.

### Preview, confirmation and history

Every change is previewed first: the affected columns and rows, sample records before and after (label counts for text
changes), the dimensions, missing cells and duplicates before and after, and any warnings, which must be ticked. Apply
sends back the preview's id; it is refused (`409 stale_preview`) if the data or column settings changed meanwhile. Up to
4 steps can be confirmed together; if one fails, nothing changes.

Up to 25 confirmed changes are kept. **Undo** rebuilds the working data from the import by repeating all but the last
change, so no copy is stored per step; **Redo** applies it again; a new change discards what could be redone; **Reset to
original** asks first and clears the history. After any of these, global filters follow renamed columns (or are cleared,
with a message, if they no longer work), saved results are marked **outdated** with a Recompute button, and the
conversation context and cached report are dropped. Dates are given their day/month order on the imported file; on cleaned
data use **Convert type**.

### Suggested fixes

Found with fixed rules from the profile, without AI (`api/app/recommendations.py`): exact duplicates, numbers stored as
text, stray spaces, differently written or possibly misspelt category labels (never names, and never words with different
first letters), ambiguous dates, missing values, constant columns and unusual values. **Preview fix** opens the same
preview; suggestions that need a decision open the form filled in instead.

### Cleaning in Chat

Requests such as “Remove duplicate rows”, “Replace missing Quiz marks with the median”, “Standardise the spelling of
Section names”, “Rename In-Sem 2 Total Marks to Total”, “Create a new column containing Quiz plus Project”, “Remove rows
with negative revenue”, “Convert Date to a proper date column” and “Undo the previous cleaning operation” produce a
**proposed change** with the same preview, and Apply or Cancel. Nothing changes from the message itself. Wording the
local reader does not understand goes to the chosen provider only with planning consent (the request with recognised
names masked, and column names and roles); its steps must use the operation, values, direction and rows the request
states, or they are not shown (`api/app/cleaning_intent.py`).

### Exports and saved copies

**Download cleaned CSV** writes every working row (global filters do not limit it); dates in ISO form, numbers in full,
and text a spreadsheet would read as a formula prefixed with an apostrophe. A spreadsheet may still drop leading zeros
when it opens a CSV. **Download steps (JSON)** records the file's SHA-256, catalogue id and version, and every step with
its parameters. Reports and session exports of cleaned data say so and list the changes. A saved copy keeps the original
file (or catalogue reference), the steps and the checksum, and repeats the steps only on a file with that checksum;
cleaned rows are never stored. The reproducible workflow export is described below.

## Global filters

One set of filters (up to 10 conditions, all or any) applies to Rows, Visualise, Chat and reports. The active filters and
the number of rows in view are shown above every tab, and each result records the filters it was computed under. Column
roles stay as profiled on the whole file, so a filtered subset is never retyped. Filters that match no rows are refused.
A chart may add its own filters or ignore the global ones. How typed values are read is described below; **Exact text
only** turns close matching off (`"exact": true` in the API).

## Search and matching

Row search, global and chart filters, chat plans, cleaning and clarification replies use one engine (`entities.py`,
`filters.py`). Stages run from most to least certain: equality ignoring case and spacing; the same words ignoring accents
and punctuation; words in order; initials; any order; then spelling. A spelling correction needs one clearly leading
label, a difference that looks like a typing slip and unchanged first letters (“early” is never read as “yearly”); a
changed letter (“Patil” for “Patel”) is only suggested. Where the match decides which rows are analysed or changed, a
correction applies on its own only when another word of the label was typed exactly (“Vishsh Shah”); a single corrected
word (“Nroth”, “county” for “country”) is asked about first. A Rows search, which only lists rows, may show the one
likely label and says so.

**Rows** offers three searches. With names `Vishesh Kumar Shah`, `Vishesh Amar Patel` and two records called
`Maya Avani Rao` (a filter or question using a lone misspelt word asks first):

| Typed | Matches | Contains | Starts with |
| --- | --- | --- | --- |
| `Vishesh Shah`, `Shah Vishesh`, `Vishsh Shah` | matched to Vishesh Kumar Shah, and says so | no rows; offers that name | no rows |
| `Vishesh` | both rows, listed as candidates | both rows | both rows |
| `Vishsh Kum` | suggests Vishesh Kumar Shah | no rows; offers it | no rows; offers likely beginnings |
| `Maya Rao` | both Maya records, noting they may be different people | no rows; offers the name | no rows; offers the name |

Literal results are never mixed with suggestions, and a common prefix returns every literal hit. Identifiers, numbers,
dates, true/false values and text that is really a code (mostly without letters, or e-mail addresses) are matched
exactly in every mode. Numbers inside labels must be typed exactly: `Sectoin 2` reads as `Section 2`, never as
`Section 3` or `Section 25`. A sign or decimal point belongs to its number (`-5`, `0.5`), and a short word beside a
number is never respelled (`mg` is not `mcg`). Fewer than four letters are never corrected. Long free text (typically
more than eight words) is searched for the phrase or all the words, never respelled; input over 80 characters gets no
spelling suggestions, and neither do columns with more than 10,000 distinct labels, which the result says.

Typed values are read against the whole upload. A label that the global filters leave out is reported as filtered out
(or simply matches nothing), never replaced by a similar label that remains.

**Filters** change the analysed rows, so they are stricter. Only “is” and “is one of” are substituted without asking, and
only for one clear label; the substitution is shown, and the filter is marked exact so that recomputing it never reads
the typed words again. “Is not”, “contains” and “starts with” are never changed: if the typed text seems to mean another
label, the interface offers the choices (`422 needs_choice`). Chat does the same, keeps the settled label in its plan, and
asks before excluding anything it would have had to guess. An AI plan for a misspelt exclusion is refused unless it
repeats the words as written, so that running it asks which label was meant.

Paging through a row search reuses the positions found (under 1 MB per session, replaced by the next search and ignored
after a filter or role change). Caching normalised labels instead was measured at about 17 MB for 48,000 labels and was
not worth that on the free server.

## Charts

Bar (grouped, stacked or percent-stacked), pie, donut, histogram, line over time, scatter with an optional trend line,
box, violin, cumulative distribution (ECDF), correlation heatmap and missing values. The builder sets X, Y, grouping,
aggregation, sort order, top-N, filters, title, axis labels and colour; the same specification can be created and
changed in Chat. Box and violin plots group by categories, bands, or a numeric column with at most 20 distinct values
(such as a quality score).

**Bins are explicit.** `bin_width: 10` (“intervals of 10”) gives bands ten units wide; `bins: 10` gives ten equal bands;
`bin_edges` (“0-40, 40-60, 60-100”) gives exactly those bands. A band includes its lower edge and excludes its upper one,
except the last, which includes both. Values that are missing or outside the bands are counted and reported. Histograms,
banded bar and pie charts, band tables and Chat share this definition (`api/app/bins.py`). A histogram with no binning
requested gets one bar per value over a small range of whole numbers, and otherwise about √n bars, between 5 and 30.

Colour groups are limited to 8. Scatter plots draw a seeded sample of at most 5,000 points, and violin outlines and long
ECDF curves are thinned to 1,000 points; each chart says so, and its statistics and table use every value. “Values plotted
in this chart” lists exactly what is drawn, or a summary when the figure draws raw points.

## Chat

The conversation comes first. The question box stays at the bottom of the screen through a long conversation and stops
with it above the page footer. Beside it, **Chat settings** holds the provider, model, key, consent and interpretation: a
side panel on wide screens, a sheet on phones. A line underneath shows the mode: local only, assistance on, or provider
unavailable. Four starter questions are offered, with more on request; **Start a new analysis** clears what earlier
questions established without deleting saved results.

### Local planner and entity resolution

Recognised questions become validated plans without an AI call: summaries, grouped and ranked results, counts, banded
tables, charts, comparisons of one record with the others, correlations, associations, group differences, outliers,
missing values, the best or worst day, week, month, quarter or year of a date column, and the automatic analysis.
Exclusions (“except East”, “all customers but Globex”) become “not equal” filters.

“Average X by (per, for each) Y” groups by Y even when Y is a number or date, such as a rating, semester or year;
“average X and Y” stays two figures. Numeric groups are listed in their own order unless a ranking is asked for. A
column with more than 50 values offers 10 intervals, or months and weeks for dates, instead of being cut short. A local
or AI plan that drops a requested grouping is rejected.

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

So that a correct plan is not refused for its form, the check also accepts a few other statements of the same thing, each
deliberately narrow:

- **Yes/no columns in plain words.** “On holidays”, “for smokers” or “non-working days” state one side of a column
  holding two values such as 0/1 or yes/no. The column must be named once, in that frame, and the rest of the question
  must be plain wording the check knows, with at most one other noun such as a measure's nickname (“rentals”). “Unless
  on holidays”, “holidays and other days” or “the day before holidays” are therefore refused, as are the other side and
  a plan without the filter.
- **“Daily”, “per day” and “a day” in a table with one row per date** add nothing to a listing, a value per date, or a
  mean, median or extreme. Totals and counts over many days, “7 day” or moving figures, “the day on which” and tables
  with one row per month are not covered.
- **A month column** answers “which month” only beside a year column or within rows dated to one year, and never
  “average monthly”, which averages month totals.
- **A restated condition** that selects exactly the same rows (`yr = 0` for “in 2011”) is replaced by the question's own
  wording, which follow-ups then build on.
- **“Unrecorded” or “not recorded”** mean missing, and excluding them keeps the recorded rows. Where the file holds a
  label such as `unknown`, the word is read as that label.

A plan whose filters match no rows is refused unless the question's own conditions match none.

**Asking instead of refusing.** When only the column of a comparison is unnamed (“a final grade above 15” for `G3`), or a
figure is asked per something no column is called (“per occupation”) and AI planning is allowed, the checked plan is put
into a sentence and runs only after “yes”; its result says that the column was the AI's reading. The sentence covers
every parameter of the plan, otherwise no offer is made. Questions that deny or set rows aside (“not”, “without”,
“except”, “instead of”) get no offer.

Names and values are read by the matching engine above (`reading.py` finds them in the question). Ambiguous names offer
the candidates; records sharing a name are told apart by identifier and by the categories in which they differ. Column
names follow similar rules, and a column name containing digits is never corrected.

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

**Periods and failed requests.** “That year”, “the same month” or “that quarter” is replaced by the period the last
answered step covered before the question is read or an AI plan is checked, so “What were monthly rentals during that
year?” after “What about 2011?” means 2011 and is never widened to every year. When no single such period exists, or the
same question asks which year, it is declined and says what is missing. “Monthly”, “per month” and “by week” must be
grouped by that period (an interval of a date column, or a month column); a date filter alone does not satisfy them, and
“daily” after “average” only describes what is averaged. A measure documented as a count of events in the catalogue
(`language.totals`, for example Bike Sharing's rentals) is totalled per period, never averaged, unless an average is asked.
A request that depends on “this” or “them” after a message that got no answer and named the data is declined, naming that
message and the last answered result; saying “the previous result” makes the link explicit and the answer discloses it.
After an off-topic message (for example a request for code) the last answer remains the only possible meaning.

**Ambiguous measurements.** A superlative that names no measurement (“chunkiest penguin species”, “the strongest region”)
asks which one is meant instead of choosing. Words such as chunkiest only order the options (mass-like columns first); a
plain “yes” accepts a suggested first option, an option or its name can be chosen, and a measurement is never assumed
after repeated silence. Counts, a second grouping or a condition on the ranked column are left unanswered rather than
losing part of the question. An AI plan that picked a measurement the words do not name is offered as the first option
and is not run until confirmed.

**Catalogue wording.** `api/app/public_data/catalogue.json` entries may carry `language`: `rows` (nouns for a row, such as
“penguins”), `measures` (phrases naming a column, such as “bicycle rentals” for `cnt`, which never replaces a qualifier
such as “casual”) and `totals` (columns whose period figure is a total). Uploaded files have none, so nothing is assumed.

A word that points elsewhere is never ignored. “His”, “her” or “its” must lead to a particular record or to the leading
group of the question before it in the same message; “them” or “those” need something earlier to refer to. After a
message that got no answer, such words are not read as older context; a follow-up that does build on the earlier answer
says so and names the message it skipped.

A clarification can be answered by clicking an option or in words (“yes”, “the second one”, “the one in East”, “the
male one”, or just the identifier). An
unanswered question is repeated once; after that the first option is used and the assumption stated (never for a
choice of measurement, which is declined instead). Unsupported requests
(forecasts, causes, sending files, writing code) say so at once and, where possible, offer the closest
supported analysis.

One message may hold up to 4 steps (“which region sold most, and how is it split across products”), and a later step may
use a label found by an earlier one. Steps run in order under a 20-second budget.

## AI providers

Chat offers Groq and the configured Auto model (`GROQ_MODEL=openai/gpt-oss-120b`). A short notice offers **Allow Groq
assistance** or **Keep local only**, with what is sent folded underneath; once decided, it gives way to the status line,
which still offers consent if it was turned down. Questions first use the local planner and use Groq when the local
planner needs help. **Use local chat only** in Chat settings withdraws consent. Switching providers requires a new
consent, and public datasets are treated like uploads. API clients must send `allow_ai: true` to permit a planning
request. If the configured Groq model is withdrawn or rate limited, one other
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

Nothing is stored in the browser unless the visitor chooses **Save a copy on this device**. That stores the uploaded file
(for a public dataset only its catalogue id and version), column settings, cleaning steps with the file's checksum, global
filters and the descriptions of up to 30 saved results (at most 5 copies) in IndexedDB. API keys,
AI-written text, results, cleaned rows and conversation context are not stored. **Resume** uploads the file again, or opens
the same dataset version from the library, and `POST /api/sessions/{sid}/restore` repeats the cleaning and recomputes every
result; items that cannot be rebuilt are listed. A saved copy is treated as untrusted input: every step is validated again.
Copies can be deleted from the upload page or Reports. Anyone using the same browser profile can open them.

## Limits on the free tier

Defaults: 10 MB, 200,000 rows and 300 columns per upload, and a workbook may expand to at most 50 MB; 8 sessions within
a 240 MB data budget; 100 saved results, 2 MB each and 8 MB encoded per session. One upload is parsed at a time, and
before it is read the sessions idle longest are dropped until at most half the budget is held. Analyses run on 2 worker
threads with at most 24 queued (then `429 server_busy`), and NumPy uses one maths thread. Request bodies over twice the
upload limit (2 MB for other requests) are refused as they arrive, uploads are rate limited per client and in total, and
chat, provider calls and reports are rate limited. Production must use one API process. On a free server a large file
takes minutes to read, especially a large workbook; the page waits up to six minutes.

Cleaning holds the import and one working copy (counted separately against the session budget) and builds the next one
beside them. A change that would need more than the whole budget is refused (`413 too_large_to_clean`); otherwise idle
sessions are dropped first. One upload or cleaned table is built at a time, a session keeps at most 25 changes and 5
pending previews, and previews and changes are limited to 30 a minute per session (`CLEANING_RATE_PER_MIN`).

### Selected-column import

Choose **Select columns from CSV or TSV**, choose a delimiter, read the headings and select the columns for analysis.
The browser reads UTF-8 records in a cancellable worker and prepares a CSV extract within the server's upload limit.
Download the extract if you plan to replay the analysis. Upload sends the extract, then the server profiles and analyses
it with the same Pandas operations as a standard session. All source records with the declared width are retained.
Records with missing values in every selected column remain in the extract. The standard repeated-header audit is
unavailable on extracts because unselected columns can change that decision.

**What the worker reads.** UTF-8 text only (a byte order mark is fine). Windows-1252 and UTF-16 files are refused with a
specific message and are never decoded with replacement characters, unlike the standard importer, which falls back to
Windows-1252. Records may end in CRLF, LF or CR, in any mixture: the parser is given all three terminators explicitly
(`['\r\n', '\n', '\r']`), so the header's line ending never decides how later records end. Quoted fields keep their own
line breaks, doubled quotes and delimiters. Every record must have the header's number of fields. Extra *empty* fields
(a trailing delimiter) are ignored and the named fields keep their positions; a non-empty extra field, a record with
missing fields, a malformed quote, a NUL character, a record over 128 KiB and invalid UTF-8 are each refused with their own
message, a data-record number and, where known, a line or approximate byte position. Messages never contain cell values.
Blank lines are ignored, except in a one-column file where a blank line is an empty value. Nothing is skipped or repaired
silently. These differences from the standard importer are deliberate: it accepts Windows-1252, short rows and padded rows.

**Capacity.** A selection of *n* columns can hold at most the smaller of 1,000,000 records and 1,500,000 ÷ *n* cells'
worth of records: 1,000,000 for one column, 250,000 for six, 214,285 for seven. The panel shows this limit for the current
selection (a limit, not the file's size, which is unknown until it is scanned), the records read so far while scanning, a
searchable column list that keeps the selection, and a Stop action that is reported as a status, not an error. Refusals
are named: encoding, delimiter, null character, missing fields, extra fields, quoting, record size, source columns,
record limit, extract size, empty file, and (from the page) timeout.

| Capability | Standard upload | Selected columns |
| --- | --- | --- |
| Input | CSV, TSV, TXT, JSON, JSON Lines, XLSX | UTF-8 CSV, TSV or delimited TXT up to 512 MiB in the browser |
| Server upload | 10 MiB by default | Same limit for the extract |
| Records and columns | 200,000 records, 300 columns by default | Up to 1,000,000 records, 20 selected columns and 1,500,000 cells, whichever limit comes first |
| Profiling, rows, filters, statistics and charts | Server | Server, on all uploaded records of the selected columns |
| Cleaning, Chat and reports | Available within existing limits | Available within the same work and memory budgets |
| Reproducible workflow input | Original file or catalogue source | The selected-column CSV extract |

The browser prepares an extract for one selection at a time. It keeps source bytes out of persistent browser storage, and
the optional workspace copy stores only the extract. The extract must also fit the session memory budget. The worker
stops after three minutes or on Cancel. Parquet and browser-side query execution are outside this release.
Measurements and the DuckDB-Wasm comparison are in [VALIDATION](VALIDATION.md).

### Reproduce the analysis

Reports → **Export reproducible analysis** offers a standalone Python script, a Jupyter notebook, a JSON manifest and a ZIP
with all three, pinned dependencies and instructions. The workflow records the latest 100 completed Chat computations,
Visualise charts and confirmed cleaning actions, within 256 KB of retained history. It includes the current preparation
state and the source checksum. Every analysis uses the data version and filters that produced it, including versions from
before a rename, undo, redo or reset. Recomputing a result adds a new operation. The bounded workflow retains computations
from the session even after removing their saved results. Row browsing, generated report sections and AI narrative are
outside replay. The export records how many older entries were dropped.

Run the script with the matching input file as its argument, or open the notebook in a local Jupyter environment, set
`DATASET` and execute it. Use the dependency versions in the ZIP. A public dataset may use the exact archive member or the
listed archive. For a selected-column session use the downloaded extract. The workflow verifies input bytes before
computation. The bundled analytical code rebuilds tables and Plotly chart data offline. User-supplied filter and
cleaning values can appear as parameters.

## API

All routes are under `/api` and return errors as `{"error": {"code", "message"}}`. A filter that needs a choice returns
`needs_choice` with `choices: [{label, filters}]`. Library errors are `unknown_dataset`, `dataset_version`,
`dataset_unavailable`, `dataset_changed` and `dataset_too_large`.

| Route | Purpose |
| --- | --- |
| `GET /health` | Status, provider readiness and limits |
| `POST /sessions`, `GET`/`DELETE /sessions/{sid}` | Upload, restore the view (does not extend the idle timer), delete |
| `GET /library`, `POST /library/{id}/sessions` | List public datasets; open one (optional `{"version"}` for saved copies) |
| `POST /sessions/{sid}/roles`, `/filters` | Column roles and date formats; global filters |
| `GET /sessions/{sid}/rows`, `POST /rows/search` | Page through and search rows |
| `POST /sessions/{sid}/charts`, `/chat`, `/report` | Charts, questions, EDA report |
| `POST /sessions/{sid}/results/{rid}/recompute`, `DELETE …/results/{rid}` | Update or remove a saved result |
| `POST /sessions/{sid}/restore` | Rebuild a saved workspace on a fresh upload |
| `GET /sessions/{sid}/cleaning` | Suggested fixes for the working data |
| `POST /sessions/{sid}/transforms/preview`, `/apply` | Preview `{steps}`; apply `{preview_id, acknowledge}` |
| `POST /sessions/{sid}/transforms/undo`, `/redo`, `/reset` | `{data_version}`; reset also needs `confirm` |
| `GET /sessions/{sid}/export/{report.html,results.json,bundle.zip,cleaned.csv,history.json}` | Session export, cleaned data and steps |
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

Opening every public dataset from its real source (needs a network connection):

```powershell
api/.venv/Scripts/python api/tests/live_library_smoke.py
```

```powershell
npm.cmd --prefix web run build
```

`api/tests/datasets.py` builds synthetic tables (students, sales, sensors, flowers and others); expected answers are
computed with pandas, independently of the application. `benchmark.py`, `holdout.py`, `holdout2.py` and `devset.py` are
question sets that have all been inspected during development, so they measure regressions, not generalisation.
`measure_memory.py` times a session, including cleaning, on files near the limits and `measure_large.py` the options for a
much larger table. Three opt-in scripts call Groq with synthetic data using the key in `api/.env`: `live_groq_smoke.py`,
`live_groq_cleaning.py` and `live_groq_benchmark.py` (compares models). Results are recorded in
[VALIDATION.md](VALIDATION.md).
