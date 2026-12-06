"""Audit of the reproducible workflow export (analysis.py / analysis.ipynb / workflow.json).

A synthetic workspace is driven through the HTTP API (filters, analyses, charts, confirmed cleaning,
undo, redo, reset). The exported script is then run in a fresh interpreter OUTSIDE the repository and
every replayed number is compared with what the API returned at the time AND with a pandas reference
computed here from the raw file, never with application code.
"""

import hashlib
import io
import json
import os
import subprocess
import sys
import zipfile
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.config import settings
from test_api import client, upload

# Leading-zero ids, a tie at the top, a missing Amount (0002) and a missing Cost (0007).
# The Note column is private text that must never reach the export.
ROWS = [("0001", "A", 20, 2), ("0002", "A", None, 8), ("0003", "B", 40, 4), ("0004", "B", 10, 2), ("0005", "B", 10, 2),
        ("0006", "B", 40, 4), ("0007", "C", 90, None), ("0008", "C", 35, 5), ("0009", "A", 35, 7), ("0010", "C", 12, 3)]
RAW = ("Record ID,Team,Amount,Cost,Note\n" + "".join(
    f"{r},{t},{'' if a is None else a},{'' if c is None else c},PRIVATE-NOTE-{r}\n" for r, t, a, c in ROWS)).encode()
SERVER_KEY, BYOK_KEY = "sk-ant-SERVER-SECRET-0123456789", "sk-ant-BROWSER-SECRET-9876543210"
# No inherited PYTHONPATH or secrets; SYSTEMROOT is needed by Windows sockets (asyncio) only.
CLEAN_ENV = {k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ}
EXPECTED_MEMBERS = ["README.md", "analysis.ipynb", "analysis.py", "requirements.txt", "workflow.json"]


def source() -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(RAW), dtype={"Record ID": str})


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


class Workspace:
    """One session driven through the API. Each analysis is remembered with the version that produced it."""

    def __init__(self, raw=RAW, name="source.csv", **form):
        self.payload = ok(client.post("/api/sessions", files={"file": (name, raw, "text/csv")}, data=form))
        self.path = f"/api/sessions/{self.payload['session_id']}"
        self.live = []  # (label, version, response) in the order the analyses ran

    @property
    def version(self):
        return f"{self.payload['data_version']}.{self.payload['schema_version']}"

    def filters(self, *filters):
        self.payload = ok(client.post(self.path + "/filters", json={"filters": list(filters)}))

    def ask(self, label, question, **headers):
        reply = ok(client.post(self.path + "/chat", json={"question": question, "allow_ai": False}, headers=headers))
        assert reply["type"] == "answer", reply
        self.live.append((label, self.version, reply["result"]))
        return reply["result"]

    def chart(self, label, **spec):
        reply = ok(client.post(self.path + "/charts", json=spec))
        self.live.append((label, self.version, reply))
        return reply

    def clean(self, *steps):
        preview = ok(client.post(self.path + "/transforms/preview", json={"steps": list(steps)}))
        self.payload = ok(client.post(self.path + "/transforms/apply", json={"preview_id": preview["preview_id"], "acknowledge": True}))

    def history(self, action, **body):
        self.payload = ok(client.post(f"{self.path}/transforms/{action}", json={"data_version": self.payload["data_version"], **body}))

    def export(self, kind):
        response = client.get(f"{self.path}/export/{kind}")
        assert response.status_code == 200, response.text
        return response


def step(name, /, **params):
    return {"operation": name, "params": params}


def unpack(archive: bytes, folder):
    folder.mkdir()
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        bundle.extractall(folder)
    return folder


def run_script(folder, data, *, capture=True):
    """Run the exported script in a fresh interpreter, in a directory that is not the checkout."""
    return subprocess.run([sys.executable, "-I", str(folder / "analysis.py"), str(data)], cwd=folder,
                          env=CLEAN_ENV, capture_output=capture, text=True, encoding="utf-8", timeout=60)


def replay(folder, data) -> list[dict]:
    done = run_script(folder, data)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def rows_of(result):
    return result["table"]["rows"]


def by_group(result):
    return {row["group"]: row["value"] for row in rows_of(result)}


