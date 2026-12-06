"""Audit of cleaning and of restoring a saved workspace.

Everything goes through the HTTP API. Expected values are computed with pandas from the synthetic
table in test_transforms (MARKS), never with application code. Each test says which failure it guards.
"""

import hashlib
import io
import json

import pandas as pd
import pytest

from app import cleaning, library, transforms
from app.ingest import parse_upload
from app.sessions import store
from test_api import client
from test_cleaning import Session
from test_reliability import post_chat
from test_transforms import MARKS, step, table
from test_workspace import recipe

LATE = 10 * 3600  # seconds; far beyond the session time-to-live


def csv_of(s) -> pd.DataFrame:
    """The working data as the user would download it, every cell as text."""
    raw = client.get(s.path + "/export/cleaned.csv").content
    return pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)


def state(s) -> dict:
    """Everything a user can observe of a session's data and settings."""
    payload = client.get(s.path).json()
    held = store.get(s.sid)
    return {"payload": {k: payload[k] for k in ("data_version", "schema_version", "overview", "scope", "cleaning", "results", "date_formats")},
            "rows": s.rows(), "csv": client.get(s.path + "/export/cleaned.csv").content, "df": held.df, "frame": held.df.copy(),
            "history": len(held.cleaning.history) if held.cleaning else 0}


def assert_unchanged(before, after):
    assert after["payload"] == before["payload"] and after["rows"] == before["rows"] and after["csv"] == before["csv"]
    assert after["df"] is before["df"]  # the very same working table, not a rebuilt equal one
    pd.testing.assert_frame_equal(after["frame"], before["frame"])


def kinds(payload) -> dict:
    return {c["name"]: (c["kind"], c["role_source"]) for c in payload["overview"]["column_info"]}


def terms(payload) -> list:
    """The conditions of the global filter (cleaning marks text values as matched exactly; that is not a change)."""
    return [{k: f[k] for k in ("column", "op", "value")} for f in payload["scope"]["filters"]]


def expect_refused(s, *steps, code="cannot_clean", match=""):
    response = s.preview(*steps)
    assert response.status_code == 422 and response.json()["error"]["code"] == code, response.text
    assert match in response.json()["error"]["message"]


