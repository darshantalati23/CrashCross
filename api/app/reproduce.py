"""Create deterministic, offline replay artifacts from server-validated operation records."""

import base64
import hashlib
import io
import json
import platform
import zipfile
from functools import lru_cache
from importlib.metadata import version as package_version
from pathlib import Path

from . import library, workflow
from .charts import CURVE_MAX, SCATTER_MAX
from .config import settings

HERE = Path(__file__).parent
RUNTIME = ("__init__", "bins", "charts", "cleaning", "eda", "entities", "filters", "inference", "ingest", "memory",
           "operations", "profile", "reading", "scope", "statistics", "transforms", "util")
PACKAGES = ("numpy", "pandas", "openpyxl")
README = """# Reproduce this EDAgent analysis

1. Create an environment with the Python version listed in `workflow.json` and run `python -m pip install -r requirements.txt`.
2. Locate the input described in `workflow.json`. For a public dataset use the exact source member or the publisher's
   ZIP, where listed. For a private dataset use your original file or the saved selected-column extract if applicable.
3. Run `python analysis.py "path/to/data.csv" > results.json`, or open `analysis.ipynb`, set DATASET and run the cells.

The script uses the same Pandas calculations and recorded settings, within the precision of the installed libraries.
The input checksum is verified before any analysis. No server, API key, user data or Jupyter installation in production is
required. The output contains the recomputed tables and Plotly figure specifications. Plotly is optional for display.
The exported recipe can include sensitive values you used in filters or cleaning. Treat it as part of your analysis data.
"""


def _zip(files: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            # A fixed timestamp keeps the same recipe byte-for-byte reproducible.
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


@lru_cache(maxsize=1)
def _engine() -> tuple[str, str, str]:
    # Vendoring the pure analytical modules keeps missing values, ties and chart sampling identical.
    # Replace server settings with the three non-secret limits used by the importer.
    files = {f"{module}.py": (HERE / f"{module}.py").read_text(encoding="utf-8") for module in RUNTIME}
    limits = {k: getattr(settings, k) for k in ("max_columns", "max_rows", "max_upload_mb", "max_upload_bytes")}
    files["config.py"] = f"from types import SimpleNamespace\nsettings = SimpleNamespace(**{limits!r})\n"
    digest = hashlib.sha256(json.dumps(files).encode()).hexdigest()
    package = f"_edagent_replay_{digest[:12]}"
    pinned = _zip({f"{package}/{name}": content for name, content in files.items()})
    return package, base64.b85encode(pinned).decode("ascii"), digest


def manifest(s) -> dict:
    source = (s.source or {}).get("id")
    entry = library.catalogue().get(source, {})
    dataset = {"filename": s.filename, "sha256": entry.get("sha256", s.checksum), "max_bytes": settings.max_upload_bytes,
               "projected": s.details.get("projected", False)}
    dataset.update({k: s.details[k] for k in ("sheet", "delimiter", "encoding", "selected_columns") if k in s.details})
    dataset.update({k: entry[k] for k in ("id", "title", "url", "page", "member", "bytes", "header", "missing", "licence") if k in entry})
    current = workflow.version(s)
    states = {key: state for key, (state, _) in s.workflow_versions.items()}
    states[current] = workflow.snapshot(s)
    return {
        "format": 1, "dataset": dataset, "current_version": current, "current_scope": workflow.scope_of(s.scope),
        "versions": states, "operations": [item for item, _ in s.workflow],
        "omitted_older_entries": s.workflow_omitted,
        "software": {"python": platform.python_version(), **{p: package_version(p) for p in PACKAGES}, "engine_sha256": _engine()[2]},
        "chart_sampling": {"scatter": {"limit": SCATTER_MAX, "seed": 0}, "violin_per_group": {"limit": CURVE_MAX, "seed": 0}},
        "notes": [
            "Records confirmed data changes, successful Chat operations and generated Visualise charts.",
            "Row browsing, automatic report sections, AI wording and unexecuted requests are outside this workflow.",
            "Parameters can contain private column names and values from filters and confirmed cleaning.",
            "Projected datasets require the selected-column CSV extract. Its checksum identifies the analysed input.",
        ],
    }


def _json(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=True, indent=2, allow_nan=False) + "\n"


def _script_parts(recipe: dict) -> tuple[str, str]:
    package, encoded, _ = _engine()
    constants = f"ENGINE_PACKAGE = {package!r}\nENGINE = (\n"
    constants += "".join(f"    {encoded[i:i + 100]!r}\n" for i in range(0, len(encoded), 100)) + ")\n"
    # JSON is embedded as a quoted Python string, never interpolated as executable source.
    literals = "".join(f"    {line!r}\n" for line in _json(recipe).splitlines(keepends=True))
    code = (HERE / "replay_template.py").read_text(encoding="utf-8") + f"\n\nMANIFEST = json.loads(\n{literals})\n"
    return code, constants


def _notebook(code: str, constants: str) -> str:
    def cell(kind: str, source: str, name: str) -> dict:
        extra = {"execution_count": None, "outputs": []} if kind == "code" else {}
        return {"cell_type": kind, "id": name, "metadata": {}, "source": source.splitlines(keepends=True), **extra}

    return _json({"nbformat": 4, "nbformat_minor": 5, "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
    }, "cells": [
        cell("markdown", README + "\nEach result is recalculated against the data version and filters it used in the workspace.\n", "readme"),
        cell("code", code, "workflow"),
        cell("code", constants, "engine"),
        cell("code", 'DATASET = os.environ.get("EDAGENT_DATASET", "dataset.csv")\nworking, results = replay(DATASET)\n'
             'print(f"Working data: {len(working):,} rows, {len(working.columns)} columns")\n'
             'for operation in results:\n'
             '    for result in operation["results"]:\n'
             '        print(operation["version"], result.get("title", result.get("operation", "")))\n'
             '        print(result.get("table", {}).get("rows", [])[:10])\n'
             '        if result.get("figure"):\n'
             '            try:\n'
             '                from plotly.graph_objects import Figure\n'
             '            except ImportError:\n'
             '                print("Chart data is available in result[\'figure\'].")\n'
             '            else:\n'
             '                Figure(result["figure"]).show()\n', "run"),
    ]})


def export(s, kind: str) -> str | bytes:
    recipe = manifest(s)
    if kind == "workflow.json":
        return _json(recipe)
    code, constants = _script_parts(recipe)
    script = code + "\n" + constants + '\nif __name__ == "__main__":\n    main()\n'
    if kind == "analysis.py":
        return script
    notebook = _notebook(code, constants)
    if kind == "analysis.ipynb":
        return notebook
    return _zip({"analysis.py": script, "analysis.ipynb": notebook, "workflow.json": _json(recipe), "README.md": README,
                 "requirements.txt": "".join(f"{p}=={recipe['software'][p]}\n" for p in PACKAGES)})
