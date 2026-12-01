# Handoff — v7 submission migration, 2026-12-01

## Current state

CrashCross uses the final 68-page report for the Overview, six chapters, Appendices A–H, 25 figure
captions and 46 tables. All 25 analytical figures have interactive Plotly renderings. The fixed-grid
maps show counts for candidate coordinates and preserve the report’s two cohorts and denominators.
Appendix F has interactive PR and ROC curves. The published default is restored through each
figure’s Report view button after zoom.

The download in Resources and Report is a byte copy of the root final PDF. The reader keeps Book and
Scroll modes, reports both physical and printed page numbers, and corrects three contents
destinations without modifying the downloadable PDF. Resources lists 98 supporting aggregate files
from the generated site manifest.

EDAgent and its API remain on the existing routes. The synthetic upload through the local Vite API
proxy profiled 3 rows and 1 missing value, filtered to 2 rows and produced a chart total of 10.
The browser’s file picker could not be driven through the available automation. Grounded lookups
were exercised by the API tests using the test planner. No live AI provider was configured locally.

## Release blocker

The exact EDA_IT462_Submission_IPYNB.ipynb displays individual crash records and crash reference
numbers in cell 8. The publication gate excludes it as internal_review_only. Its root SHA-256 is
7b00c6442016700b288364e1ec5309f3eb85bcaaa73ca25eb591db8728b7df6e.
An author-supplied submission notebook that is eligible for public release is needed to satisfy the
download requirement. The migration is local and should stay off the deployment branch until this
blocker is resolved.

The exact report SHA-256 is
368f9867b90ed6ef428fc5a76b5ddf67a4c569458efd866d5b7a9685d0d4755b.
The original, public bundle and browser download matched.

## Reproduce

1. Leave the saved export in EDA_v7_outputs/EDA_v7_outputs and the final submission files at the root.
2. Run python scripts/build_site_data.py to regenerate the classified bundle. Use
   scripts/v7_publication_manifest.json and docs/DATA_MAPPING.md to trace source hashes and files.
3. Run python scripts/verify_site_data.py, the API tests and npm run build in web.
4. To regenerate the report transcription, run scripts/transcribe_report.py with PyMuPDF and
   latex2mathml installed and the matching TeX and final PDF in the repository root. The transcription
   checks headings and numbered captions against the PDF and emits native MathML.
5. The existing Render/Vercel configuration is documented in docs/DEPLOYMENT.md. The v7 candidate
   was checked locally against the live site’s navigation baseline.

The saved run and root submission sources are local inputs. Only the gated web/public/data bundle
is tracked. PR/ROC thresholds, queue cutoffs and reliability bin edges are excluded. The notebook
and models were never run. The research workflows remain NOT_APPROVED_FOR_PRODUCTION.
