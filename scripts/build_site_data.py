"""Publish the hash-pinned, explicitly classified subset of the completed v7 export."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web/public/data"
RUN_ID = "v7-20261130T171533Z"
EXPORT = ROOT / "EDA_v7_outputs/EDA_v7_outputs"
ACCESS_MANIFEST = ROOT / "scripts/v7_publication_manifest.json"
PUBLISHABLE = {"public_candidate_catalogue", "public_candidate_reference", "aggregate_review"}
RUN_FOLDERS = {"figure_data", "tables", "statistics", "model_metrics", "spatial"}
PUBLIC_COLUMNS = {
    "tab_f_1_review_queues.csv": ("workflow", "budget_percent", "records_flagged", "serious_fatal_found",
                                   "precision_percent", "recall_percent", "tied_at_cutoff_total", "tied_at_cutoff_selected"),
    "fig_n11_reliability.csv": ("workflow", "bin", "records", "mean_predicted_probability",
                               "observed_fraction", "brier_score", "fit_years", "calibration"),
    "fig_n10_pr_curves.csv": ("workflow", "point", "recall", "precision"),
    "fig_n12_roc_curves.csv": ("workflow", "point", "false_positive_rate", "true_positive_rate"),
}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_run(export: Path, policy: dict) -> dict:
    if (export / "INCOMPLETE.json").exists():
        raise ValueError("The export has an INCOMPLETE marker")
    for name, digest in policy["run_evidence"].items():
        if sha256(export / name) != digest:
            raise ValueError(f"Run evidence hash mismatch: {name}")
    complete = load_json(export / "COMPLETE.json")
    run = load_json(export / "run_manifest.json")
    if policy["run_id"] != RUN_ID or any(m["run_id"] != RUN_ID for m in (complete, run)):
        raise ValueError("Expected the final submission's exact saved run")
    if complete["required_failed"] or not complete["required_checks"]:
        raise ValueError("The saved run did not pass required checks")
    if run["review_status"] != "NOT_APPROVED_FOR_PRODUCTION":
        raise ValueError("Unexpected production approval status")
    return run


def resolve_source(entry: dict, export: Path) -> tuple[Path, tuple[str, ...]]:
    source, target = Path(entry["source"]), Path(entry["path"])
    if target.as_posix() == "resources/Final_B8_Submission.pdf":
        if source.as_posix() != "Final_B8_Submission.pdf" or entry["access"] != "public_candidate_reference":
            raise ValueError("Invalid PDF publication entry")
        return ROOT / source, ()
    if target.as_posix() == "resources/EDA_IT462_Submission_IPYNB.ipynb":
        if source.as_posix() != "EDA_IT462_Submission_IPYNB.ipynb" or entry["access"] != "public_candidate_reference":
            raise ValueError("Invalid notebook publication entry")
        return ROOT / source, ()
    if (
        len(source.parts) != 2 or source.parts[0] not in RUN_FOLDERS
        or (source.name != "grid_metadata.json" and not re.fullmatch(r"(?:fig|tab|glm|spatial)_[a-z0-9_]+\.(csv|json)", source.name))
        or entry["access"] != "aggregate_review"
    ):
        raise ValueError(f"Ineligible research source: {source}")
    columns = PUBLIC_COLUMNS.get(source.name, ())
    if target != source:
        raise ValueError(f"Unexpected destination for {source}")
    return export / source, columns


def publish_file(entry: dict, export: Path, stage: Path) -> dict:
    source, columns = resolve_source(entry, export)
    digest = sha256(source)
    if digest != entry["sha256"]:
        raise ValueError(f"Source hash mismatch: {source.name}")
    target = stage / entry["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    if columns:
        # Publish aggregate coordinates and outcomes. Thresholds and bin edges can expose individual scores.
        with source.open(encoding="utf-8", newline="") as input_csv, target.open("w", encoding="utf-8", newline="") as output_csv:
            reader = csv.DictReader(input_csv)
            writer = csv.writer(output_csv, lineterminator="\n")
            writer.writerow(columns)
            writer.writerows([row[column] for column in columns] for row in reader)
    else:
        shutil.copyfile(source, target)
    return {
        "path": entry["path"],
        "access": entry["access"],
        "source_sha256": digest,
        "published_sha256": sha256(target),
        "bytes": target.stat().st_size,
        "transform": "aggregate_columns_only" if columns else "byte_copy",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, default=EXPORT)
    args = parser.parse_args()
    export = args.export.resolve()
    policy = load_json(ACCESS_MANIFEST)
    run = verify_run(export, policy)
    public = [entry for entry in policy["files"] if entry.get("access") in PUBLISHABLE]
    if len({entry["path"] for entry in public}) != len(public):
        raise ValueError("Duplicate public paths in the access manifest")

    # Check every source before replacing any part of the existing public bundle.
    if OUT.resolve() != ROOT / "web/public/data":
        raise ValueError("Public data directory must be inside the repository")
    with tempfile.TemporaryDirectory(prefix=".site-data-", dir=OUT.parent) as directory:
        stage = Path(directory)
        files = [publish_file(entry, export, stage) for entry in public]
        site_manifest = {
            "run_id": RUN_ID,
            "completed_utc": run["run_finished_utc"],
            "review_status": run["review_status"],
            "published_files": files,
        }
        (stage / "site_manifest.json").write_text(json.dumps(site_manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
        if OUT.exists():
            shutil.rmtree(OUT)
        shutil.copytree(stage, OUT)
    print(f"{RUN_ID}: published {len(files)} explicitly classified files")


if __name__ == "__main__":
    main()
