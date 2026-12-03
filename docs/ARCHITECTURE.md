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
                                       └── optional HTTPS call to Anthropic / Gemini / xAI Grok (chat)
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
| AI | Anthropic SDK, Gemini, Groq and xAI behind `api/app/providers.py` | Optional planning with the user's consent. Server keys stay in the API process |
| Query execution | Stable analytical roles, bounded operations and full-table entity resolution | Descriptive findings come directly from typed evidence, including missingness, ties and reference denominators |
| Local analyses | Rows and the supported chat questions use the same deterministic functions | Entity lookups, summaries, charts and other recognized prompts remain usable without a provider |

## Frontend structure

- `src/main.tsx` — routes (lazy-loaded chapters, report, resources, EDAgent).
- `src/components/Layout.tsx` — header, research tabs + separated EDAgent tab, mobile menu, hash scrolling.
- `src/content/ResearchChapter.tsx` renders chapters 1–6 and Appendices A–H using the final PDF transcription.
- `src/components/FigureFrame.tsx` displays the report caption and view badge, with a reset after zoom.
- `src/components/Plot.tsx` provides the lazy, responsive Plotly wrapper.
- `src/lib/data.ts` loads classified CSV/JSON data and keeps missing values as null.

## Backend structure (`api/app`)

`main.py` routes and error shape (`{"error": {"code", "message"}}`) · `ingest.py` parsing + limits ·
`profile.py` analytical roles and quality checks · `entities.py` local search · `statistics.py` shared
aggregation conventions · `charts.py` chart evidence · `operations.py` validated calculations and cohort filters ·
`intent.py` local plans and follow-ups · `chat.py` optional provider planning and computed findings ·
`report.py` HTML/JSON/ZIP exports · `sessions.py` retention and analytical state ·
`config.py` env settings · `util.py` JSON cleaning, rate limiter.

## Data flow for a research figure

Final Figure 3.11 uses `figure_data/fig_3_7_data.csv` from the saved v7 run. The build verifies the
access class and source hash before copying the values. `ReportFigure` uses the file for
categories, Wilson intervals and denominators. The final PDF supplies the figure number and caption.