def top_with_ties(frame, column, n):
    """The n highest values with competition ranking (1, 1, 3, ...), ties kept in file order."""
    ranked = frame.assign(rank=frame[column].rank(method="min", ascending=False)).query("rank <= @n")
    return [(r["Record ID"], r[column], int(r["rank"])) for _, r in ranked.sort_values("rank", kind="stable").iterrows()]


def counts(values, edges, right):
    return pd.cut(values.dropna(), edges, right=right).value_counts(sort=False).astype(int).tolist()


@pytest.fixture(scope="module")
def journey(tmp_path_factory):
    """Import, filter, analyse, chart, clean, derive, undo, redo, reset and export, then replay once."""
    mp = pytest.MonkeyPatch()
    mp.setitem(settings.__dict__, "anthropic_api_key", SERVER_KEY)  # a server key must never leave the server
    w = Workspace()
    assert w.version == "1.1"
    w.filters({"column": "Cost", "op": "gt", "value": 1})
    w.ask("avg1", "Average Amount by Team")
    w.ask("top1", "Top 3 records by Amount")
    w.chart("hist1", chart_type="histogram", x="Amount", bin_edges=[0, 10, 35, 100], closed="right")
    w.chart("bar1", chart_type="bar", x="Team", y="Amount", agg="mean")

    w.clean(step("fill_missing", column="Amount", method="median"), step("rename_column", column="Cost", to="Expense"))
    assert w.version == "2.1" and w.payload["scope"]["filters"][0]["column"] == "Expense"
    w.ask("avg2", "Average Amount by Team")
    w.ask("top2", "Top 3 records by Amount")
    w.chart("hist2", chart_type="histogram", x="Amount", bin_edges=[0, 10, 35, 100], closed="left")
    w.chart("scatter2", chart_type="scatter", x="Amount", y="Expense")

    w.clean(step("derive_column", name="Margin", operation="difference", columns=["Amount", "Expense"]))
    assert w.version == "3.1"
    w.ask("margin3", "Average Margin by Team")
    w.chart("hist3", chart_type="histogram", x="Margin", bin_edges=[0, 10, 25, 40], closed="right")

    w.history("undo")
    assert w.version == "4.1" and "Margin" not in [c["name"] for c in w.payload["overview"]["column_info"]]
    w.ask("avg4", "Average Amount by Team")
    w.history("redo")
    assert w.version == "5.1"
    w.ask("margin5", "Average Margin by Team")
    w.history("reset", confirm=True)
    assert w.version == "6.1" and w.payload["cleaning"] is None
    w.ask("avg6", "Average Amount by Team")
    w.chart("hist6", chart_type="histogram", x="Amount", bin_edges=[0, 10, 35, 100], closed="right")

    # A browser-supplied key is only a request header; it must not end up in a saved copy.
    w.ask("count6", "Count the rows", **{"X-LLM-Api-Key": BYOK_KEY})
    archive = w.export("analysis.zip").content
    out = SimpleNamespace(w=w, archive=archive, recipe=w.export("workflow.json").json())
    tmp = tmp_path_factory.mktemp("replay")
    (tmp / "data").mkdir()
    out.data = tmp / "data" / "source.csv"
    out.data.write_bytes(RAW)
    out.folder = unpack(archive, tmp / "bundle")
    out.tmp = tmp
    out.results = replay(out.folder, out.data)
    yield out
    mp.undo()
    client.delete(w.path)


