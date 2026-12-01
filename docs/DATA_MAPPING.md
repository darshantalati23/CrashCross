# v7 research data mapping

The final 68-page PDF governs wording and numbering. The saved run v7-20261130T171533Z governs
plotted values. The saved report crosswalk uses earlier labels for some items, including Table 5.1
for the nine workflows. The final PDF renumbers that comparison as Table 5.2.

## Publication

The saved run has no per-file access list. The explicit repository classification is in
scripts/v7_publication_manifest.json. The gate checks the run completion marker and pins the run
manifest, crosswalk and catalogues by SHA-256. The generated web/public/data/site_manifest.json lists
the exact public files and hashes. PR/ROC curves, review queues and reliability bins expose selected
aggregate columns. Score cutoffs and bin edges are excluded.

The 0.01° grids contain aggregate counts and grid geometry for candidate coordinates among supplied
Allegheny County crash records. County membership was not independently polygon-verified. The 0.001°
rounded grids, record-level review files, models, third-party codebook PDFs and notebook figure renders
are excluded. The final PDF and executed submission notebook (`EDA_IT462_Submission_IPYNB.ipynb`, built
from public WPRDC crash records) are published as byte copies.

## Figures

| Final PDF | Saved v7 input |
| --- | --- |
| 2.1, 2.2 | fig_2_1_data.csv, fig_2_2_data.csv |
| 2.3, 2.4 | fig_n01_data.csv, fig_n02[a–d]_data.csv |
| 3.1, 3.2, 3.3 | fig_3_1[a–b]_data.csv, fig_3_2[a–d]_data.csv, tab_b_1_annual_severity.csv |
| 3.4, 3.5 | fig_n03[a–d]_data.csv, fig_n04_data.csv |
| 3.6, 3.7, 3.8 | fig_3_4_data.csv, fig_3_5_data.csv, fig_n05[a–b]_data.csv |
| 3.9, 3.10, 3.11 | fig_n06[a–b]_data.csv, fig_3_6_data.csv, fig_3_7_data.csv |
| 3.12, 3.13 | tab_outcome_coverage_by_collision.csv, fig_n08_data.csv and the same coverage table |
| 3.14, 3.15 | fig_3_8_data.csv, fig_n09_data.csv |
| 4.1, 4.2 | fig_4_1_grid.csv, fig_4_2_grid.csv, grid_metadata.json |
| 5.1, 5.2 | fig_5_1_data.csv with tab_f_1_review_queues.csv, fig_n11_reliability.csv |
| F.1, F.2 | fig_n10_pr_curves.csv, fig_n12_roc_curves.csv |

The 46 report tables preserve the PDF labels and rounding. Resources provides full-precision
supporting exports.
