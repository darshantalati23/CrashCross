# Handoff — EDAgent intelligence upgrade, 2026-12-04

## Current state

The EDAgent upgrade is on `feature/edagent-intelligence-and-analysis-upgrade`, for review by pull request into `main`.
It is not merged or deployed. It changes only EDAgent (`api/`, `web/src/edagent/`, their tests, dependencies of the
deployment settings and these documents); research pages, data and notebooks are untouched. See [EDAgent](EDAGENT.md)
for behaviour and limits and [VALIDATION](VALIDATION.md) for what was measured.

Next steps:

1. Review and merge the pull request.
2. Deploy the API first, then the web app, following “After merging the EDAgent upgrade” in
   [DEPLOYMENT](DEPLOYMENT.md). Set `GROQ_API_KEY` only in the Render dashboard.
3. Measure upload time and memory on the Render free instance; local figures are from Windows.
4. Treat local chat accuracy on unfamiliar wording as unproven: first runs of two independent question sets scored
   about 72–73%. Write a new unseen set before claiming more, and keep AI planning available for the rest.

CrashCross uses the final 68-page report for the Overview, six chapters, Appendices A–H, 25 figure
captions and 46 tables. All 25 analytical figures have interactive Plotly renderings. The fixed-grid
maps show counts for candidate coordinates and preserve the report’s two cohorts and denominators.
Appendix F has interactive PR and ROC curves. The published default is restored through each
figure’s Report view button after zoom.

The download in Resources and Report is a byte copy of the root final PDF, and Resources provides the
byte-identical executed submission notebook (`EDA_IT462_Submission_IPYNB.ipynb`). The reader keeps Book and
Scroll modes, reports both physical and printed page numbers, and corrects three contents
destinations without modifying the downloadable PDF. Resources lists 98 supporting aggregate files
from the generated site manifest (100 published files total including the PDF and notebook).

The Overview hero includes a desktop-only (`>= 1280px`, fine-pointer, reduced-motion-safe) animated
cartographic SVG (`HeroArt.tsx`) combining topographic contours, road corridors with moving nodes, and
intersection ripples in the CrashCross palette.

EDAgent’s benchmark and tests use synthetic datasets. The Windows notebook checksum mismatch predates the upgrade;
the two notebook paths resolve to the same Git blob. No research files were rebuilt.

## Release status

`EDA_IT462_Submission_IPYNB.ipynb` (SHA-256
`7b00c6442016700b288364e1ec5309f3eb85bcaaa73ca25eb591db8728b7df6e`) was authorized for public release
by the project owner as `public_candidate_reference` (sourced from the public WPRDC Allegheny County
Crash Data release) and published to `web/public/data/resources/EDA_IT462_Submission_IPYNB.ipynb`.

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