# ---- the exported set -------------------------------------------------------------------------------
def test_zip_holds_exactly_the_documented_files_and_no_private_data(journey):
    with zipfile.ZipFile(io.BytesIO(journey.archive)) as bundle:
        assert sorted(bundle.namelist()) == EXPECTED_MEMBERS  # no data, models, caches or stray files
        assert bundle.testzip() is None
        members = {name: bundle.read(name) for name in bundle.namelist()}
    requirements = members["requirements.txt"].decode().splitlines()
    assert [line.split("==")[0] for line in requirements] == ["numpy", "pandas", "openpyxl"] and all("==" in line for line in requirements)
    # The script embeds its engine as base85 ZIP data: look inside it too.
    import base64
    script = members["analysis.py"].decode()
    start = script.index("ENGINE_PACKAGE = ")
    namespace: dict = {}
    exec(script[start:script.index("\n)\n", start) + 3], namespace)  # only the two constant assignments
    engine = zipfile.ZipFile(io.BytesIO(base64.b85decode(namespace["ENGINE"])))
    everything = b"\n".join([*members.values(), *(engine.read(n) for n in engine.namelist())])
    for secret in (SERVER_KEY, BYOK_KEY, "X-LLM-Api-Key"):
        assert secret.encode() not in everything
    for private in [f"PRIVATE-NOTE-{r}" for r, *_ in ROWS] + [f'"{r}"' for r, *_ in ROWS]:
        assert private.encode() not in everything  # the source rows and identifiers are not embedded
    assert not any(name.endswith((".csv", ".xlsx", ".pkl", ".joblib")) for name in engine.namelist())
    assert all(".env" not in name and "provider" not in name and "main" not in name.split("/")[-1] for name in engine.namelist())


def test_workflow_json_pins_the_input_and_each_version(journey):
    recipe = journey.recipe
    assert recipe["dataset"]["sha256"] == hashlib.sha256(RAW).hexdigest() and recipe["dataset"]["projected"] is False
    assert [e["action"] for e in recipe["operations"] if e["kind"] == "preparation"] == ["apply", "apply", "undo", "redo", "reset"]
    # Every analysis is stored under the data.schema version that produced it.
    assert [e["version"] for e in recipe["operations"] if e["kind"] != "preparation"] == [v for _, v, _ in journey.w.live]
    batches = {v: len(state["batches"]) for v, state in recipe["versions"].items()}
    assert batches == {"1.1": 0, "2.1": 1, "3.1": 2, "4.1": 1, "5.1": 2, "6.1": 0}
    assert recipe["current_version"] == "6.1" and recipe["omitted_older_entries"] == 0
    assert json.dumps(recipe, allow_nan=False)  # strict JSON: no NaN / Infinity


def test_notebook_is_valid_nbformat_json_and_its_code_compiles(journey):
    with zipfile.ZipFile(io.BytesIO(journey.archive)) as bundle:
        notebook = json.loads(bundle.read("analysis.ipynb"))
    assert notebook["nbformat"] == 4 and notebook["nbformat_minor"] >= 2 and notebook["metadata"]["kernelspec"]["language"] == "python"
    ids = [cell["id"] for cell in notebook["cells"]]
    assert len(set(ids)) == len(ids) == 4
    for cell in notebook["cells"]:
        assert cell["cell_type"] in ("markdown", "code") and isinstance(cell["metadata"], dict)
        assert isinstance(cell["source"], list) and all(isinstance(line, str) for line in cell["source"])
        if cell["cell_type"] == "code":
            assert cell["outputs"] == [] and cell["execution_count"] is None
            compile("".join(cell["source"]), cell["id"], "exec")  # syntax only; Jupyter is never launched
    try:
        import nbformat
    except ImportError:
        return
    nbformat.validate(nbformat.from_dict(notebook))


def test_script_is_standalone_and_does_not_reference_the_checkout(journey):
    script = (journey.folder / "analysis.py").read_text(encoding="utf-8")
    assert "from app" not in script and "import app" not in script and "CrashCross" not in script
    assert str(journey.tmp) not in script
    # Run from a directory holding no copy of the repo, with an empty environment.
    probe = subprocess.run([sys.executable, "-I", "-c", "import app"], cwd=journey.folder, env=CLEAN_ENV, capture_output=True)
    assert probe.returncode != 0


# ---- replayed numbers --------------------------------------------------------------------------------
def test_every_replayed_table_and_chart_equals_what_the_api_returned(journey):
    live = journey.w.live
    assert len(journey.results) == len(live) == 15
    for recorded, (label, version, response) in zip(journey.results, live, strict=True):
        (result,) = recorded["results"]
        assert recorded["version"] == version, label
        assert result["table"] == response["table"], label  # full-precision floats, order and record identifiers
        assert result.get("figure") == response.get("figure"), label
        for key in ("rows_total", "rows_used"):
            assert result.get(key) == response.get(key), (label, key)
    stages = [r["version"] for r in journey.results]
    assert stages == ["1.1"] * 4 + ["2.1"] * 4 + ["3.1"] * 2 + ["4.1", "5.1", "6.1", "6.1", "6.1"]


