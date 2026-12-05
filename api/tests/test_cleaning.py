"""Cleaning: previews, confirmed changes, history and everything that has to follow the working data.

Expected values are computed with pandas from the synthetic table below, independently of the application.
"""

import io
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import cleaning
from app.config import settings
from app.main import app
from app.profile import build_overview
from app.sessions import store
from app.transforms import run
from test_api import upload
from test_reliability import post_chat, workbook_bytes
from test_transforms import MARKS, step, table

client = TestClient(app)

class Session:
    def __init__(self, data=MARKS, name="marks.csv"):
        self.payload = upload(name, data).json()
        self.sid = self.payload["session_id"]
        self.path = f"/api/sessions/{self.sid}"

    def preview(self, *steps):
        return client.post(self.path + "/transforms/preview", json={"steps": list(steps)})

    def apply(self, *steps, acknowledge=True):
        found = self.preview(*steps)
        assert found.status_code == 200, found.text
        applied = client.post(self.path + "/transforms/apply", json={"preview_id": found.json()["preview_id"], "acknowledge": acknowledge})
        assert applied.status_code == 200, applied.text
        self.payload = applied.json()
        return self.payload

    def history(self, action, **body):
        response = client.post(f"{self.path}/transforms/{action}", json={"data_version": self.payload["data_version"], **body})
        if response.status_code == 200:
            self.payload = response.json()
        return response

    def rows(self):
        return client.get(self.path + "/rows", params={"limit": 200}).json()["rows"]

    def csv(self) -> pd.DataFrame:
        text = client.get(self.path + "/export/cleaned.csv").content
        return pd.read_csv(io.BytesIO(text), dtype=str, keep_default_na=False)


# ---- previews, history and the working data ---------------------------------------------------------
def test_a_preview_changes_nothing_and_shows_before_and_after():
    s = Session()
    found = s.preview(step("fill_missing", column="Quiz", method="median")).json()
    assert found["before"]["missing_cells"] == 2 and found["after"]["missing_cells"] == 1
    shown = found["steps"][0]["changed"]
    assert shown["before"]["rows"][0]["Quiz"] is None and shown["after"]["rows"][0]["Quiz"] == 7
    after = client.get(s.path).json()
    assert after["cleaning"] is None and after["data_version"] == 1 and after["overview"]["missing_cells"] == 2


def test_apply_undo_redo_and_reset_restore_real_data():
    s = Session()
    original = s.rows()
    s.apply(step("drop_duplicates"))
    s.apply(step("derive_column", name="Total", operation="sum", columns=["Quiz", "Project"]),
            step("rename_column", column="Section", to="Group"))
    changed = s.rows()
    expected = table().drop_duplicates()
    assert [r["Total"] for r in changed] == [None if pd.isna(v) else v for v in expected.Quiz + expected.Project]
    assert "Group" in changed[0] and len(changed) == 5
    state = s.payload["cleaning"]
    assert state["columns_added"] == ["Total"] and state["columns_renamed"] == {"Section": "Group"}
    assert (state["original"]["rows"], state["current"]["rows"]) == (6, 5)

    assert s.history("undo").status_code == 200
    assert "Group" not in s.rows()[0] and len(s.rows()) == 5
    assert s.history("redo").status_code == 200 and s.rows() == changed
    s.history("undo"), s.history("undo")
    assert s.rows() == original and s.payload["cleaning"]["history"] == [] and s.payload["cleaning"]["redo"]
    s.apply(step("fill_missing", column="Quiz", method="median"))  # a new change drops the abandoned branch
    assert s.payload["cleaning"]["redo"] == []
    assert s.history("redo").json()["error"]["code"] == "nothing_to_redo"
    assert s.history("reset").json()["error"]["code"] == "needs_confirmation"
    assert s.history("reset", confirm=True).status_code == 200
    assert s.payload["cleaning"] is None and s.rows() == original


