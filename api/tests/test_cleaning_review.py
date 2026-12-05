"""Defects found by an independent review of cleaning, kept as regressions. All data is synthetic."""

import json
import threading
import asyncio

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import main
from app.cleaning_intent import check_proposal, read
from app.main import app
from app.profile import build_overview
from app.transforms import run
from test_api import upload
from test_cleaning import Session
from test_reliability import post_chat
from test_transforms import step

client = TestClient(app)

ACCOUNTS = pd.DataFrame({
    "Status": ["Active", "Closed", "Active", "North"] * 6, "Region": ["North", "South", "East", "West"] * 6,
    "Cost": [20 + i * 9 for i in range(24)], "Revenue": [10 + i * 11 for i in range(24)], "Units": [1 + i % 5 for i in range(24)],
    "Pin": [100 + i for i in range(24)],
})
OVERVIEW = build_overview(ACCOUNTS)


def heard(question):
    return read(question, ACCOUNTS, OVERVIEW)


@pytest.mark.parametrize("question", [
    "remove all but the Active rows", "delete all rows but North ones", "keep all but the Active rows",
    "remove North rows but keep Active ones", "remove rows where Status differs from Active",
    "remove rows where Cost and Revenue are above 100", "remove rows where Cost or Revenue is above 100",
    "remove rows where Revenue / Units is above 100", "remove rows where Revenue is under 100 percent of Cost",
    "remove rows where total Revenue by Region is above 100",
])
def test_wording_the_local_reader_cannot_carry_whole_is_never_half_applied(question):
    found = heard(question)
    assert found["type"] != "steps", found


@pytest.mark.parametrize("question,op,value", [
    ("remove rows where Status != Active", "ne", "Active"), ("remove rows where Status <> Active", "ne", "Active"),
    ("remove rows where Status is not equal to Active", "ne", "Active"), ("remove rows where Revenue != 109", "ne", 109),
])
def test_written_inequalities_stay_negated(question, op, value):
    (found,) = heard(question)["steps"]
    (condition,) = found["params"]["filters"]
    assert (found["params"]["action"], condition["op"], condition["value"]) == ("remove", op, value)


@pytest.mark.parametrize("question", [
    "fill missing Status with Unknown where Region is North", "fill missing Status with the value from Region",
    "fill missing Status with Unknown and missing Region with Nowhere",
])
def test_a_condition_or_reference_is_never_written_into_the_gaps(question):
    assert heard(question)["type"] == "ask"


def test_quoted_fill_text_is_taken_literally_and_the_previous_one_needs_an_order():
    (found,) = heard('fill missing Status with "out of scope"')["steps"]
    assert found["params"]["value"] == "out of scope"
    assert "row order" in heard("fill missing Status with the previous one")["message"]


@pytest.mark.parametrize("question", ["rename Cost to Revenue, then standardise Revenue", "create a column Cost as Units times 2"])
def test_a_name_that_is_taken_is_refused_before_anything_else_reads_it(question):
    assert "already exists" in heard(question)["message"]


def ai(question, operation, **params):
    return check_proposal(question, [step(operation, **params)], ACCOUNTS, OVERVIEW)


def test_ai_proposals_must_keep_the_direction_and_the_columns_of_the_request():
    east = [{"column": "Region", "op": "eq", "value": "East"}]
    assert ai("remove only the East rows that look odd", "filter_rows", filters=east, action="keep")
    assert ai("remove only the East rows that look odd", "filter_rows", filters=east, action="remove") is None
    assert ai("get rid of the Units column please, it is junk", "select_columns", columns=["Units"], mode="keep")
    assert ai("get rid of the Units column please, it is junk", "select_columns", columns=["Revenue", "Cost"], mode="remove")
    assert ai("get rid of the Units column please, it is junk", "select_columns", columns=["Units"], mode="remove") is None
    assert ai("fill the gaps in Revenue sensibly using the median", "fill_missing", column="Cost", method="median")


def test_timestamps_keep_fractions_and_zones_in_text_and_csv():
    moments = pd.DataFrame({"at": pd.to_datetime(["2024-03-01T10:00:00.123+05:30", "2024-03-01T10:00:00.999+05:30"])})
    result, _ = run(moments, [step("convert_type", column="at", to="text")])
    assert result["at"].tolist() == ["2024-03-01 10:00:00.123000+05:30", "2024-03-01 10:00:00.999000+05:30"]
    assert not result.duplicated().any()
    s = Session(b"at,n\n2024-03-01T10:00:00.123456+05:30,1\n2024-03-02T11:00:00+05:30,2\n", "t.csv")
    s.apply(step("rename_column", column="n", to="m"))
    assert s.csv()["at"].iloc[0] == "2024-03-01 10:00:00.123456+05:30"
    reply = post_chat(s.path, "remove rows before 2025")
    assert reply["type"] in ("proposal", "decline")