def test_replay_matches_independent_pandas_for_each_historical_state(journey):
    got = {label: result["results"][0] for (label, *_), result in zip(journey.w.live, journey.results, strict=True)}
    raw = source()

    # state 1.1: as imported, filtered to Cost > 1 (a missing Cost meets no condition, so 0007 is out)
    s1 = raw[raw.Cost > 1]
    assert len(s1) == 9
    assert by_group(got["avg1"]) == pytest.approx(s1.groupby("Team").Amount.mean().to_dict(), abs=0, rel=1e-15)
    assert [(r["Record ID"], r["Amount"], r["rank"]) for r in rows_of(got["top1"])] == top_with_ties(s1, "Amount", 3)
    assert [r["count"] for r in rows_of(got["hist1"])] == counts(s1.Amount, [0, 10, 35, 100], True)
    assert got["hist1"]["rows_used"] == int(s1.Amount.notna().sum()) == 8

    # state 2.1: Amount filled with the median of the WHOLE working data, Cost renamed Expense
    median = raw.Amount.median()
    assert median == 35
    s2 = raw.assign(Amount=raw.Amount.fillna(median))
    s2 = s2[s2.Cost > 1]
    assert by_group(got["avg2"]) == pytest.approx(s2.groupby("Team").Amount.mean().to_dict(), abs=0, rel=1e-15)
    assert [(r["Record ID"], r["Amount"], r["rank"]) for r in rows_of(got["top2"])] == top_with_ties(s2, "Amount", 3)
    assert [r["count"] for r in rows_of(got["hist2"])] == counts(s2.Amount, [0, 10, 35, 100], right=False)
    assert got["hist2"]["rows_used"] == 9
    assert got["scatter2"]["rows_used"] == 9

    # state 3.1: a derived column, with a non-terminating mean to prove no precision is lost
    s3 = s2.assign(Margin=s2.Amount - s2.Cost)
    expected = s3.groupby("Team").Margin.mean()
    assert by_group(got["margin3"]) == pytest.approx(expected.to_dict(), abs=0, rel=1e-15)
    assert by_group(got["margin3"])["A"] == (18 + 27 + 28) / 3
    assert [r["count"] for r in rows_of(got["hist3"])] == counts(s3.Margin, [0, 10, 25, 40], right=True)

    # undo returns to the filled/renamed data, redo to the derived column, reset to the original
    assert by_group(got["avg4"]) == by_group(got["avg2"])
    assert by_group(got["margin5"]) == by_group(got["margin3"])
    assert by_group(got["avg6"]) == by_group(got["avg1"]) and by_group(got["avg6"]) != by_group(got["avg2"])
    assert [r["count"] for r in rows_of(got["hist6"])] == [r["count"] for r in rows_of(got["hist1"])]


def test_historical_answers_differ_by_version_and_are_not_recomputed_on_the_final_data(journey):
    got = {label: result["results"][0] for (label, *_), result in zip(journey.w.live, journey.results, strict=True)}
    assert by_group(got["avg1"])["A"] == 27.5 and by_group(got["avg2"])["A"] == 30  # 0002 was missing, then 35
    assert [r["Record ID"] for r in rows_of(got["top1"])] == ["0003", "0006", "0008", "0009"]
    assert [r["Record ID"] for r in rows_of(got["top2"])] == ["0003", "0006", "0002", "0008", "0009"]  # leading zeros kept, ties in file order
    assert [r["rank"] for r in rows_of(got["top2"])] == [1, 1, 3, 3, 3]
    assert "Margin" not in json.dumps(got["avg6"]) and "Margin" in json.dumps(got["margin5"])


