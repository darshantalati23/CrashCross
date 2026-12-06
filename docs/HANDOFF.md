# Handoff — EDAgent Phase 5B, 2026-12-06

`fix/edagent-production-audit-resolution` is for owner review (not merged or deployed). It resolves the six findings of
the independent production audit (`CrashCross_EDAgent_Production_Audit.md`): mixed-line-ending CSV import (D01),
BYOK (D02, already fixed in Render; repository was correct), local and assisted Chat phrasing and monthly follow-ups
(D03), ambiguous measurements (D04), selected-column diagnostics and a searchable column list (D05) and the 2024 coverage
wording (D06), and closes verification gaps. Results, limits and what was not verified (Groq live, Jupyter kernel,
Linux resource limits) are in [Validation](VALIDATION.md#phase-5b-independent-production-audit-resolution-2026-12-06);
post-merge checks are in [Deployment](DEPLOYMENT.md#after-merging-edagent-phase-5b-audit-resolution).

## Earlier handoff: Phase 5


The `feature/edagent-large-data-and-reproducibility` branch is for owner review. It fixes the recorded silent Chat
errors, adds selected-column import for wide UTF-8 datasets and exports executable workflows that preserve the
data versions and filters used by earlier operations. The browser projects the file locally, then the API uses its
existing analysis engine. Exports replay the pinned source or the saved extract without a provider. See
[EDAgent](EDAGENT.md), [Validation](VALIDATION.md) and [Deployment](DEPLOYMENT.md#edagent-phase-5-rollout).

Post-merge, verify Render's live `ALLOW_BYOK` setting is false. The latest production smoke found it enabled even
though the blueprint sets it to false. The Phase 5 branch has no hosted resource measurements.

## Earlier handoff: Phase 4B

## Current state

Phase 4 is in `main` (`3afc300`). `feature/edagent-plan-checker-accuracy` is for project-owner review; it is not merged
or deployed and needs no new settings. It accepts more correct AI plans, asks before using a column the words do not
name, and fixes several local misreadings. Open: accuracy with AI is still low for follow-ups and complex questions, and
known silent errors remain (a follow-up dropping an earlier year, a vague word mapped to the wrong column, two local
misreadings). See [VALIDATION](VALIDATION.md).

## Earlier handoff: Phase 4

Phases 1 to 3B are in `main` (`4da90c8`). Phase 4 is on `feature/edagent-intelligent-data-cleaning` for project-owner
review; it is not merged or deployed. It fixes grouping by numbers (“average X by Y”), asks before applying a lone
spelling correction, keeps the full EDAgent heading with a dataset open, and adds the Quality & Clean workspace:
previewed, confirmed and reversible cleaning (by hand, from suggestions or from Chat), cleaned CSV and step exports and
saved copies that repeat the changes. See [EDAgent](EDAGENT.md), [VALIDATION](VALIDATION.md) for results and
[DEPLOYMENT](DEPLOYMENT.md) for the checks after merging.

Open limits: local chat declines much free phrasing without AI (see the Phase 4 evaluation); nothing from Phase 4 has
run on Render, Vercel or Linux; Excel and notebook export are not provided.

## Earlier handoff: Phase 3B

Phases 1 to 3 are in `main` (`efd6c3c`). Phase 3B is on `feature/edagent-smart-search-and-dataset-library` for
project-owner review; it is not merged or deployed. It unifies text matching (Rows offers Matches, Contains and Starts
with; filters never change a population without disclosure or a choice), turns Chat into a compact workspace with
settings behind one button, and adds a library of seven small public datasets. See [EDAgent](EDAGENT.md) for behaviour,
limits and how to add a dataset, and [VALIDATION](VALIDATION.md) for results.

After merging: the existing Render and Vercel setup needs no new settings. Check `/api/health`, open one bundled and one
fetched public dataset on the deployed site (the API fetches from `archive.ics.uci.edu`), and try Chat on a phone. API
clients that sent `match: "smart"` keep working; filter requests may now answer `422 needs_choice`.

The two limits recorded then (no independent chat estimate; “average X by Y” read as two averages) are addressed in
Phase 4.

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

EDAgent’s benchmark and tests use synthetic datasets (the public library's three bundled files aside). The Windows notebook checksum mismatch predates the upgrade;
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
