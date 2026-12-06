import io
import importlib.util
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from app import library
from test_api import client, upload


def checked(response):
    assert response.status_code == 200, response.text
    return response


def execute(code, folder, name, *args, input_file=None):
    script = folder / name
    script.write_text(code, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": "", "EDAGENT_DATASET": str(input_file or "")}
    run = subprocess.run([sys.executable, "-I", str(script), *map(str, args)], cwd=folder, env=env,
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stderr
    return run.stdout


def test_workflow_replays_historical_data_filters_cleaning_and_charts(tmp_path):
    raw = b"Team,Amount,Cost,Ignored\nA,20,2,one\nA,,8,two\nB,40,4,three\nB,10,2,four\nB,10,2,five\nB,40,4,six\nC,90,,seven\n"
    source = tmp_path / "source.csv"
    source.write_bytes(raw)
    sid = checked(upload("source.csv", raw)).json()["session_id"]
    path = f"/api/sessions/{sid}"

    def post(route, **body):
        return checked(client.post(path + route, json=body)).json()

    def chart(**spec):
        return post("/charts", **spec)

    def export(kind):
        return checked(client.get(path + "/export/" + kind))

    before = chart(chart_type="bar", x="Team", y="Amount", agg="mean", save=True)
    preview = post("/transforms/preview", steps=[
        {"operation": "drop_missing", "params": {"columns": ["Cost"]}},
        {"operation": "fill_missing", "params": {"column": "Amount", "method": "median"}},
        {"operation": "rename_column", "params": {"column": "Amount", "to": "Revenue"}},
        {"operation": "derive_column", "params": {"columns": ["Revenue", "Cost"], "operation": "difference", "name": "Net"}},
    ])
    applied = post("/transforms/apply", preview_id=preview["preview_id"], acknowledge=True)
    post("/filters", filters=[{"column": "Net", "op": "gt", "value": 8}])
    chat = post("/chat", question="Average Net by Team", allow_ai=False)
    assert chat["type"] == "answer"
    lowest = post("/chat", question="Which of those was the lowest?", allow_ai=False)
    assert lowest["result"]["table"]["rows"] == [{"group": "A", "value": 15, "n": 2}]
    tied = post("/chat", question="Top 1 records by Net", allow_ai=False)
    assert [row["rank"] for row in tied["result"]["table"]["rows"]] == [1, 1]
    bins = chart(chart_type="histogram", x="Net", bin_edges=[0, 10, 25, 40])
    undone = post("/transforms/undo", data_version=applied["data_version"])
    redone = post("/transforms/redo", data_version=undone["data_version"])
    post("/transforms/reset", data_version=redone["data_version"], confirm=True)

    recipe = export("workflow.json").json()
    assert [entry["action"] for entry in recipe["operations"] if entry["kind"] == "preparation"] == ["apply", "undo", "redo", "reset"]
    assert {entry["version"] for entry in recipe["operations"] if entry["kind"] != "preparation"} == {"1.1", "2.1"}
    assert not recipe["versions"][recipe["current_version"]]["batches"]
    assert "Average Net by Team" not in json.dumps(recipe)
    archive = export("analysis.zip").content
    assert archive == export("analysis.zip").content
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        assert sorted(bundle.namelist()) == ["README.md", "analysis.ipynb", "analysis.py", "requirements.txt", "workflow.json"]
        script = bundle.read("analysis.py").decode()
        notebook = json.loads(bundle.read("analysis.ipynb"))
    assert script == export("analysis.py").text
    assert notebook == export("analysis.ipynb").json()
    results = json.loads(execute(script, tmp_path, "analysis.py", source))
    expected = (before, chat["result"], lowest["result"], tied["result"], bins)
    for recorded, live in zip(results, expected, strict=True):
        (result,) = recorded["results"]
        assert result["table"] == live["table"]
        assert result.get("figure") == live.get("figure")
    assert {row["group"]: row["value"] for row in results[1]["results"][0]["table"]["rows"]} == pytest.approx({"A": 15, "B": 36})

    assert notebook["nbformat"] == 4 and all("id" in cell for cell in notebook["cells"])
    code_cells = ["".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code"]
    check_code = "\nprint(json.dumps(results))\nprint(working.to_csv(index=False, lineterminator='\\n'))\n"
    if importlib.util.find_spec("nbclient"):
        notebook["cells"][-1]["source"].append(check_code)
        notebook_path = tmp_path / "analysis.ipynb"
        notebook_path.write_text(json.dumps(notebook), encoding="utf-8")
        output = execute("""import sys
import nbformat
from nbclient import NotebookClient

book = nbformat.read(sys.argv[1], as_version=4)
nbformat.validate(book)
NotebookClient(book, timeout=45).execute()
print("".join(item.text for item in book.cells[-1].outputs if item.output_type == "stream"))
""", tmp_path, "execute_notebook.py", notebook_path, input_file=source)
    else:
        output = execute("\n\n".join(code_cells) + check_code, tmp_path, "notebook_cells.py", input_file=source)
    assert json.dumps(results) in output
    assert "Team,Amount,Cost,Ignored\nA,20,2,one" in output.replace(".0,", ",")
    client.delete(path)


def test_public_and_projected_workflows_verify_the_input(tmp_path):
    entry = library.catalogue()["penguins"]
    path = f"/api/sessions/{checked(client.post('/api/library/penguins/sessions')).json()['session_id']}"
    raw = Path(library.DATA_DIR, entry["file"]).read_bytes()
    source = tmp_path / "penguins.csv"
    source.write_bytes(raw)
    live = checked(client.post(path + "/charts", json={"chart_type": "bar", "x": "species", "y": "body_mass_g", "agg": "mean"})).json()
    script = checked(client.get(path + "/export/analysis.py")).text
    result = json.loads(execute(script, tmp_path, "penguins.py", source))[0]["results"][0]
    assert result["table"] == live["table"]
    source.write_bytes(raw + b"\n")
    wrong = subprocess.run([sys.executable, "-I", "penguins.py", str(source)], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert wrong.returncode and "SHA-256 differs" in wrong.stderr
    client.delete(path)

    raw = b"Group,Value\nA,8\nB,7\n\"\",\"\"\n"
    projection = checked(client.post("/api/sessions", files={"file": ("test.selected.csv", raw)}, data={"projected": "true"})).json()
    path = f"/api/sessions/{projection['session_id']}"
    assert projection["overview"]["rows"] == 3
    recipe = checked(client.get(path + "/export/workflow.json")).json()
    assert recipe["dataset"]["selected_columns"] == ["Group", "Value"]
    assert recipe["dataset"]["projected"]
    source.write_bytes(raw)
    script = checked(client.get(path + "/export/analysis.py")).text
    assert json.loads(execute(script, tmp_path, "selected.py", source)) == []
    client.delete(path)