# ---- refusing a different input ----------------------------------------------------------------------
@pytest.mark.parametrize("variant", ["changed value", "unparseable"])
def test_a_different_source_is_refused_before_anything_is_computed(journey, variant):
    modified = {"changed value": RAW.replace(b"0003,B,40", b"0003,B,41"), "unparseable": b"\x00\xff\xfe not a table"}[variant]
    other = journey.tmp / f"other-{variant.replace(' ', '-')}.csv"
    other.write_bytes(modified)
    done = run_script(journey.folder, other)
    assert done.returncode != 0 and "SHA-256 differs" in done.stderr
    # Refusal precedes parsing (the unparseable file produces no import error) and no result is printed.
    assert done.stdout == "" and "IngestError" not in done.stderr


# ---- a role change is part of the version too ---------------------------------------------------------
def test_a_column_role_change_is_replayed_for_the_analyses_that_followed_it(tmp_path):
    raw = b"Record ID,Grade,Score\n" + b"".join(f"{i:04},{1 + i % 3},{10 + i * 1.5}\n".encode() for i in range(1, 16))
    w = Workspace(raw, "grades.csv")
    kinds = {c["name"]: c["kind"] for c in w.payload["overview"]["column_info"]}
    assert kinds["Grade"] == "numeric"
    w.payload = ok(client.post(w.path + "/roles", json={"roles": {"Grade": "categorical"}}))
    assert w.version == "1.2"
    result = w.ask("by_grade", "Average Score by Grade")
    data = tmp_path / "grades.csv"
    data.write_bytes(raw)
    folder = unpack(w.export("analysis.zip").content, tmp_path / "bundle")
    (replayed,) = replay(folder, data)
    frame = pd.read_csv(io.BytesIO(raw), dtype={"Record ID": str})
    expected = frame.groupby(frame.Grade.astype(str)).Score.mean().to_dict()
    assert replayed["version"] == "1.2" and replayed["results"][0]["table"] == result["table"]
    # As a category the groups are listed by value, as a number by key: replaying without the role would reorder them.
    assert [r["group"] for r in rows_of(replayed["results"][0])] == [1, 3, 2] == frame.groupby("Grade").Score.mean().sort_values(ascending=False).index.tolist()
    assert {str(k): v for k, v in by_group(replayed["results"][0]).items()} == pytest.approx(expected, abs=0, rel=1e-15)
    client.delete(w.path)


# ---- a selected-column extract -------------------------------------------------------------------------
def test_selected_column_extract_is_checksummed_and_replays_with_its_cleaning(tmp_path):
    extract = b"Record ID,Team,Amount\n0007,A,5\n0008,A,\n0009,B,7\n0010,B,9\n0011,B,\n"
    w = Workspace(extract, "source.selected.csv", projected="true")
    recipe = ok(client.get(w.path + "/export/workflow.json"))
    assert recipe["dataset"]["projected"] is True and recipe["dataset"]["selected_columns"] == ["Record ID", "Team", "Amount"]
    assert recipe["dataset"]["sha256"] == hashlib.sha256(extract).hexdigest()
    w.filters({"column": "Team", "op": "eq", "value": "B"})
    w.ask("avg_b", "Average Amount by Team")
    w.clean(step("fill_missing", column="Amount", method="median"))
    w.ask("avg_b_filled", "Average Amount by Team")
    w.chart("hist", chart_type="histogram", x="Amount", bin_edges=[0, 8, 10], closed="right")
    w.ask("top", "Top 2 records by Amount")

    folder = unpack(w.export("analysis.zip").content, tmp_path / "bundle")
    data = tmp_path / "source.selected.csv"
    data.write_bytes(extract)
    results = replay(folder, data)
    frame = pd.read_csv(io.BytesIO(extract), dtype={"Record ID": str})
    b = frame[frame.Team == "B"]
    filled = b.assign(Amount=b.Amount.fillna(frame.Amount.median()))
    assert by_group(results[0]["results"][0]) == {"B": b.Amount.mean()} == {"B": 8.0}
    assert by_group(results[1]["results"][0]) == {"B": filled.Amount.mean()}
    assert [r["count"] for r in rows_of(results[2]["results"][0])] == counts(filled.Amount, [0, 8, 10], right=True)
    assert [(r["Record ID"], r["Amount"], r["rank"]) for r in rows_of(results[3]["results"][0])] == top_with_ties(filled, "Amount", 2)
    assert [r["Record ID"] for r in rows_of(results[3]["results"][0])] == ["0010", "0009", "0011"]  # leading zeros survive; 0011 ties 0009 at the filled median 7
    for recorded, (_, _, live) in zip(results, w.live, strict=True):
        assert recorded["results"][0]["table"] == live.get("table", live.get("result", {}).get("table"))

    # The checksum is checked: the extract that was analysed is the only input that is accepted, never the full file.
    full = tmp_path / "full.csv"
    full.write_bytes(extract + b"0012,C,1\n")
    refused = run_script(folder, full)
    assert refused.returncode != 0 and "SHA-256 differs" in refused.stderr and refused.stdout == ""
    # The extract is not shipped in the ZIP: only the checksum and the selected column names are.
    with zipfile.ZipFile(io.BytesIO(w.export("analysis.zip").content)) as bundle:
        assert sorted(bundle.namelist()) == EXPECTED_MEMBERS and b"0010" not in b"".join(bundle.read(n) for n in bundle.namelist())
    client.delete(w.path)


