"""Run the recorded workflow on the same input file using its bundled analytical engine."""

import argparse
import base64
import hashlib
import importlib
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path


def load_input(path, dataset):
    """Read only the requested file (or the pinned member of its published archive)."""
    path = Path(path)
    if dataset.get("member") and path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            member = archive.getinfo(dataset["member"])
            if member.file_size != dataset["bytes"]:
                raise ValueError("The archive member has a different size from the recorded source.")
            raw = archive.read(member)
    else:
        if path.stat().st_size > dataset["max_bytes"]:
            raise ValueError("This file exceeds the recorded import limit.")
        raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != dataset["sha256"]:
        raise ValueError("The input SHA-256 differs from the recorded source. Use the same file.")
    if dataset.get("header"):
        raw = dataset["header"].encode() + b"\n" + raw
    return raw


def replay(path):
    """Return the current working table and recalculate every retained analysis."""
    for variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(variable, "1")
    with tempfile.TemporaryDirectory() as folder:
        engine = Path(folder, "engine.zip")
        engine.write_bytes(base64.b85decode(ENGINE))
        sys.path.insert(0, str(engine))
        try:
            return compute(path)
        finally:
            sys.path.remove(str(engine))


def compute(path):
    def engine_module(name):
        return importlib.import_module(f"{ENGINE_PACKAGE}.{name}")

    ingest = engine_module("ingest")
    cleaning = engine_module("cleaning")
    charts = engine_module("charts")
    scope = engine_module("scope")
    build_overview = engine_module("profile").build_overview
    run_operation = engine_module("operations").run_operation
    clean = engine_module("util").clean
    dataset = MANIFEST["dataset"]
    imported = ingest.parse_upload(
        dataset["filename"], load_input(path, dataset), dataset.get("sheet"),
        tuple(dataset.get("missing", ())), projected=dataset["projected"],
    ).df

    def version_table(version):
        state = MANIFEST["versions"][version]
        source = imported.copy(deep=False)
        source.attrs.update(state["source_settings"])
        table = cleaning.replay(source, [{"steps": batch} for batch in state["batches"]]) if state["batches"] else source
        table.attrs.update(state["working_settings"], cleaned=bool(state["batches"]))
        return table, build_overview(ingest.with_dates(table))

    def population(table, overview, record):
        selection = record["scope"]
        if selection is None:
            return None
        found = scope.build(table, overview, selection["filters"], selection["mode"])
        if found["rows"] != selection["rows"] or found["total_rows"] != selection["total_rows"]:
            raise ValueError("Replayed filters selected a different population.")
        return found

    results = []
    version = None
    for entry in MANIFEST["operations"]:
        if entry["kind"] == "preparation":
            continue
        if entry["version"] != version:
            version = entry["version"]
            table, overview = version_table(version)
        applied = population(table, overview, entry)
        if entry["kind"] == "chart":
            result = charts.draw_chart(table, overview, entry["spec"], applied)
            if (result["rows_total"], result["rows_used"]) != (entry["rows_total"], entry["rows_used"]):
                raise ValueError("The chart used a different population from the recorded chart.")
            computed = [result]
        else:
            # The live chat hands run_operation the scoped table as it is: the operation removes structural rows
            # itself and counts them in its evidence. Removing them here first would change rows_searched
            # (and lookup_rows, which includes them), so a workbook with summary rows could not be replayed.
            view, profile = scope.scoped(table, overview, applied)
            computed = []
            for item, evidence in zip(entry["steps"], entry["populations"], strict=True):
                result = run_operation(item["operation"], view, profile, item["params"])
                for key in ("rows_searched", "rows_matched"):
                    if result["evidence"][key] != evidence[key]:
                        raise ValueError("The operation used a different population from the recorded analysis.")
                computed.append(result)
        results.append({"version": version, "kind": entry["kind"], "results": clean(computed)})
    table, _ = version_table(MANIFEST["current_version"])
    return ingest.analysis_view(table), results


def main():
    parser = argparse.ArgumentParser(description="Recreate EDAgent tables and underlying chart data.")
    parser.add_argument("input", help="Original file, public archive/member, or saved selected-column extract")
    args = parser.parse_args()
    _, results = replay(args.input)
    print(json.dumps(results, allow_nan=False))
