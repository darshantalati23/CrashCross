"""Verify the committed v7 website bundle and representative final-report values."""
from __future__ import annotations

import csv
import math
import re
from collections import Counter, defaultdict

from build_site_data import ACCESS_MANIFEST, EXPORT, OUT, PUBLIC_COLUMNS, PUBLISHABLE, ROOT, RUN_ID, load_json, sha256

passed = 0
failures: list[str] = []


def check(label, actual, expected=True):
    global passed
    if actual == expected:
        passed += 1
    else:
        failures.append(f"{label}: expected {expected!r}, got {actual!r}")


def rows(name):
    with (OUT / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def file(folder, name):
    return rows(f"{folder}/{name}.csv")


def one(records, **keys):
    matches = [row for row in records if all(row[key] == str(value) for key, value in keys.items())]
    if len(matches) != 1:
        raise ValueError(f"Expected one record for {keys}, got {len(matches)}")
    return matches[0]


def total(records, key):
    return sum(int(row[key]) for row in records)


def values(row, **expected):
    for key, value in expected.items():
        actual = row[key]
        if isinstance(value, float):
            places = len(str(value).split(".")[-1])
            actual = round(float(actual), places)
        elif isinstance(value, int):
            actual = int(actual)
        check(key, actual, value)


def verify_bundle():
    policy = load_json(ACCESS_MANIFEST)
    manifest = load_json(OUT / "site_manifest.json")
    permitted = {entry["path"]: entry for entry in policy["files"] if entry.get("access") in PUBLISHABLE}
    published = manifest["published_files"]
    check("run identifier", manifest["run_id"], RUN_ID)
    check("scientific approval status", manifest["review_status"], "NOT_APPROVED_FOR_PRODUCTION")
    check("no duplicate public paths", len({entry["path"] for entry in published}), len(published))
    check("publication manifest matches access manifest", set(permitted), {entry["path"] for entry in published})
    check("web directory has exactly the admitted files", {p.relative_to(OUT).as_posix() for p in OUT.rglob("*") if p.is_file()},
          set(permitted) | {"site_manifest.json"})
    for entry in published:
        name = entry["path"]
        target = OUT / name
        classification = permitted[name]
        check(f"{name} access", entry["access"], classification["access"])
        check(f"{name} classified source hash", entry["source_sha256"], classification["sha256"])
        check(f"{name} published hash", sha256(target), entry["published_sha256"])
        check(f"{name} published size", target.stat().st_size, entry["bytes"])
        if target.name in PUBLIC_COLUMNS:
            check(f"{name} excludes private score columns", tuple(rows(name)[0]), PUBLIC_COLUMNS[target.name])
            source = EXPORT / classification["source"]
            if source.is_file():
                with source.open(encoding="utf-8", newline="") as stream:
                    expected = [{col: row[col] for col in PUBLIC_COLUMNS[target.name]} for row in csv.DictReader(stream)]
                check(f"{name} preserves every public source value", rows(name) == expected)
        else:
            check(f"{name} byte-identical source", entry["source_sha256"], entry["published_sha256"])
    pdf_name = "Final_B8_Submission.pdf"
    if (ROOT / pdf_name).exists():
        check("exact final PDF versus root original", sha256(OUT / "resources" / pdf_name), sha256(ROOT / pdf_name))
    notebook_name = "EDA_IT462_Submission_IPYNB.ipynb"
    notebook = next(entry for entry in policy["files"] if entry["source"] == notebook_name)
    check("exact notebook approved for publication", notebook["access"], "public_candidate_reference")
    if (ROOT / notebook_name).exists():
        check("exact notebook versus root original", sha256(OUT / "resources" / notebook_name), sha256(ROOT / notebook_name))


def verify_report_structure():
    report = load_json(ROOT / "web/src/content/report-v7.json")
    source = (ROOT / "web/src/research/figures.tsx").read_text(encoding="utf-8")
    definitions = re.findall(r"define\('([^']+)'", source)
    figures = [b for c in report["chapters"].values() for b in c["blocks"] if b["kind"] == "figure"]
    tables = [b for c in report["chapters"].values() for b in c["blocks"] if b["kind"] == "table"]
    check("six chapters and eight ordered appendices", list(report["chapters"]), list("123456ABCDEFGH"))
    check("25 final PDF analytical figures", len(figures), 25)
    check("46 final PDF tables", len(tables), 46)
    check("every report figure is wired to exactly one numerical rendering", Counter(definitions), Counter(b["asset"] for b in figures))
    for chapter, section in report["chapters"].items():
        for kind in ("figure", "table"):
            blocks = [b for b in section["blocks"] if b["kind"] == kind]
            check(f"{chapter} {kind} numbering", [b["label"] for b in blocks],
                  [f"{kind.title()} {chapter}.{i}" for i in range(1, len(blocks) + 1)])
    for folder, name in re.findall(r"\b(fig|tab|model)\('([^']+)'\)", source):
        directory = {"fig": "figure_data", "tab": "tables", "model": "model_metrics"}[folder]
        check(f"figure references {name}", (OUT / directory / f"{name}.csv").is_file())
    for path in re.findall(r"'(spatial/[^']+\.(?:csv|json))'", source):
        check(f"map references {path}", (OUT / path).is_file())
    for block in tables:
        check(f"{block['label']} is rectangular", len({len(row) for row in block["rows"]}), 1)


def verify_values():
    cohorts = file("tables", "tab_1_1_cohorts")
    values(one(cohorts, cohort="archive_2004_2024"), records=248810)
    values(one(cohorts, cohort="modern_reports_2016_2024"), records=103890, known_outcomes=86357, serious_fatal=3615, unknown_outcomes=17533)
    values(one(cohorts, cohort="common_era_reports_2016_2023"), records=93662, known_outcomes=77476, serious_fatal=3233, unknown_outcomes=16186)
    values(one(cohorts, cohort="ml_train_2016_2021"), records=58660, serious_fatal=2384)
    values(one(cohorts, cohort="ml_eval_2022_2024"), records=27697, serious_fatal=1231)

    figures = "figure_data"
    missing = file(figures, "fig_2_2_data")
    values(one(missing, CRASH_YEAR=2018, field="SPEED_LIMIT"), missing_records=6252, year_records=12417, missing_percent=50.35)
    values(one(missing, CRASH_YEAR=2024, field="HOUR_OF_DAY"), missing_records=9837, year_records=10228)
    # The homepage states 387 valid hours among the 10,228 reports of 2024 (9,837 blank and four code-99 values).
    # 10,228 counts crash reports, not hours, so the wording must name reports as the denominator.
    hour_2024 = one(missing, CRASH_YEAR=2024, field="HOUR_OF_DAY")
    valid_hours = int(hour_2024["year_records"]) - int(hour_2024["missing_records"]) - 4
    check("2024 valid recorded hours: 387 of 10,228 reports (3.78%)", (valid_hours, round(100 * valid_hours / 10228, 2)), (387, 3.78))
    overview = (ROOT / "web" / "src" / "pages" / "Overview.tsx").read_text(encoding="utf-8")
    check("Homepage names crash reports as the 2024 hour-coverage denominator",
          "387 of 10,228 crash reports had a valid recorded hour (3.78%)" in overview and "valid hours recorded" not in overview)
    values(one(missing, CRASH_YEAR=2024, field="ILLUMINATION"), missing_records=10228, missing_percent=100.0)
    check("Figure 2.1 missingness numerators and denominator", all(
        math.isclose(float(r["missing_percent"]), 100 * int(r["missing_count"]) / 248810) for r in file(figures, "fig_2_1_data")))
    monthly = file(figures, "fig_n02b_data")
    values(one(monthly, CRASH_MONTH=1), blank_percent=2.2)
    values(one(monthly, CRASH_MONTH=12), blank_percent=100.0)
    values(one(file(figures, "fig_n01_data"), field="DEC_LAT"), DEC_LONG=0.997)
    values(one(file(figures, "fig_n01_data"), field="HOUR_OF_DAY"), ILLUMINATION=0.97)

    for panel, expected in (("a", 103890), ("b", 144920)):
        check(f"modern/archival Figure 3.1 panel {panel} denominator", total(file(figures, f"fig_3_1{panel}_data"), "crash_records"), expected)
    for panel, expected in (("a", 248810), ("b", 248810), ("c", 248810), ("d", 235041)):
        check(f"Figure 3.2 panel {panel} denominator", total(file(figures, f"fig_3_2{panel}_data"), "records"), expected)
    annual = file("tables", "tab_b_1_annual_severity")
    check("pre-2016 modern share undefined", all(not r["modern_serious_fatal_percent_of_known"] for r in annual[:12]))
    values(one(annual, CRASH_YEAR=2023), modern_known_records=8886, modern_serious_fatal_records=422, modern_serious_fatal_percent_of_known=4.75)
    time = [r for r in file(figures, "fig_n03a_data") if r["subset"] == "all years"]
    values(one(time, HOUR=2), reports=7419, alcohol_flag_set=3064, alcohol_flag_nonmissing=7419, alcohol_flag_percent=41.30)
    check("2 AM archive alcohol-flag share", round(100 * total(time, "alcohol_flag_set") / total(time, "alcohol_flag_nonmissing"), 2), 8.94)
    values(one(file(figures, "fig_n03c_data"), MINUTE=0), hour_02_reports=439)
    values(one(file(figures, "fig_n03d_data"), YEAR=2024), valid_hour_reports=387)
    check("2 AM versus adjacent hours (archive)", round(7419 / ((6226 + 4411) / 2), 2), 1.39)

    for symbol, count_key, group, expected in (
        ("n04", "records", "field", 248810), ("3_4", "records", "field", 248810), ("3_5", "records", "variable", 248810),
    ):
        groups = defaultdict(list)
        for row in file(figures, f"fig_{symbol}_data"):
            groups[row[group]].append(row)
        for key, group_rows in groups.items():
            check(f"{symbol} {key} denominator", total(group_rows, count_key), expected)
    flags = file(figures, "fig_n05a_data")
    values(one(flags, flag="ALCOHOL_RELATED", status="flag recorded (1)"), share_percent=10.57, known_n=6490)
    values(one(flags, flag="SPEEDING", status="flag recorded (1)"), share_percent=13.84, known_n=3382)
    for row in file(figures, "fig_n06a_data"):
        check(f"{row['variable']} exact outlier count", total(
            [r for r in file(figures, "fig_n06b_data") if r["variable"] == row["variable"]], "records"), int(row["flier_count"]))
    correlation = file(figures, "fig_3_6_data")
    check("correlation pairwise counts do not exceed archive", all(0 < int(r["pairwise_n"]) <= 248810 for r in correlation))

    shares = file(figures, "fig_3_7_data")
    values(one(shares, category="Hit pedestrian", panel="Collision type"), crashes=1846, serious_or_fatal=496, severe_percent=26.87)
    values(one(shares, category="Angle", panel="Collision type"), crashes=20940, serious_or_fatal=697, severe_percent=3.33)
    coverage = file("tables", "tab_outcome_coverage_by_collision")
    values(one(coverage, COLLISION_LABEL="Hit pedestrian"), all_reports=2781, known=1846, unknown=935, coverage_percent=66.38)
    values(one(coverage, COLLISION_LABEL="Angle"), all_reports=25150, known=20940, unknown=4210, coverage_percent=83.26)
    bounds = file(figures, "fig_n08_data")
    for group, lower, upper in (("Hit pedestrian", 17.84, 51.46), ("Angle", 2.77, 19.51)):
        projected = [float(r["share_all_reports_percent"]) for r in bounds if r["collision_group"] == group]
        check(f"{group} all-report lower severity bound", round(min(projected), 2), lower)
        check(f"{group} all-report upper severity bound", round(max(projected), 2), upper)
    values(one(file("tables", "tab_3_1_association_tests"), feature="COLLISION_LABEL"), chi2_stat=3159.84, degrees_freedom=10, cramers_v=0.202)
    values(one(file(figures, "fig_3_8_data"), level="Hit pedestrian"), odds_ratio=10.633, ci_lower_95=9.347, ci_upper_95=12.095)
    sensitivity = [float(r["odds_ratio"]) for r in file(figures, "fig_n09_data") if r["level"] == "Hit pedestrian"]
    check("four adjusted specifications", len(sensitivity), 4)
    check("adjusted hit-pedestrian sensitivity range", (round(min(sensitivity), 3), round(max(sensitivity), 3)), (10.453, 10.725))

    stages = file("spatial", "tab_e_1b_coordinate_stages")
    values(one(stages, stage="candidate coordinate pairs"), records=238556)
    historical, common = (file("spatial", f"fig_4_{index}_grid") for index in (1, 2))
    for records, counts in ((historical, {"reports": 238168}), (common, {"reports": 93184, "known_outcomes": 77081,
                    "serious_fatal_events": 3213, "ped_or_cyclist_reports": 3296})):
        for key, expected in counts.items():
            check(f"spatial {key} in extent", total(records, key), expected)
        check("one aggregate per 0.01° grid cell", len({(r["ix"], r["iy"]) for r in records}), len(records))
        check("grid contains bin edges, not source coordinates", all(
            math.isclose(float(r["lon_max"]) - float(r["lon_min"]), 0.01) and
            math.isclose(float(r["lat_max"]) - float(r["lat_min"]), 0.01) for r in records))

    metrics = file("model_metrics", "tab_5_1_model_comparison")
    expected_ap = [0.0444, 0.1134, 0.1136, 0.0557, 0.1393, 0.0517, 0.1387, 0.1548, 0.1373]
    check("nine workflows, evaluation AP", [round(float(r["average_precision"]), 4) for r in metrics], expected_ap)
    check("evaluation population is shared", {int(r["evaluation_records"]) for r in metrics}, {27697})
    queues = file("model_metrics", "tab_f_1_review_queues")
    hgb, lookup = "HistGradientBoosting + collision", "Collision lookup (smoothed, m=20)"
    values(one(queues, workflow=hgb, budget_percent=5.0), records_flagged=1385, serious_fatal_found=310, precision_percent=22.38)
    values(one(queues, workflow=lookup, budget_percent=5.0), records_flagged=1385, serious_fatal_found=269, precision_percent=19.42)
    values(one(metrics, workflow="Calibrated Logistic Regression + collision"), brier_score=0.04052, mean_predicted_probability=0.04434)
    values(one(metrics, workflow=lookup), brier_score=0.04062)
    bootstrap = file("model_metrics", "tab_ap_block_bootstrap_intervals")
    check("300 valid bootstrap draws for all nine workflows", [int(r["valid_block_draws"]) for r in bootstrap], [300] * 9)
    values(one(file("model_metrics", "tab_paired_ap_differences"), workflow_a=hgb, workflow_b=lookup),
           ap_difference_point=0.0412, ci_2_5=0.0288, ci_97_5=0.0574, valid_block_draws=300)
    reliability = file("model_metrics", "fig_n11_reliability")
    check("reliability bins contain multiple evaluation records", min(int(r["records"]) for r in reliability) > 1)
    for name, axes in (("fig_n10_pr_curves", ("precision", "recall")), ("fig_n12_roc_curves", ("false_positive_rate", "true_positive_rate"))):
        curve = file("model_metrics", name)
        check(f"{name} only unit interval coordinates", all(0 <= float(r[field]) <= 1 for r in curve for field in axes))


if __name__ == "__main__":
    verify_bundle()
    verify_report_structure()
    verify_values()
    print(f"{passed} v7 checks passed, {len(failures)} failed")
    for failure in failures:
        print(f"FAIL {failure}")
    raise SystemExit(bool(failures))