# ---- populations: multi-step answers, chart-own filters, charts that ignore the global filters ------------
def test_each_analysis_replays_on_its_own_population(tmp_path):
    w = Workspace()
    w.filters({"column": "Cost", "op": "gt", "value": 1})
    w.chart("all_rows", chart_type="bar", x="Team", y="Amount", agg="sum", use_global_filters=False)
    w.chart("own_filter", chart_type="bar", x="Team", y="Amount", agg="sum", filters=[{"column": "Team", "op": "ne", "value": "C"}])
    reply = ok(client.post(w.path + "/chat", json={"question": "Which team has the highest total Amount and what is its average Cost?", "allow_ai": False}))
    assert len(reply["more_results"]) == 1  # two steps in one answer, each replayed
    first = ok(client.get(w.path))["results"][0]
    again = ok(client.post(f"{w.path}/results/{first['id']}/recompute"))  # a recomputation is recorded too

    data = tmp_path / "source.csv"
    data.write_bytes(RAW)
    results = replay(unpack(w.export("analysis.zip").content, tmp_path / "bundle"), data)
    raw = source()
    filtered = raw[raw.Cost > 1]
    totals = lambda frame: frame.groupby("Team").Amount.agg(["sum", "size", "count"])
    expected = {"all_rows": totals(raw), "own_filter": totals(filtered[filtered.Team != "C"])}
    for recorded, name in ((results[0], "all_rows"), (results[1], "own_filter")):
        rows = {r["x"]: (r["value"], r["rows"], r["valid"]) for r in rows_of(recorded["results"][0])}
        assert rows == {t: (v["sum"], v["size"], v["count"]) for t, v in expected[name].iterrows()}
    best = totals(filtered)["sum"].idxmax()
    (top, mean_cost) = results[2]["results"]
    assert by_group(top) == {best: filtered[filtered.Team == best].Amount.sum()}
    assert rows_of(mean_cost)[0]["value"] == filtered[filtered.Team == best].Cost.mean()
    assert (top["table"], mean_cost["table"]) == (reply["result"]["table"], reply["more_results"][0]["table"])
    assert results[3]["results"][0]["table"] == again["table"] == results[0]["results"][0]["table"]
    recipe = w.export("workflow.json").json()
    assert [(o["kind"], (o["scope"] or {}).get("rows")) for o in recipe["operations"]] == [("chart", None), ("chart", 9), ("chat", 9), ("chart", None)]
    client.delete(w.path)


# ---- other input shapes and bounded recipes -------------------------------------------------------------
def test_a_workbook_with_a_structural_summary_row_replays_with_the_same_evidence(tmp_path):
    # Guards: replay removing structural rows before the operation, which changed rows_searched (6 vs 5) and refused the replay.
    from test_reliability import workbook_bytes
    raw = workbook_bytes()
    w = Workspace(raw, "fixture.xlsx")
    live = w.ask("avg", "Average Total Marks")
    assert live["evidence"]["rows_searched"] == 6 and live["evidence"]["structural_rows_excluded"] == 1
    data = tmp_path / "fixture.xlsx"
    data.write_bytes(raw)
    (replayed,) = replay(unpack(w.export("analysis.zip").content, tmp_path / "bundle"), data)
    result = replayed["results"][0]
    assert result["table"] == live["table"] and result["evidence"] == live["evidence"]
    totals = [27, 23, 27, 31, 0]  # the five students; the cached AVERAGE row is not a record
    assert rows_of(result)[0]["value"] == sum(totals[:4]) / 4 == 27.0  # Isaac's missing marks leave his total unavailable
    client.delete(w.path)
