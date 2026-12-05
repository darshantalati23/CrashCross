# Architecture

## Summary

```
            ┌──────────────────────── static site (Vercel / any CDN) ───────────────────────┐
 browser ──►│ React SPA (web/dist)                                                           │
            │  research pages ──fetch──► /data/*.csv|json|pdf  (web/public/data, static) │
            │  EDAgent tab ─────fetch──► VITE_EDAGENT_API_URL/api/* ──┐                      │
            └─────────────────────────────────────────────────────────┼──────────────────────┘
                                                                      ▼
                                     FastAPI (Render web service, api/) — in-memory sessions
                                       └── optional HTTPS call to Groq (default) / Anthropic / Gemini / xAI (chat)
```

## Decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Research results | Static files served with the site | Fixed, verified results; no server needed; fast and cheap; the site works when the API sleeps |
| Data source | One explicitly identified export run (`v7-20261130T171533Z`), verified at build time | Requirement: never mix runs; Completion and source hashes are checked |
| Publication filter | Manifest `access` classes | The repository records explicit, hash-pinned v7 access classes |
| Frontend | React 18, Vite, TypeScript, Tailwind, Plotly (cartesian bundle), pdf.js | Same stack family as the existing EDAgent frontend; Plotly provides precise hover and zoom |
| Charts | Rebuilt client-side from exported CSV/JSON | Exact hover values and denominators, with source downloads on Resources |
| Report viewer | pdf.js canvas + text layer; custom CSS 3D page-turn | Selectable text, page navigation, zoom, fullscreen; no extra page-flip dependency; graceful fallbacks |
| Backend | FastAPI, only for EDAgent | Uploads, aggregation, AI calls and exports need server code; research does not |
| Storage | **None** (no DB, no accounts, no durable uploads) | Not required by any implemented feature; avoids personal-data retention and free-tier DB expiry |
| Sessions | In-memory upload and result budgets, 60-minute idle TTL and LRU eviction | Passive status reads preserve the idle timer. Restarts clear all sessions |
| AI | Groq by default (free tier); Anthropic, Gemini and xAI behind `api/app/providers.py` | Optional planning with the user's consent. Server keys stay in the API process |
| Query execution | Stable analytical roles, bounded operations and full-table entity resolution | Descriptive findings come directly from typed evidence, including missingness, ties and reference denominators |
| Local analyses | Rows, charts, chat questions, automatic analysis and reports use the same deterministic functions | They work without a provider and spend no quota |
| Statistics and reports | A few tests in NumPy; reports as self-contained HTML with server-drawn SVG, printed to PDF by the browser | No SciPy, headless browser or paid PDF service on a 512 MB instance |
| Saved work | Optional IndexedDB copy of the file (or a public dataset's id and version) and result descriptions; the server recomputes on resume | Survives free-tier restarts without a database or stored results |
| Public datasets | One manifest; three tiny files bundled, four fetched from UCI when chosen, each pinned by SHA-256 | Useful without a download, with about 20 KB in Git, no new service and no persistent cache |

## Frontend structure

- `src/main.tsx` — routes (lazy-loaded chapters, report, resources, EDAgent).
- `src/components/Layout.tsx` — header, research tabs + separated EDAgent tab, mobile menu, hash scrolling.
- `src/content/ResearchChapter.tsx` renders chapters 1–6 and Appendices A–H using the final PDF transcription.
- `src/components/FigureFrame.tsx` displays the report caption and view badge, with a reset after zoom.
- `src/components/Plot.tsx` provides the lazy, responsive Plotly wrapper.
- `src/lib/data.ts` loads classified CSV/JSON data and keeps missing values as null.

## Backend structure (`api/app`)

`main.py` routes and error shape (`{"error": {"code", "message"}}`) · `library.py` and `public_data/` the public dataset
catalogue and loader · `ingest.py` parsing + limits ·
`profile.py` analytical roles and quality checks · `filters.py` and `scope.py` filtering and global filters ·
`entities.py` name, value and column resolution · `reading.py` the slots in a question · `conditions.py` which rows it
speaks of · `intent.py` local table plans and follow-ups, with `intent_charts.py`, `intent_compare.py` and the shared
`intent_slots.py` · `verify.py` the check every AI-written plan must pass · `grounding.py` the check on AI
interpretations · `memory.py` conversation state and clarifications · `plans.py` bounded multi-step plans ·
`operations.py` validated calculations · `transforms.py` the cleaning operations ·
`cleaning.py` previews, history and the working data · `cleaning_intent.py` cleaning asked for in Chat ·
`recommendations.py` suggested fixes · `statistics.py` aggregation conventions · `inference.py` tests and effect
sizes · `eda.py` automatic findings · `bins.py` value bands · `charts.py` chart evidence · `chat.py` optional provider
planning · `privacy.py` what a provider may see · `narrate.py` computed wording and checked AI interpretation ·
`eda_report.py`, `report.py` and `svg.py` reports and exports · `sessions.py` retention · `config.py` env settings ·
`util.py` JSON cleaning, bounded workers, rate limiter.

A question flows `reading` → `intent` (or, with consent, `privacy` → provider → `verify`) → `plans` →
`operations` / `charts` / `eda` → `narrate`. The model never computes or states a number that is shown as a finding.

## Data flow for a research figure

Final Figure 3.11 uses `figure_data/fig_3_7_data.csv` from the saved v7 run. The build verifies the
access class and source hash before copying the values. `ReportFigure` uses the file for
categories, Wilson intervals and denominators. The final PDF supplies the figure number and caption.
