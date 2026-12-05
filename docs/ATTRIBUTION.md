# Attribution and reuse

## EDAgent reference repository

Source: <https://github.com/ExploratoryDataAnalysis/EDAgent> (same organization), read from a
temporary clone; the source repository was not modified. No LICENSE file was found in that repository,
so no licence notice could be carried over; reuse is limited to adapted designs and small patterns within
the same organization's project. If a licence is later added there, record it here.

Adapted (rewritten, not copied verbatim):

- Chat architecture with server-side computation and planner rules
  (data-not-instructions, clarify/decline, follow-up reuse) — from `backend/app/services/ai/prompts.py`
  and `grounding.py`. EDAgent now renders findings directly from structured results.
- Provider error categories (auth / rate limit / timeout / unavailable) — from `services/ai/llm.py`;
  here implemented with the official `anthropic` SDK exception classes and HTTP status mapping for Gemini and Grok.
- Supported-format ideas (delimiter sniffing, zip-bomb guard for XLSX, formula-injection-safe CSV) —
  from `services/ingestion/` and `services/export/`.

Not reused: accounts/JWT, database/Alembic, job runner, road-safety pages, the 27-operation engine,
the existing chart page UI (replaced by a validated chart builder).

## Third-party software (via npm / pip)

React, React Router, Vite, Tailwind CSS (MIT); Plotly.js (MIT); pdf.js (Apache-2.0); lucide-react (ISC);
FastAPI, Starlette, Uvicorn, pandas, NumPy, openpyxl (BSD/MIT-style); anthropic Python SDK (MIT).
Fonts: Source Sans 3, Source Serif 4, JetBrains Mono via Google Fonts (OFL).

## EDAgent public dataset library

Licences were checked on each publisher's page on 2026-12-05. Full citations are in
`api/app/public_data/catalogue.json` and appear in the interface, reports and exports.

| Dataset | Source | Licence |
| --- | --- | --- |
| Palmer Penguins | Horst, Hill and Gorman, palmerpenguins (data from Palmer Station LTER) | CC0 1.0 |
| Iris, Wine Recognition, Student Performance, Wine Quality, Bike Sharing | UCI Machine Learning Repository | CC BY 4.0 |
| Assessment demo | Synthetic records written for EDAgent | CC0 1.0 |

Penguins and Iris are bundled byte for byte. The UCI files are fetched from UCI when chosen; the manifest holds three
sample rows of each for the preview.

## Data

WPRDC *Allegheny County Crash Data* (publisher metadata snapshot lists Creative Commons CCZero).
PennDOT codebooks are linked at their publishers, not redistributed.
