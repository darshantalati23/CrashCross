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
| Sessions | In-memory, token per upload, 60-min idle TTL, LRU cap, cleared on restart | Simple and honest for a single small instance (Render free has 512 MB RAM and an ephemeral disk) |
| AI | Anthropic (official SDK), Gemini and Grok (REST via httpx) behind `api/app/providers.py`; server keys per provider; BYOK optional (off) | Key never reaches the browser; grounding enforced server-side |
| Query execution | Validated filters scan the full uploaded DataFrame before calculation, sorting or pagination; exact lookups use server-written answers | Prevents top-N summaries from being mistaken for whole-dataset searches; no generated code or sandbox |
| No-AI lookup | Existing Rows endpoint and tab accept literal column/value search, independent of AI keys | Search remains usable if provider quota is exhausted; no added database or retrieval bill |

## Frontend structure

- `src/main.tsx` — routes (lazy-loaded chapters, report, resources, EDAgent).
- `src/components/Layout.tsx` — header, research tabs + separated EDAgent tab, mobile menu, hash scrolling.
- `src/content/ResearchChapter.tsx` renders chapters 1–6 and Appendices A–H using the final PDF transcription.
- `src/components/FigureFrame.tsx` displays the report caption and view badge, with a reset after zoom.
- `src/components/Plot.tsx` provides the lazy, responsive Plotly wrapper.
- `src/lib/data.ts` loads classified CSV/JSON data and keeps missing values as null.

## Backend structure (`api/app`)

`main.py` routes and error shape (`{"error": {"code", "message"}}`) · `ingest.py` parsing + limits ·
`profile.py` overview/quality · `charts.py` chart validation + server-side aggregation → Plotly figure
+ table · `operations.py` approved operations and full-table filters/lookups · `chat.py` planner → validated
filter/execute (worker thread) → exact server summary for lookups/partial tables, otherwise optional AI explanation
and numeric consistency check · `report.py` HTML/JSON/ZIP exports · `sessions.py` store/TTL ·
`config.py` env settings · `util.py` JSON cleaning, rate limiter.

## Data flow for a research figure

Final Figure 3.11 uses `figure_data/fig_3_7_data.csv` from the saved v7 run. The build verifies the
access class and source hash before copying the values. `ReportFigure` uses the file for
categories, Wilson intervals and denominators. The final PDF supplies the figure number and caption.
