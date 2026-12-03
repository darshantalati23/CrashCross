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
| Overview and quality checks | ✅ | Structural import audit, stable analytical roles and compatible overrides |
| Paginated row preview | ✅ | |
| Full-upload row lookup and search | ✅ | Exact and token matching across Rows and chat, with explicit spelling suggestions and duplicate records retained |
| Configurable charts (bar, histogram, line, scatter, box, correlation) with validation | ✅ | Server-side aggregation over all rows |
| Computed chat answers and entity-to-cohort comparisons | ✅ | Validated operations, tie-aware ranks, percentiles, missing-data counts and session follow-ups |
| Local chat when AI is unavailable | ✅ | Adaptive prompts and supported questions work independently of providers |
| Server-managed or per-request provider keys | ✅ | Opt-in AI planning, cached server model checks and explicit provider selection. Groq verified locally on synthetic data |
| Exports: HTML report, results JSON, ZIP with CSV tables | ✅ | HTML report loads Plotly from CDN for interactive charts; tables always included |
| Loading, error, empty, rate-limit, expired-session states | ✅ | |
| Accounts, saved/durable sessions, database | ⛔ | Not needed by implemented features (see ARCHITECTURE) |