def test_removing_a_value_keeps_whole_numbers_whole():
    result, _ = run(pd.DataFrame({"StudentNo": [101, 102, 999]}), [step("replace_values", column="StudentNo", replacements=[{"from": 999, "to": None}])])
    assert str(result["StudentNo"].dtype) == "Int64" and result["StudentNo"].tolist()[:2] == [101, 102]


def accounts():
    return Session(ACCOUNTS.to_csv(index=False).encode(), "accounts.csv")


def role(session, column):
    return next(c for c in session.payload["overview"]["column_info"] if c["name"] == column)["role"]


@pytest.mark.parametrize("change", [step("convert_type", column="Pin", to="text"), step("select_columns", columns=["Pin"], mode="remove")])
def test_undo_returns_the_role_a_change_removed(change):
    s = accounts()
    s.payload = client.post(s.path + "/roles", json={"roles": {"Pin": "identifier"}}).json()
    s.apply(change)
    s.history("undo")
    assert role(s, "Pin") == "identifier"
    guarded = s.preview(step("derive_column", name="x", operation="scale", columns=["Pin"], factor=2))
    assert guarded.status_code == 422 and "identifies records" in guarded.json()["error"]["message"]


def test_restore_sets_roles_on_the_columns_the_changes_leave():
    s = accounts()
    s.apply(step("convert_type", column="Pin", to="text"))
    s.payload = client.post(s.path + "/roles", json={"roles": {"Pin": "identifier"}}).json()
    recipe = {"cleaning": s.payload["cleaning"]["batches"], "source_sha256": s.payload["source_sha256"], "roles": {"Pin": "identifier"}}
    fresh = accounts()
    restored = client.post(fresh.path + "/restore", json=recipe).json()
    fresh.payload = restored
    assert restored["skipped"] == [] and role(fresh, "Pin") == "identifier"


def test_restore_reads_dates_before_repeating_changes_even_if_a_role_only_fits_afterwards():
    data = b"When,Amt\n01/02/2026,1\n13/02/2026,x\n05/03/2026,3\n"
    steps = [[step("convert_type", column="Amt", to="number", invalid="missing")],
             [step("filter_rows", filters=[{"column": "When", "op": "lt", "value": "2026-03-01"}], action="keep")]]
    s = Session(data, "d.csv")
    restored = client.post(s.path + "/restore", json={"date_formats": {"When": "dmy"}, "roles": {"Amt": "numeric"},
                                                      "cleaning": steps, "source_sha256": s.payload["source_sha256"]}).json()
    assert restored["skipped"] == [] and restored["overview"]["rows"] == 2


def test_a_search_running_during_a_change_does_not_leave_stale_positions(monkeypatch):
    data = ("n,v\n" + "".join(f"k{i},{i}\n" for i in range(100))).encode()
    real, started, release, slow = main.search_entity, threading.Event(), threading.Event(), [True]

    def delayed(*args):
        found = real(*args)
        if slow and slow.pop():
            started.set()
            release.wait(10)
        return found
    monkeypatch.setattr(main, "search_entity", delayed)
    query = {"column": "n", "value": "k99", "match": "eq"}

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as c:
            sid = (await c.post("/api/sessions", files={"file": ("a.csv", data)})).json()["session_id"]
            base = f"/api/sessions/{sid}"
            first = asyncio.create_task(c.post(base + "/rows/search", json=query))
            while not started.is_set():
                await asyncio.sleep(0.01)
            found = (await c.post(base + "/transforms/preview", json={"steps": [step("filter_rows", filters=[{"column": "v", "op": "lt", "value": 50}], action="remove")]})).json()
            await c.post(base + "/transforms/apply", json={"preview_id": found["preview_id"], "acknowledge": True})
            release.set()
            await first
            return await c.post(base + "/rows/search", json=query)
    after = asyncio.run(go())
    assert after.status_code == 200 and after.json()["rows"] == [{"n": "k99", "v": 99}]


def test_text_that_cannot_be_encoded_is_refused_not_stored():
    s = accounts()
    for steps in ([step("rename_column", column="Pin", to="\ud800")], [step("fill_missing", column="\ud800", method="mean")]):
        body = json.dumps({"steps": steps})
        refused = client.post(s.path + "/transforms/preview", content=body, headers={"Content-Type": "application/json"})
        assert refused.status_code == 422
    recipe = json.dumps({"cleaning": [[step("rename_column", column="Pin", to="\ud800")]], "source_sha256": s.payload["source_sha256"]})
    restored = client.post(s.path + "/restore", content=recipe, headers={"Content-Type": "application/json"})
    assert restored.status_code in (200, 422) and client.get(s.path).status_code == 200