# ---- previews and cancelled changes ------------------------------------------------------------------
def test_a_preview_or_cancelled_change_leaves_the_data_exactly_as_it_was():
    # Guards: a preview that writes into the session (rows, schema, scope, saved results or history).
    s = Session()
    client.post(s.path + "/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "South"}]})
    client.post(s.path + "/charts", json={"chart_type": "bar", "x": "Section"})
    before = state(s)
    shown = s.preview(step("filter_rows", filters=[{"column": "Quiz", "op": "ne", "value": 7}], action="remove"),
                      step("derive_column", name="Half", operation="scale", columns=["Quiz"], factor=0.5),
                      step("rename_column", column="Section", to="Group")).json()
    assert shown["after"]["rows"] == 3 and "Half" in json.dumps(shown) and shown["before"]["rows"] == 6
    assert_unchanged(before, state(s))
    assert len(store.get(s.sid).previews) == 1  # only a description waits; no table is held for it
    # A request that fails to preview leaves nothing behind either, and a cancelled preview is simply never applied.
    expect_refused(s, step("drop_duplicates"), step("rename_column", column="Nope", to="x"), match="Step 2")
    assert len(store.get(s.sid).previews) == 1
    assert_unchanged(before, state(s))
    # Applying something else invalidates the abandoned preview: it can never be applied late.
    s.apply(step("rename_column", column="Notes", to="Remark"))
    late = client.post(s.path + "/transforms/apply", json={"preview_id": shown["preview_id"], "acknowledge": True})
    assert late.status_code == 409 and late.json()["error"]["code"] == "stale_preview"
    assert "Half" not in s.rows()[0] and "Section" in s.rows()[0]


def test_an_applied_change_alters_only_this_sessions_working_data():
    # Guards: cleaning that mutates the imported table (so Undo/Reset cannot recover) or a neighbouring session.
    s, other = Session(), Session()
    reference = parse_upload("marks.csv", MARKS).df
    other_before = state(other)
    s.apply(step("fill_missing", column="Quiz", method="median"), step("derive_column", name="Sum", operation="sum", columns=["Quiz", "Project"]))
    held = store.get(s.sid)
    expected = table()
    expected["Quiz"] = expected["Quiz"].fillna(expected["Quiz"].median())
    expected["Sum"] = expected["Quiz"] + expected["Project"]
    working = csv_of(s)
    assert working["Quiz"].tolist() == [f"{v:g}" for v in expected["Quiz"]]
    assert working["Sum"].tolist() == ["" if pd.isna(v) else f"{v:g}" for v in expected["Sum"]]
    assert working["Roll No"].tolist() == expected["Roll No"].tolist()  # leading zeros survive
    pd.testing.assert_frame_equal(cleaning.base_frame(held.cleaning.source), cleaning.base_frame(reference), check_exact=True)
    assert held.cleaning.source is not held.df and held.cleaning.source["Quiz"].isna().sum() == 1
    assert_unchanged(other_before, state(other))
    assert s.payload["data_version"] == 2 and s.payload["cleaning"]["current"]["missing_cells"] == int(expected.isna().sum().sum()) == 2
    assert s.payload["cleaning"]["original"]["missing_cells"] == int(table().isna().sum().sum()) == 2


def test_stale_previews_and_buttons_are_refused_and_change_nothing():
    # Guards: applying a preview computed on data that has since changed (rename, roles, undo, redo).
    s = Session()
    waiting = s.preview(step("drop_duplicates")).json()["preview_id"]
    client.post(s.path + "/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "South"}]})
    assert client.post(s.path + "/transforms/apply", json={"preview_id": waiting, "acknowledge": True}).status_code == 200  # filters never limit cleaning
    assert len(csv_of(s)) == 5 and len(s.rows()) == 2  # five rows are kept; the global filter only limits what is shown
    again = client.post(s.path + "/transforms/apply", json={"preview_id": waiting, "acknowledge": True})
    assert again.status_code == 409  # a preview is used once
    s.payload = client.get(s.path).json()
    pending = s.preview(step("rename_column", column="Notes", to="Remark")).json()["preview_id"]
    undo_late = client.post(s.path + "/transforms/undo", json={"data_version": s.payload["data_version"] - 1})
    assert undo_late.status_code == 409 and undo_late.json()["error"]["code"] == "stale_data"
    s.history("undo")  # undo changes the data: the waiting preview was for the old data
    snapshot = state(s)
    stale = client.post(s.path + "/transforms/apply", json={"preview_id": pending, "acknowledge": True})
    assert stale.status_code == 409 and "Notes" in s.rows()[0] and "Remark" not in s.rows()[0]
    s.payload = client.get(s.path).json()
    assert client.post(s.path + "/transforms/redo", json={"data_version": snapshot["payload"]["data_version"] - 1}).status_code == 409
    assert_unchanged(snapshot, state(s))


def test_a_batch_whose_later_step_fails_leaves_the_working_state_intact(monkeypatch):
    # Guards: a half-applied multi-step batch (first step committed, second failed).
    s = Session()
    s.apply(step("drop_duplicates"))
    steps = [step("rename_column", column="Section", to="Group"), step("derive_column", name="Half", operation="scale", columns=["Quiz"], factor=0.5)]
    pending = s.preview(*steps).json()["preview_id"]
    before = state(s)
    real = transforms.OPERATIONS["derive_column"]

    def broken(df, params, guard):
        raise transforms.TransformError("the data cannot hold this")

    def crashing(df, params, guard):
        raise RuntimeError("unexpected")

    for failing, status in ((broken, 422), (crashing, 500)):
        monkeypatch.setitem(transforms.OPERATIONS, "derive_column", (failing, real[1]))
        failed = client.post(s.path + "/transforms/apply", json={"preview_id": pending, "acknowledge": True})
        assert failed.status_code == status, failed.text
        assert_unchanged(before, state(s))  # the rename that came first was not kept
        assert "Section" in s.rows()[0] and "Group" not in s.rows()[0]
    monkeypatch.setitem(transforms.OPERATIONS, "derive_column", real)
    assert client.post(s.path + "/transforms/apply", json={"preview_id": pending, "acknowledge": True}).status_code == 200  # the preview survived
    assert {"Group", "Half"} <= set(s.rows()[0]) and len(s.rows()) == 5


# ---- what each operation does -------------------------------------------------------------------------
@pytest.mark.parametrize("action,column,op,value", [
    ("remove", "Quiz", "ne", 7), ("keep", "Quiz", "ne", 7),          # != never matches a missing value
    ("keep", "Section", "eq", "South"), ("remove", "Section", "ne", "South"),  # "remove all but South" in both phrasings
])
def test_row_removal_with_not_equal_and_remove_all_but_follows_pandas_and_undoes(action, column, op, value):
    # Guards: != treating a missing value as "different", keep/remove inverted, undo not restoring removed rows.
    s = Session()
    original = s.rows()
    df = table()
    matched = df[column].notna() & ((df[column] != value) if op == "ne" else (df[column] == value))
    expected = df[~matched] if action == "remove" else df[matched]
    s.apply(step("filter_rows", filters=[{"column": column, "op": op, "value": value}], action=action))
    kept = s.rows()
    assert [r["Name"] for r in kept] == expected["Name"].tolist() and len(kept) == len(expected)
    assert csv_of(s)["Roll No"].tolist() == expected["Roll No"].tolist()
    assert s.payload["cleaning"]["current"]["rows"] == len(expected) and s.payload["overview"]["rows"] == len(expected)
    s.history("undo")
    assert s.rows() == original and s.payload["overview"]["rows"] == 6
    s.history("redo")
    assert s.rows() == kept


def test_missing_values_can_be_filled_dropped_or_left_and_always_come_back():
    # Guards: wrong fill statistic, a missing value silently filled by drop/convert, undo not restoring the gap.
    s = Session()
    df = table()
    s.apply(step("fill_missing", column="Quiz", method="median"))
    assert csv_of(s)["Quiz"].tolist() == [f"{v:g}" for v in df.Quiz.fillna(df.Quiz.median())] and s.payload["overview"]["missing_cells"] == 1
    s.apply(step("drop_missing", columns=["Project"]))
    assert csv_of(s)["Name"].tolist() == df[df.Project.notna()].Name.tolist()
    s.history("undo"), s.history("undo")
    assert [r["Quiz"] for r in s.rows()] == [None if pd.isna(v) else v for v in df.Quiz]
    assert s.payload["overview"]["missing_cells"] == 2 and s.payload["cleaning"]["history"] == []


def test_excluded_records_and_removed_columns_are_restored_by_undo():
    # Guards: a removed record or column that Undo cannot bring back with its values and role.
    s = Session()
    original = s.rows()
    s.apply(step("handle_outliers", column="Total Marks", action="remove", records=[4]))  # record 4 is source row 4: Ira Sen
    assert [r["Name"] for r in s.rows()] == [n for n in table().Name if n != "Ira Sen"]
    expect_refused(s, step("handle_outliers", column="Total Marks", action="remove", records=[99]), match="Record 99")
    s.apply(step("select_columns", columns=["Name", "Quiz"], mode="keep"))  # remove all but two columns
    assert list(s.rows()[0]) == ["Name", "Quiz"] and s.payload["overview"]["columns"] == 2
    expect_refused(s, step("select_columns", columns=["Name", "Quiz"], mode="remove"), match="At least one")
    s.history("undo"), s.history("undo")
    assert s.rows() == original and kinds(s.payload)["Roll No"][0] == "identifier"


def test_duplicate_and_clashing_names_are_refused_ignoring_case_and_spacing():
    # Guards: two columns with one name (which would make every later step ambiguous).
    s = Session()
    for clash in ("Section", "section", " SECTION ", "total marks"):
        expect_refused(s, step("rename_column", column="Quiz", to=clash), match="already exists")
        expect_refused(s, step("derive_column", name=clash, operation="sum", columns=["Quiz", "Project"]), match="already exists")
    expect_refused(s, step("rename_column", column="Quiz", to="Quiz"), match="same")
    expect_refused(s, step("rename_column", column="Quiz", to="  "), match="characters")
    assert client.get(s.path).json()["data_version"] == 1
    # Two columns that differ only in case cannot be created in one batch either: the second step sees the first.
    expect_refused(s, step("rename_column", column="Quiz", to="Score"), step("rename_column", column="Project", to="score"), match="Step 2")
    # After a rename the old name is free again.
    s.apply(step("rename_column", column="Section", to="Group"), step("derive_column", name="Section", operation="sum", columns=["Quiz", "Project"]))
    assert s.rows()[0]["Section"] == 25 and s.rows()[0]["Group"] == "North"
    # An upload with repeated headers is made unique on import, so cleaning can always address each column.
    twin = Session(b"a,a,b\n1,2,3\n4,5,6\n", "twin.csv")
    names = [c["name"] for c in twin.payload["overview"]["column_info"]]
    assert len(set(map(str.casefold, names))) == 3
    expect_refused(twin, step("rename_column", column=names[1], to=names[0]), match="already exists")
    assert twin.apply(step("rename_column", column=names[1], to="a2"))["overview"]["column_info"][1]["name"] == "a2"


def test_identifier_columns_are_protected_from_arithmetic_and_estimates():
    # Guards: averaging, summing or capping an identifier, which would invent or corrupt record keys.
    data = ("id,score\n" + "\n".join(f"{1000 + i},{i}" for i in range(30)) + "\n,5\n").encode()
    s = Session(data, "ids.csv")
    assert kinds(s.payload)["id"][0] == "identifier"
    before = state(s)
    for method in ("mean", "median"):
        expect_refused(s, step("fill_missing", column="id", method=method), match="identifies records")
    expect_refused(s, step("derive_column", name="X", operation="sum", columns=["id", "score"]), match="identifies records")
    expect_refused(s, step("handle_outliers", column="id", action="cap", lower=1005), match="identifies records")
    assert_unchanged(before, state(s))
    # Converting a code to a number is allowed only once the risk has been read.
    marks = Session()
    numeric = marks.preview(step("convert_type", column="Roll No", to="number")).json()
    assert any("identifies records" in risk for risk in numeric["risks"]) and any("start with a zero" in risk for risk in numeric["risks"])
    refused = client.post(marks.path + "/transforms/apply", json={"preview_id": numeric["preview_id"]})  # not acknowledged
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "needs_acknowledgement"
    assert csv_of(marks)["Roll No"].tolist() == table()["Roll No"].tolist() and client.get(marks.path).json()["cleaning"] is None
    # Leading-zero identifiers stay text through cleaning.
    marks.apply(step("drop_duplicates"))
    assert csv_of(marks)["Roll No"].tolist() == table().drop_duplicates()["Roll No"].tolist() == ["001", "002", "003", "004", "005"]
    expect_refused(marks, step("standardise_text", column="Roll No", case="upper"), match="identifies records")


# ---- undo, redo and reset ----------------------------------------------------------------------------
def test_undo_redo_and_reset_restore_values_roles_filters_and_schema():
    # Guards: history that restores rows but not the user's column roles, renamed filters or the schema.
    s = Session()
    client.post(s.path + "/roles", json={"roles": {"Quiz": "categorical"}})
    client.post(s.path + "/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "South"}]})
    s.payload = client.get(s.path).json()
    start = state(s)
    assert kinds(s.payload)["Quiz"] == ("categorical", "user") and start["payload"]["scope"]["rows"] == 3

    s.apply(step("fill_missing", column="Quiz", method="median"), step("rename_column", column="Quiz", to="Q"), step("rename_column", column="Section", to="Group"))
    s.apply(step("drop_duplicates"))
    versions = [start["payload"]["data_version"], s.payload["data_version"] - 1, s.payload["data_version"]]
    assert kinds(s.payload)["Q"] == ("categorical", "user") and "Quiz" not in kinds(s.payload)  # the role followed the rename
    assert s.payload["scope"]["filters"][0]["column"] == "Group" and s.payload["scope"]["rows"] == 2
    final = state(s)

    s.history("undo")  # only the duplicate is back
    assert len(csv_of(s)) == 6 and s.payload["scope"]["rows"] == 3 and kinds(s.payload)["Q"][1] == "user"
    s.history("undo")  # the rename and the fill are undone together
    undone = state(s)
    assert undone["rows"] == start["rows"] and undone["csv"] == start["csv"]
    assert kinds(s.payload) == kinds(start["payload"]) and terms(s.payload) == terms(start["payload"])
    assert s.payload["scope"]["rows"] == 3 and csv_of(s)["Quiz"].iloc[1] == ""  # the gap is a gap again
    assert s.payload["data_version"] > versions[2]  # every history step is a new data version, never a reused one
    assert s.payload["cleaning"]["redo"] == ["Fill 1 missing value of Quiz with the median (7)", "Rename Quiz to Q", "Rename Section to Group"]

    s.history("redo"), s.history("redo")
    assert s.rows() == final["rows"] and csv_of(s).equals(pd.read_csv(io.BytesIO(final["csv"]), dtype=str, keep_default_na=False))
    assert kinds(s.payload)["Q"] == ("categorical", "user") and s.payload["scope"]["rows"] == 2

    assert s.history("reset", confirm=True).status_code == 200
    reset = state(s)
    assert reset["rows"] == start["rows"] and reset["csv"] == start["csv"] and s.payload["cleaning"] is None
    assert kinds(s.payload) == kinds(start["payload"]) and terms(s.payload) == terms(start["payload"])
    assert s.payload["scope"]["rows"] == 3
    assert s.payload["data_version"] > undone["payload"]["data_version"]
    assert s.history("undo").json()["error"]["code"] == "nothing_to_undo" and s.history("redo").json()["error"]["code"] == "nothing_to_redo"
    assert s.history("reset", confirm=True).json()["error"]["code"] == "nothing_to_undo"


def test_a_role_lost_by_a_conversion_comes_back_with_undo():
    # Guards: undo dropping a user's role choice that a conversion had to set aside.
    s = Session()
    client.post(s.path + "/roles", json={"roles": {"Quiz": "numeric"}})
    s.payload = client.get(s.path).json()
    assert kinds(s.payload)["Quiz"] == ("numeric", "user")
    s.apply(step("convert_type", column="Quiz", to="text"))
    assert kinds(s.payload)["Quiz"][0] != "numeric" and s.rows()[0]["Quiz"] == "5"
    s.history("undo")
    assert kinds(s.payload)["Quiz"] == ("numeric", "user") and s.rows()[0]["Quiz"] == 5
    # The same when the column is removed rather than converted.
    client.post(s.path + "/roles", json={"roles": {"Quiz": "categorical"}})
    s.payload = client.get(s.path).json()
    s.apply(step("select_columns", columns=["Quiz"], mode="remove"))
    assert "Quiz" not in kinds(s.payload)
    s.history("undo")
    assert kinds(s.payload)["Quiz"] == ("categorical", "user") and s.rows()[0]["Quiz"] == 5


def test_saved_results_are_marked_with_the_version_that_produced_them_and_recompute_follows_the_data():
    # Guards: a saved answer silently presented as current after the data changed underneath it.
    s = Session()
    chart = client.post(s.path + "/charts", json={"chart_type": "bar", "x": "Section", "y": "Quiz", "agg": "mean"}).json()
    s.apply(step("drop_duplicates"), step("fill_missing", column="Quiz", method="constant", value=0))
    saved = {r["id"]: r for r in client.get(s.path).json()["results"]}[chart["id"]]
    assert saved["data_version"] == 1 and s.payload["data_version"] == 2
    again = client.post(f"{s.path}/results/{chart['id']}/recompute").json()
    working = table().drop_duplicates()
    working["Quiz"] = working["Quiz"].fillna(0)
    expected = working.groupby("Section").Quiz.mean()
    assert again["data_version"] == 2 and {r["x"]: r["value"] for r in again["table"]["rows"]} == pytest.approx(expected.to_dict())


# ---- restoring a saved workspace ----------------------------------------------------------------------
def saved_copy(payload) -> dict:
    """What the browser keeps: settings, confirmed batches and descriptions of results. No rows."""
    return {**recipe(payload), "cleaning": (payload["cleaning"] or {}).get("batches", []), "source_sha256": payload["source_sha256"]}


def history_titles(payload):
    return [item["titles"] for item in (payload["cleaning"] or {"history": []})["history"]]


def tables(payload):
    return [[r.get("result", r)["table"], *(m["table"] for m in r.get("more_results", []))] for r in payload["results"]]


def expire(s, how):
    """Make a session disappear the way real ones do: idle expiry, deletion or eviction."""
    held = store.get(s.sid)
    if how == "idle":
        held.last_access -= LATE
    elif how == "delete":
        assert client.delete(s.path).status_code == 200
    else:
        store._s.pop(s.sid)
    assert client.get(s.path).status_code == 404


@pytest.mark.parametrize("how", ["idle", "delete", "evicted"])
def test_an_uploaded_dataset_is_restored_with_its_history_and_analyses_after_the_session_is_gone(how):
    # Guards: a saved workspace that restores to different data, loses its history, or stores the dataset again.
    s = Session()
    s.apply(step("drop_duplicates"), step("fill_missing", column="Quiz", method="median"))
    s.apply(step("rename_column", column="Section", to="Group"))
    client.post(s.path + "/roles", json={"roles": {"Quiz": "categorical"}})
    client.post(s.path + "/filters", json={"filters": [{"column": "Group", "op": "eq", "value": "South"}]})
    client.post(s.path + "/charts", json={"chart_type": "bar", "x": "Group", "y": "Project", "agg": "sum"})
    post_chat(s.path, "Average Project by Group")
    before = client.get(s.path).json()
    working, held = csv_of(s), store.get(s.sid)
    sizes = (held.source_bytes, held.frame_bytes)
    saved = saved_copy(before)
    text = json.dumps(saved)
    assert "Dev Roy" not in text and "Maya Rao" not in text and "ok" not in saved["cleaning"][0][0]["params"].values()  # no dataset rows in the copy
    assert saved["source_sha256"] == hashlib.sha256(MARKS).hexdigest()

    expire(s, how)
    fresh = Session()  # the same file uploaded again
    assert s.sid not in store._s or how == "idle" and store.get(s.sid) is None
    restored = client.post(fresh.path + "/restore", json=saved).json()

    assert restored["skipped"] == []
    assert (restored["filename"], restored["source_sha256"], restored["source"]) == (before["filename"], before["source_sha256"], None)
    assert history_titles(restored) == history_titles(before) and restored["cleaning"]["batches"] == before["cleaning"]["batches"]
    assert restored["cleaning"]["original"] == before["cleaning"]["original"] and restored["cleaning"]["current"] == before["cleaning"]["current"]
    assert restored["scope"] == before["scope"] and kinds(restored) == kinds(before)
    assert tables(restored) == tables(before) and [r.get("question") for r in restored["results"]] == [r.get("question") for r in before["results"]]
    assert csv_of(fresh).equals(working)
    # Applied to the new session in place: one import plus one working table, as before, and no second session.
    again = store.get(fresh.sid)
    assert (again.source_bytes, again.frame_bytes) == sizes and again.cleaning.source is not again.df
    assert sum(1 for k in store._s if store._s[k].filename == "marks.csv" and k in (s.sid, fresh.sid)) == 1
    # Further history works on the restored session: undo goes back through the confirmed batches.
    fresh.payload = restored
    fresh.history("undo")
    assert len(csv_of(fresh)) == 5 and "Group" not in csv_of(fresh).columns and "Section" in csv_of(fresh).columns
    client.delete(fresh.path)


def test_restoring_onto_a_different_file_or_a_changed_session_repeats_nothing():
    # Guards: replaying cleaning steps on data they were not made on (wrong rows, wrong values).
    s = Session()
    s.apply(step("drop_duplicates"))
    saved = saved_copy(client.get(s.path).json())
    other = Session(MARKS.replace(b"Ana Dsa", b"Zed Ali"))
    result = client.post(other.path + "/restore", json=saved).json()
    assert result["cleaning"] is None and "not the one" in result["skipped"][0] and len(other.rows()) == 6
    used = Session()
    used.apply(step("rename_column", column="Notes", to="Remark"))
    result = client.post(used.path + "/restore", json=saved).json()
    assert "already been changed" in result["skipped"][0] and len(used.rows()) == 6 and "Remark" in used.rows()[0]
    missing = {**saved, "source_sha256": None}
    assert "not the one" in client.post(Session().path + "/restore", json=missing).json()["skipped"][0]


def test_a_catalogue_dataset_is_restored_from_the_library_not_from_stored_rows(monkeypatch):
    # Guards: a public dataset restored on a different version, losing its provenance, or copied into the saved workspace.
    entry = library.catalogue()["assessment-demo"]
    opened = client.post("/api/library/assessment-demo/sessions", json={})
    assert opened.status_code == 200, opened.text
    s = Session.__new__(Session)
    s.payload, s.sid = opened.json(), opened.json()["session_id"]
    s.path = f"/api/sessions/{s.sid}"
    assert s.payload["source"]["id"] == "assessment-demo" and s.payload["source"]["sha256"] == entry["sha256"]
    raw = pd.read_csv(library.DATA_DIR / entry["file"], dtype={"Record ID": str})
    s.apply(step("fill_missing", column="Quiz", method="median"), step("derive_column", name="Points", operation="sum", columns=["Quiz", "Project"]))
    client.post(s.path + "/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "North"}]})
    client.post(s.path + "/charts", json={"chart_type": "bar", "x": "Section", "y": "Points", "agg": "sum"})
    before = client.get(s.path).json()
    saved = saved_copy(before)
    saved["version"] = library.version(entry)
    assert "Maya" not in json.dumps(saved) and before["source_sha256"] == hashlib.sha256((library.DATA_DIR / entry["file"]).read_bytes()).hexdigest()

    expire(s, "idle")
    assert client.post("/api/library/assessment-demo/sessions", json={"version": "000000000000"}).json()["error"]["code"] == "dataset_version"
    reopened = client.post("/api/library/assessment-demo/sessions", json={"version": saved["version"]})
    assert reopened.status_code == 200
    fresh = Session.__new__(Session)
    fresh.payload, fresh.sid = reopened.json(), reopened.json()["session_id"]
    fresh.path = f"/api/sessions/{fresh.sid}"
    restored = client.post(fresh.path + "/restore", json={k: v for k, v in saved.items() if k != "version"}).json()
    assert restored["skipped"] == [] and restored["source"] == before["source"] and restored["source"]["version"] == library.version(entry)
    assert history_titles(restored) == history_titles(before) == [["Fill 1 missing value of Quiz with the median (8)", "Create Points = Quiz + Project"]]
    assert restored["scope"]["rows"] == 3 and tables(restored) == tables(before)
    points = (raw.Quiz.fillna(raw.Quiz.median()) + raw.Project)[raw.Section == "North"].sum()
    assert restored["results"][0]["table"]["rows"][0]["value"] == points == 78  # 27 + 27 + (8 filled + 16)
    assert not library._cache  # a bundled file is read from disk each time, never kept in memory or in the saved copy
    # Replaying the same changes on someone else's dataset is refused, not guessed.
    penguin = client.post("/api/library/iris/sessions", json={}).json()
    declined = client.post(f"/api/sessions/{penguin['session_id']}/restore", json=saved).json()
    assert "not the one" in declined["skipped"][0] and declined["cleaning"] is None
    for sid in (fresh.sid, penguin["session_id"]):
        client.delete(f"/api/sessions/{sid}")


def test_a_selected_column_extract_is_restored_on_the_same_extract_only():
    # Guards: a projected (selected-column) workspace restored onto a different extract or re-read as an ordinary file.
    extract = b'Record ID,Team,Amount\r\n"0007","A",5\r\n"0008","A",\r\n"","",""\r\n"0010","B",9\r\n'

    def open_extract(raw):
        response = client.post("/api/sessions", files={"file": ("chosen.selected.csv", raw)}, data={"projected": "true"})
        assert response.status_code == 200, response.text
        s = Session.__new__(Session)
        s.payload, s.sid = response.json(), response.json()["session_id"]
        s.path = f"/api/sessions/{s.sid}"
        return s

    s = open_extract(extract)
    assert s.payload["details"]["projected"] and s.payload["overview"]["rows"] == 4  # the all-empty record is a record
    s.apply(step("fill_missing", column="Amount", method="median"))
    client.post(s.path + "/filters", json={"filters": [{"column": "Team", "op": "eq", "value": "A"}]})
    client.post(s.path + "/charts", json={"chart_type": "bar", "x": "Team", "y": "Amount", "agg": "sum"})
    before = client.get(s.path).json()
    saved = saved_copy(before)
    assert saved["source_sha256"] == hashlib.sha256(extract).hexdigest()
    expire(s, "idle")

    fresh = open_extract(extract)
    restored = client.post(fresh.path + "/restore", json=saved).json()
    assert restored["skipped"] == [] and restored["details"]["selected_columns"] == ["Record ID", "Team", "Amount"]
    assert restored["overview"]["rows"] == 4 and history_titles(restored) == history_titles(before)
    assert tables(restored) == tables(before) == [[{"columns": ["x", "value", "rows", "valid"], "rows": [{"x": "A", "value": 12, "rows": 2, "valid": 2}]}]]
    assert csv_of(fresh)["Record ID"].tolist() == ["0007", "0008", "", "0010"]  # leading zeros and the blank record survive

    changed = open_extract(extract.replace(b",9", b",8"))
    declined = client.post(changed.path + "/restore", json=saved).json()
    assert "not the one" in declined["skipped"][0] and declined["cleaning"] is None


def test_a_restored_workspace_exports_a_workflow_that_replays_to_the_same_tables(tmp_path):
    # Guards: restoring (which re-applies cleaning and rebuilds results) recording versions the exported script cannot reproduce.
    from test_audit_replay import run_script, unpack
    s = Session()
    s.apply(step("drop_duplicates"), step("fill_missing", column="Quiz", method="median"))
    s.apply(step("rename_column", column="Section", to="Group"))
    client.post(s.path + "/filters", json={"filters": [{"column": "Group", "op": "eq", "value": "South"}]})
    client.post(s.path + "/charts", json={"chart_type": "bar", "x": "Group", "y": "Project", "agg": "sum"})
    post_chat(s.path, "Average Project by Group")
    saved = saved_copy(client.get(s.path).json())
    expire(s, "idle")
    fresh = Session()
    restored = client.post(fresh.path + "/restore", json=saved).json()
    assert restored["skipped"] == []
    recipe = client.get(fresh.path + "/export/workflow.json").json()
    assert [o.get("action", o["kind"]) for o in recipe["operations"]] == ["apply", "apply", "chart", "chat"]
    assert len(recipe["versions"][recipe["current_version"]]["batches"]) == 2
    data = tmp_path / "marks.csv"
    data.write_bytes(MARKS)
    folder = unpack(client.get(fresh.path + "/export/analysis.zip").content, tmp_path / "bundle")
    done = run_script(folder, data)
    assert done.returncode == 0, done.stderr
    replayed = [r["results"][0]["table"] for r in json.loads(done.stdout)]
    assert replayed == [t[0] for t in tables(restored)]
    south = table().drop_duplicates()
    south = south[south.Section == "South"]
    assert {r["x"]: r["value"] for r in replayed[0]["rows"]} == {"South": south.Project.sum()}  # the repeated Dev Roy row (28) is counted once