def test_stale_previews_and_old_buttons_are_refused():
    s = Session()
    waiting = s.preview(step("drop_duplicates")).json()
    s.apply(step("rename_column", column="Notes", to="Remark"))
    late = client.post(s.path + "/transforms/apply", json={"preview_id": waiting["preview_id"]})
    assert late.status_code == 409 and late.json()["error"]["code"] == "stale_preview"
    waiting = s.preview(step("drop_duplicates")).json()
    client.post(s.path + "/roles", json={"roles": {"Quiz": "categorical"}})  # settings changed after the preview
    assert client.post(s.path + "/transforms/apply", json={"preview_id": waiting["preview_id"]}).status_code == 409
    old = client.post(s.path + "/transforms/undo", json={"data_version": 1})
    assert old.json()["error"]["code"] == "stale_data"
    assert client.post(s.path + "/transforms/apply", json={"preview_id": "invented"}).status_code == 409


def test_risks_need_acknowledgement_and_failed_batches_change_nothing():
    s = Session()
    found = s.preview(step("filter_rows", filters=[{"column": "Section", "op": "ne", "value": "South"}], action="remove")).json()
    assert any("more than half" in risk for risk in found["risks"]) is False
    found = s.preview(step("drop_duplicates", columns=["Name"])).json()
    refused = client.post(s.path + "/transforms/apply", json={"preview_id": found["preview_id"]})
    assert refused.json()["error"]["code"] == "needs_acknowledgement"
    failing = s.preview(step("drop_duplicates"), step("fill_missing", column="Nope", method="mean"))
    assert failing.status_code == 422 and failing.json()["error"]["message"].startswith("Step 2")
    assert client.get(s.path).json()["cleaning"] is None and len(s.rows()) == 6


def test_a_doubtful_label_in_a_removal_is_a_choice_and_an_unknown_one_is_refused():
    s = Session()
    asked = s.preview(step("filter_rows", filters=[{"column": "Section", "op": "eq", "value": "Soth"}], action="remove"))
    error = asked.json()["error"]
    assert error["code"] == "needs_choice" and error["choices"][0]["label"] == "South"
    chosen = s.preview(*error["choices"][0]["steps"]).json()
    assert chosen["after"]["rows"] == int((table()["Section"] != "South").sum())
    for op in ("eq", "ne"):
        refused = s.preview(step("filter_rows", filters=[{"column": "Section", "op": op, "value": "Atlantis"}], action="remove"))
        assert refused.status_code == 422 and "Atlantis" in refused.json()["error"]["message"]


