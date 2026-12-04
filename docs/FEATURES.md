# Feature checklist

Legend: ✅ implemented and verified · ⚠️ implemented with a stated limitation · ⛔ not implemented (by decision or blocked)

## Research website

| Feature | Status | Notes |
| --- | --- | --- |
| Overview, six chapters and Appendices A–H | ✅ | Final PDF order, wording and report numbering |
| 25 analytical figures and 46 tables | ✅ | Saved v7 figure data and the final PDF’s tables, including fixed-grid maps and Appendix F curves |
| Figure hover and zoom | ✅ | Precise values and available denominators, exploration badge and Report view reset |
| Final PDF, reader and download | ✅ | Exact 68-page PDF, Book and Scroll, section jumps and internal links |
| Supporting datasets | ✅ | Resources reads the generated access and checksum manifest |
| Exact notebook download | ⛔ | Saved cell 8 contains individual crash records and crash IDs |
| Live scoring | ⛔ | Workflows remain `NOT_APPROVED_FOR_PRODUCTION` |

## EDAgent

| Feature | Status | Notes |
| --- | --- | --- |
| Import CSV, TSV/TXT, JSON, JSON Lines, XLSX with declared limits | ✅ | 10 MB / 200k rows / 300 columns; URL import not supported |
| Overview and quality checks | ✅ | Structural import audit, analytical roles with reasons, role and date-format overrides |
| Rows: preview, full-upload lookup and search | ✅ | Exact and token matching; identifiers are never spelling-corrected |
| Global filters shared by Rows, Visualise, Chat and reports | ✅ | Active filters and rows in view shown; earlier results marked outdated with Recompute |
| Charts: bar (grouped/stacked/percent), pie, donut, histogram, line, scatter with trend line, box, violin, ECDF, heatmap, missing values | ✅ | Explicit bin width, bin count or edges; sampling and thinning disclosed |
| Chat: local planner, conversation memory, clarifications, up to 4 steps | ⚠️ | Works without AI for recognised wording; unfamiliar wording is declined or sent to AI planning with consent (measured in VALIDATION) |
| AI planning and interpretation (Groq by default) | ✅ | Opt-in; names masked; plans validated; interpretation withheld if it states unsupported numbers or causes. Groq tested live on synthetic data; other providers only with mocks |
| Automatic exploratory analysis | ✅ | Ranked findings with method, population, effect size and caveats; bounded |
| EDA report (quick/detailed, optional objective) | ✅ | Self-contained HTML with static charts; PDF through the browser's print dialog |
| Session export: HTML, JSON, ZIP with CSV tables | ✅ | Spreadsheet formula injection escaped; interactive charts in the HTML need a connection |
| State across tabs; optional saved copy in the browser | ✅ | IndexedDB only on request; results recomputed on resume; keys never stored |
| Loading, error, empty, rate-limit, busy and expired-session states | ✅ | |
| Accounts, server-side durable sessions, database | ⛔ | Not needed by implemented features (see ARCHITECTURE) |
| Forecasting, causal inference, model training, arbitrary code or SQL | ⛔ | Declined by design, with the closest supported analysis offered |
| Files beyond the limits (for example the 248,810 × 191 research extract) | ⛔ | Exceeds the free-tier memory budget |
