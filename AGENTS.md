# Guide for agents and contributors

Read this before changing anything. Then read `docs/HANDOFF.md` (state) and `docs/PROGRESS.md` (log).

## Non-negotiable rules

1. **Never execute the research notebooks or retrain models.** Use only the completed saved export
   `v7-20261130T171533Z` under `EDA_v7_outputs/EDA_v7_outputs` via `scripts/build_site_data.py`.
2. **Only publish files classified `public_candidate_catalogue`, `public_candidate_reference`
   or `aggregate_review`.** The gate uses the explicit, hash-pinned
   `scripts/v7_publication_manifest.json`. Exclude review-only records, exact coordinates, individual
   scores, model binaries, third-party codebook PDFs and unclassified sources.
3. **Do not invent data or conclusions.** Rebuild analytical figures from eligible numerical outputs.
   Missing numerical data or approval is a release blocker. Preserve the published defaults and label
   changed views with the “Exploring — differs from published view” badge.
4. **Keep report wording.** Chapter text in `web/src/content/` is transcribed from the PDF. Only
   presentation changes are allowed (sections, collapsible "Practical example" boxes, links). When the
   data and the prose differ, keep the prose and add a visible note.
5. **Preserve the distinction**: retrospective severity classification of reported crashes ≠
   predicting crash occurrence; counts ≠ risk; associations ≠ causes; models are
   `NOT_APPROVED_FOR_PRODUCTION`. No live scoring/prediction endpoint may be added without explicit
   authorisation.
6. **EDAgent is separate.** It only analyses the user's uploaded file. It must not load the crash
   data, run model-generated code, or invent statistics; chat answers must stay grounded
   (`api/app/narrate.py: grounded`).
7. **Secrets**: never commit keys; the server key lives only in backend env vars; BYOK keys are
   per-request, never stored or logged.
8. Commit coherent milestones with clear messages and update `docs/PROGRESS.md` + `docs/HANDOFF.md`.

## Where things are

- Figures and tables: `web/src/research/figures.tsx` and `web/src/content/ResearchChapter.tsx`.
- Final PDF wording, captions and tables: `web/src/content/report-v7.json`, transcribed against
  the final PDF with `scripts/transcribe_report.py`.
- Shared UI: `web/src/components/`. `FigureFrame` handles captions and view status. Supporting
  datasets are listed on Resources.
- Report reader: `web/src/pages/Report.tsx` (pdf.js; book + scroll modes).
- EDAgent UI: `web/src/edagent/`; API: `api/app/` (`main.py` routes, `ingest.py`, `profile.py`,
  `charts.py`, `operations.py`, `chat.py`, `report.py`, `sessions.py`).

## Checks before committing

```powershell
python scripts/verify_site_data.py
api/.venv/Scripts/python -m pytest api/tests -q
cd web; npm run build
```

Add a check to `verify_site_data.py` whenever you add a figure that reproduces a printed number.