def test_every_view_follows_the_working_data():
    s = Session()
    client.post(s.path + "/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "South"}]})
    chart = client.post(s.path + "/charts", json={"chart_type": "bar", "x": "Section", "y": "Total Marks", "agg": "sum"}).json()
    asked = post_chat(s.path, "average Total Marks")
    first = client.post(s.path + "/report", json={"depth": "quick"}).text
    s.apply(step("drop_duplicates"), step("rename_column", column="Section", to="Group"))

    scope = s.payload["scope"]  # the filter follows the renamed column and counts the remaining rows
    assert scope["filters"][0]["column"] == "Group" and scope["rows"] == 2
    expected = table().drop_duplicates()
    south = expected[expected.Section == "South"]
    again = post_chat(s.path, "average Total Marks")
    assert again["result"]["table"]["rows"][0]["value"] == pytest.approx(south["Total Marks"].mean())
    assert again["result"]["evidence"]["cleaned"] is True
    assert asked["result"]["table"]["rows"][0]["value"] != again["result"]["table"]["rows"][0]["value"]
    saved = {r["id"]: r for r in client.get(s.path).json()["results"]}
    assert saved[chart["id"]]["data_version"] == 1 and saved[chart["id"]]["spec"]["x"] == "Group"
    redrawn = client.post(f"{s.path}/results/{chart['id']}/recompute").json()
    assert redrawn["data_version"] == s.payload["data_version"]
    assert redrawn["table"]["rows"][0]["value"] == south["Total Marks"].sum()
    report = client.post(s.path + "/report", json={"depth": "quick"}).text
    assert report != first and "Data preparation" in report and "Rename Section to Group" in report and "cleaned data" in report
    export = client.get(s.path + "/export/results.json").json()
    assert export["data_preparation"][1] == "Rename Section to Group"
    s.apply(step("select_columns", columns=["Group"], mode="remove"))
    assert s.payload["scope"] is None and "cleared" in s.payload["warning"]


def test_conversation_context_does_not_survive_a_change():
    s = Session()
    post_chat(s.path, "average Quiz where Section is South")
    s.apply(step("filter_rows", filters=[{"column": "Section", "op": "eq", "value": "South"}], action="remove"))
    assert store.get(s.sid).memory.last is None
    reply = post_chat(s.path, "and the median?")
    assert reply["type"] != "answer"


def test_the_cleaned_csv_and_history_describe_the_working_data():
    s = Session()
    s.apply(step("drop_duplicates"), step("derive_column", name="Half", operation="scale", columns=["Quiz"], factor=0.5))
    out = s.csv()
    expected = table().drop_duplicates()
    assert out.columns.tolist() == [*table().columns, "Half"] and len(out) == len(expected)
    assert out["Roll No"].tolist() == expected["Roll No"].tolist() and out["Code"].tolist() == expected["Code"].tolist()
    assert out["Joined"].tolist() == expected["Joined"].tolist()
    assert out["Half"].iloc[0] == "2.5" and out["Quiz"].iloc[1] == ""
    assert out["Notes"].iloc[-1] == "'=SUM(A1)"  # a spreadsheet would otherwise run it
    log = client.get(s.path + "/export/history.json").json()
    assert log["dataset"]["sha256"] == s.payload["source_sha256"]
    assert [item["operation"] for item in log["batches"][0]["steps"]] == ["drop_duplicates", "derive_column"]


def test_structural_rows_stay_out_of_the_working_data_and_return_on_reset():
    s = Session(workbook_bytes(), "fixture.xlsx")
    imported = s.rows()
    s.apply(step("rename_column", column="Total Marks", to="Total"))
    assert len(s.rows()) == s.payload["overview"]["rows"] == len(imported) - 1  # the repeated header row is not data
    assert s.payload["overview"]["kinds"]["identifier"] == ["Sr", "Roll No"]
    s.history("undo")
    assert s.rows() == imported


def test_sessions_do_not_share_changes():
    a, b = Session(), Session()
    a.apply(step("drop_duplicates"))
    assert len(a.rows()) == 5 and len(b.rows()) == 6 and client.get(b.path).json()["cleaning"] is None
    token = a.preview(step("drop_duplicates", columns=["Name"])).json()["preview_id"]
    assert client.post(b.path + "/transforms/apply", json={"preview_id": token, "acknowledge": True}).status_code == 409


def test_saved_copies_repeat_changes_only_on_the_same_file():
    s = Session()
    s.apply(step("drop_duplicates"))
    s.apply(step("rename_column", column="Section", to="Group"))
    recipe = {"cleaning": s.payload["cleaning"]["batches"], "source_sha256": s.payload["source_sha256"],
              "roles": {"Group": "categorical"}, "filters": [{"column": "Group", "op": "eq", "value": "South"}],
              "results": [{"kind": "chart", "spec": {"chart_type": "bar", "x": "Group"}}]}
    fresh = Session()
    restored = client.post(fresh.path + "/restore", json=recipe).json()
    assert restored["skipped"] == [] and restored["overview"]["rows"] == 5 and restored["scope"]["rows"] == 2
    assert [h["titles"] for h in restored["cleaning"]["history"]] == [h["titles"] for h in s.payload["cleaning"]["history"]]
    other = Session(MARKS + b"Zed,009,East,1,1,2,2026-03-01,104,ok\n")
    changed = client.post(other.path + "/restore", json=recipe).json()
    assert changed["cleaning"] is None and "not the one" in changed["skipped"][0]
    tampered = {**recipe, "cleaning": [[step("drop_duplicates")], [step("exec", code="x")]], "filters": [], "results": [], "roles": {}}
    third = Session()
    out = client.post(third.path + "/restore", json=tampered).json()
    assert out["overview"]["rows"] == 5 and "change 2" in out["skipped"][0]


def test_history_and_memory_are_bounded(monkeypatch):
    monkeypatch.setattr(cleaning, "MAX_HISTORY", 2)
    s = Session()
    s.apply(step("rename_column", column="Notes", to="A"))
    s.apply(step("rename_column", column="A", to="B"))
    assert s.preview(step("rename_column", column="B", to="C")).json()["error"]["code"] == "history_full"
    held = store.get(s.sid)
    assert held.frame_bytes > held.source_bytes
    held_rows = s.rows()
    monkeypatch.setitem(settings.__dict__, "session_memory_budget_mb", 0)
    refused = s.history("undo")  # too little memory to rebuild: nothing is changed
    assert refused.status_code == 413 and refused.json()["error"]["code"] == "too_large_to_clean"
    monkeypatch.undo()
    assert s.rows() == held_rows


def test_a_failure_while_applying_leaves_the_previous_data(monkeypatch):
    s = Session()
    s.apply(step("drop_duplicates"))
    waiting = s.preview(step("rename_column", column="Notes", to="Remark")).json()

    def broken(*args):
        raise MemoryError
    monkeypatch.setattr("app.main.build_overview", broken)
    failed = client.post(s.path + "/transforms/apply", json={"preview_id": waiting["preview_id"]})
    monkeypatch.undo()
    assert failed.status_code == 503
    now = client.get(s.path).json()
    assert now["data_version"] == s.payload["data_version"] and len(now["cleaning"]["history"]) == 1
    assert "Notes" in s.rows()[0]


# ---- suggested fixes ------------------------------------------------------------------------------
def test_suggestions_name_only_problems_that_are_present_and_never_apply_themselves():
    s = Session()
    found = {item["id"]: item for item in client.get(s.path + "/cleaning").json()["recommendations"]}
    assert found["duplicates"]["affected"] == 1 and found["missing:Quiz"]["steps"][0]["params"]["method"] == "median"
    assert found["spaces:Section"]["affected"] == 1 and "written:Section" in found
    assert client.get(s.path).json()["cleaning"] is None  # listing suggestions changes nothing
    for item in found.values():  # every ready-made fix can be previewed as it stands
        if not item["needs_decision"]:
            assert s.preview(*item["steps"]).status_code == 200, item["id"]
    clean_file = Session(pd.DataFrame({"city": ["Pune", "Surat", "Rajkot"], "amount": [1, 2, 3]}).to_csv(index=False).encode(), "clean.csv")
    assert client.get(clean_file.path + "/cleaning").json()["recommendations"] == []


def test_similar_words_with_different_first_letters_are_never_proposed_for_merging():
    plans = pd.DataFrame({"Plan": ["early", "yearly", "monthly", "Monthly "] * 5, "n": range(20)})
    s = Session(plans.to_csv(index=False).encode(), "plans.csv")
    found = client.get(s.path + "/cleaning").json()["recommendations"]
    merged = [pair for item in found for st in item["steps"] for pair in st["params"].get("replacements", [])]
    assert len(merged) == 1 and {merged[0]["from"].strip().lower(), merged[0]["to"].lower()} == {"monthly"}


def test_suggestions_find_numbers_stored_as_text():
    prices = pd.DataFrame({"item": [f"a{i}" for i in range(20)], "price": [str(i) if i % 4 else "ask" for i in range(20)]})
    s = Session(prices.to_csv(index=False).encode(), "prices.csv")
    found = {item["id"]: item for item in client.get(s.path + "/cleaning").json()["recommendations"]}
    preview = s.preview(*found["number:price"]["steps"]).json()
    assert any("become missing" in risk for risk in preview["risks"])