def test_recomputing_a_result_on_a_workbook_does_not_break_the_replay(tmp_path):
    from test_reliability import workbook_bytes
    raw = workbook_bytes()
    w = Workspace(raw, "fixture.xlsx")
    live = w.ask("avg", "Average Total Marks")
    saved = ok(client.get(w.path))["results"][0]
    again = ok(client.post(f"{w.path}/results/{saved['id']}/recompute"))
    assert again["result"]["evidence"] == live["evidence"]
    data = tmp_path / "fixture.xlsx"
    data.write_bytes(raw)
    assert len(replay(unpack(w.export("analysis.zip").content, tmp_path / "bundle"), data)) == 2
    client.delete(w.path)


def test_an_ambiguous_date_order_chosen_by_the_user_is_replayed(tmp_path):
    # Guards: replay reading dd/mm dates as mm/dd (or leaving them as text) because the date order was a session setting.
    pairs = [(1, 2), (3, 4), (5, 6), (2, 2), (4, 3), (7, 1), (6, 6), (1, 3)]
    raw = b"When,Sales\n" + b"".join(f"{d:02}/{m:02}/2026,{d * m}\n".encode() for d, m in pairs)
    w = Workspace(raw, "dates.csv")
    w.payload = ok(client.post(w.path + "/roles", json={"roles": {}, "date_formats": {"When": "dmy"}}))
    live = w.chart("monthly", chart_type="line", x="When", y="Sales", agg="sum", interval="month")
    data = tmp_path / "dates.csv"
    data.write_bytes(raw)
    (replayed,) = replay(unpack(w.export("analysis.zip").content, tmp_path / "bundle"), data)
    frame = pd.read_csv(io.BytesIO(raw))
    expected = frame.groupby(pd.to_datetime(frame.When, format="%d/%m/%Y").dt.to_period("M").dt.to_timestamp()).Sales.sum()
    got = {pd.Timestamp(r["x"]): r["value"] for r in rows_of(replayed["results"][0])}
    assert got == expected.to_dict() and replayed["results"][0]["table"] == live["table"] and len(got) == 5
    client.delete(w.path)


def test_a_recipe_trimmed_to_its_limit_still_replays_what_it_kept(tmp_path, monkeypatch):
    # Guards: dropping old entries without the versions the remaining ones need, or without saying so.
    from app import workflow
    monkeypatch.setattr(workflow, "MAX_RECORDS", 3)
    w = Workspace()
    for number in range(2):
        w.chart(f"before{number}", chart_type="bar", x="Team")
    w.clean(step("fill_missing", column="Amount", method="median"))
    for number in range(3):
        w.chart(f"after{number}", chart_type="histogram", x="Amount", bins=5)
    recipe = w.export("workflow.json").json()
    assert recipe["omitted_older_entries"] == 3 and len(recipe["operations"]) == 3  # two charts and the cleaning were dropped, and counted
    assert list(recipe["versions"]) == ["2.1"] and recipe["current_version"] == "2.1"
    data = tmp_path / "source.csv"
    data.write_bytes(RAW)
    results = replay(unpack(w.export("analysis.zip").content, tmp_path / "bundle"), data)
    kept = [live for _, _, live in w.live[-3:]]
    assert [r["results"][0]["table"] for r in results] == [live["table"] for live in kept]
    filled = source().Amount.fillna(35)
    counts_, edges = np.histogram(filled, bins=5)
    assert [r["count"] for r in rows_of(results[0]["results"][0])] == counts_.tolist()
    assert [r["bin_start"] for r in rows_of(results[0]["results"][0])] == pytest.approx(edges[:-1].tolist())
    client.delete(w.path)
