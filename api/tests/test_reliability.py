"""Regressions use synthetic data with independently derived expectations."""

import csv
import io
import json
import math
import re
import statistics
import zipfile

import pandas as pd
import pytest
from openpyxl import Workbook

from app import chat
from app.ingest import IngestError, analysis_view, parse_upload
from app.operations import OpError, run_operation
from app.profile import build_overview, numeric_summary
from app.sessions import store
from test_api import _fake, client, upload


def workbook_bytes():
    book = Workbook()
    sheet = book.active
    for row in [
        ("Sr", "Roll No", "Student Name", "MCQ Marks", "Theory Marks", "Total Marks"),
        (1, "0001", "MAYA AVANI RAO", 5, 22, "=D2+E2"),
        (2, "0002", "Noah Park", 7, 16, "=D3+E3"),
        (3, "0003", "Julia Lima", 9, 18, "=D4+E4"),
        (4, "0004", "Sam Chen", 8, 23, "=D5+E5"),
        (5, "0005", "Isaac Cruz", None, None, "=D6+E6"),
        (None, None, None, None, None, "=AVERAGE(F2:F6)"),
    ]:
        sheet.append(row)
    book.create_sheet("Other")
    raw = io.BytesIO()
    book.save(raw)
    cached = io.BytesIO()
    scores = {"F2": 27, "F3": 23, "F4": 27, "F5": 31, "F6": 0, "F7": 21.6}
    with zipfile.ZipFile(raw) as original, zipfile.ZipFile(cached, "w") as out:
        for name in original.namelist():
            content = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                content = re.sub(rb'<c r="(F[2-7])"><f>([^<]+)</f><v\s*/></c>',
                                 lambda m: f'<c r="{m[1].decode()}"><f>{m[2].decode()}</f><v>{scores[m[1].decode()]}</v></c>'.encode(), content)
            out.writestr(name, content)
    return cached.getvalue()


def post_chat(path, question, **body):
    response = client.post(path + "/chat", json={"question": question, "allow_ai": False, **body})
    assert response.is_success, response.text
    return response.json()


def test_original_comparison_shape_followups_and_exports(monkeypatch):
    def deny_provider(*args):
        pytest.fail("Private workbook contents must stay on the local path")
    monkeypatch.setattr(chat, "_llm", deny_provider)
    payload = upload("fixture.xlsx", workbook_bytes()).json()
    path = f"/api/sessions/{payload['session_id']}"
    assert payload["overview"]["rows"] == 6
    assert payload["overview"]["kinds"]["identifier"] == ["Sr", "Roll No"]
    assert payload["details"]["structure"]["excluded_rows"][0]["row"] == 7
    original = client.get(path + "/rows").json()["rows"]
    assert original[-2]["Total Marks"] == 0 and original[-1]["Total Marks"] == 21.6
    question = "How good is the student Maya Rao in terms of performance relative to her classmates according to this data? Give statistics which you feel are appropriate."
    reply = post_chat(path, question, allow_ai=True)
    assert reply["type"] == "answer" and reply["provider"] == "local"
    result = reply["result"]
    assert result["facts"]["entity"] == "MAYA AVANI RAO" and result["facts"]["cohort_rows"] == 5
    assert result["evidence"]["structural_rows_excluded"] == 1
    assert result["resolution"]["method"] == "ordered_tokens"
    rows = result["table"]["rows"]
    expected = [([5, 7, 9, 8], 5), ([22, 16, 18, 23], 22), ([27, 23, 27, 31], 27)]
    for row, (values, target) in zip(rows, expected, strict=True):
        above = sum(value > target for value in values)
        assert row["target"] == target and row["reference_n"] == 4 and row["metric_missing"] == 1
        assert row["reference_mean"] == pytest.approx(statistics.mean(values))
        assert row["reference_median"] == statistics.median(values)
        assert row["reference_std"] == pytest.approx(statistics.stdev(values))
        assert row["rank"] == above + 1
        assert row["percentile"] == 100 * (sum(v < target for v in values) + values.count(target) / 2) / len(values)
    assert "rank 2 of 4 (tied)" in reply["explanation"]
    assert post_chat(path, "What about her MCQ marks?")["plan"]["params"]["columns"] == ["MCQ Marks"]
    assert post_chat(path, "Explain how to solve this in Python")["type"] == "decline"
    plotted = post_chat(path, "Show this graphically")
    assert plotted["result"]["figure"]["data"][0]["x"] == [12.5]
    filtered = post_chat(path, "Now exclude incomplete assessments")
    assert filtered["result"]["facts"]["cohort_rows"] == 4
    other = post_chat(path, "Do the same for Sam Chen")
    assert other["result"]["table"]["rows"][0]["target"] == 8
    exported = client.get(path + "/export/results.json").json()
    assert exported["results"][0]["result"]["table"]["rows"] == rows
    assert "Computation details" in client.get(path + "/export/report.html").text
    zipped = client.get(path + "/export/bundle.zip").content
    with zipfile.ZipFile(io.BytesIO(zipped)) as bundle:
        table = list(csv.DictReader(io.TextIOWrapper(bundle.open("tables/01_compare_entity.csv"))))
    assert [float(row["target"]) for row in table] == [5, 22, 27]


@pytest.mark.parametrize("query,method", [
    ("  MAYA AVANI RAO  ", "exact"), ("Maya Rao", "ordered_tokens"), ("M. A. Rao", "initials"),
    ("Rao, Maya", "reordered_tokens"), ("Ｍａｙａ Rao", "ordered_tokens"), ("Maya-Avani Rao", "contiguous_tokens"),
])
def test_rows_and_chat_share_entity_resolution(query, method):
    payload = upload("sample.csv", b"Name,id,Score\nMAYA AVANI RAO,0001,10\nAri Chen,0002,8\n").json()
    path = f"/api/sessions/{payload['session_id']}"
    rows = client.post(path + "/rows/search", json={"column": "Name", "value": query, "match": "smart"}).json()
    reply = post_chat(path, f"Compare {query.strip()} with peers")
    assert rows["resolution"]["method"] == reply["result"]["resolution"]["method"] == method
    assert rows["rows"][0]["id"] == "0001"


def test_ambiguous_and_fuzzy_decisions_are_structured():
    payload = upload("sample.csv", b"Name,id,Score\nMaya Avani Rao,001,11\nMaya Neel Rao,002,12\nSam Chen,003,17\n").json()
    path = f"/api/sessions/{payload['session_id']}"
    ambiguous = post_chat(path, "Compare Maya Rao with peers")
    assert ambiguous["type"] == "clarify" and len(ambiguous["options"]) == 2
    resolved = post_chat(path, ambiguous["question"], clarification_id=ambiguous["clarification_id"], choice=1)
    assert resolved["result"]["facts"]["entity"] == "Maya Neel Rao"
    stale = client.post(path + "/chat", json={"question": "choose", "clarification_id": ambiguous["clarification_id"], "choice": 1})
    assert stale.status_code == 409
    fuzzy = post_chat(path, "Compare Mayaa Rao with peers")
    assert fuzzy["type"] == "clarify" and "Maya Avani Rao" in fuzzy["options"]
    absent = post_chat(path, "Compare Zephyr Tann with peers")
    assert absent["type"] == "clarify" and "No matching entity" in absent["message"]


def test_unique_name_typo_and_mean_median_request_stay_local():
    payload = upload("sample.csv", b"Student Name,Roll No,Marks,Age\nMARIANA ISABEL SOTO,734512809,38,18\nBela Fisher,734512810,26,19\nAsh Kim,734512811,20,18\n").json()
    path = f"/api/sessions/{payload['session_id']}"
    question = "compare marianaaa's marks with the mena and mediana marks"
    reply = post_chat(path, question)
    result = reply["result"]
    assert reply["type"] == "answer" and reply["provider"] == "local"
    assert reply["question"] == question
    assert reply["plan"]["params"]["entity"] == result["params"]["entity"] == "MARIANA ISABEL SOTO"
    assert reply["plan"]["params"]["match"] == "eq"
    assert result["resolution"]["method"] == "fuzzy_corrected"
    assert "marianaaa" in result["notes"][0]
    metric, = result["table"]["rows"]
    assert (metric["target"], metric["reference_mean"], metric["reference_median"]) == (38, 28, 26)
    assert post_chat(path, "What about her marks?")["plan"]["params"]["entity"] == "MARIANA ISABEL SOTO"

    rows = client.post(path + "/rows/search", json={"column": "Student Name", "value": "marianaa", "match": "smart"}).json()
    assert rows["resolution"]["method"] == "fuzzy_corrected"
    assert rows["rows"][0]["Roll No"] == 734512809
    wrong_id = client.post(path + "/rows/search", json={"column": "Roll No", "value": "734512808", "match": "smart"}).json()
    assert wrong_id["total"] == 0
    weak_match = post_chat(path, "Compare marinaa's marks with mean marks")
    assert weak_match["type"] == "clarify" and weak_match["options"] == ["MARIANA ISABEL SOTO"]


def test_close_competing_names_require_confirmation():
    payload = upload("sample.csv", b"Student Name,Marks\nMariana Soto,38\nMariana Chen,26\n").json()
    path = f"/api/sessions/{payload['session_id']}"
    result = post_chat(path, "Compare marianaaa's marks with the mean and median marks")
    assert result["type"] == "clarify"
    assert set(result["options"]) == {"Mariana Soto", "Mariana Chen"}


def test_html_lookup_keeps_numeric_identifier_digits(monkeypatch):
    payload = upload("sample.csv", b"Student Name,Roll No,Marks\nMariana Soto,734512809,12000\nBela Fisher,734512810,9000\n").json()
    path = f"/api/sessions/{payload['session_id']}"
    _fake(monkeypatch, [json.dumps({"type": "plan", "operation": "lookup_rows",
                                   "params": {"entity_column": "Student Name", "entity": "Mariana", "columns": ["Marks"]}})])
    result = post_chat(path, "What did Mariana score?", allow_ai=True)["result"]
    assert result["column_roles"]["Roll No"] == "identifier"
    assert result["table"]["rows"][0]["Roll No"] == 734512809
    html = client.get(path + "/export/report.html").text
    assert "<td>734512809</td>" in html and "<td>12,000</td>" in html


def test_roles_filter_stability_and_exact_integer_ids():
    data = b'[{"Name":"A","account id":9007199254740992,"Code":1,"Reading":2},{"Name":"B","account id":9007199254740993,"Code":2,"Reading":5},{"Name":"B","Code":2,"Reading":5}]'
    payload = upload("test.json", data).json()
    path = f"/api/sessions/{payload['session_id']}"
    rows = client.post(path + "/rows/search", json={"column": "account id", "value": "9007199254740993", "match": "smart"}).json()
    assert rows["total"] == 1 and rows["rows"][0]["account id"] == "9007199254740993"
    assert post_chat(path, "Compare B with peers")["type"] == "clarify"
    roles = client.post(path + "/roles", json={"roles": {"Code": "numeric"}}).json()
    assert roles["schema_version"] == 2 and roles["overview"]["kinds"]["numeric"] == ["Code", "Reading"]
    session = store.get(payload["session_id"])
    assert run_operation("describe_column", session.df, session.overview, {
        "column": "Code", "filters": [{"column": "Name", "op": "eq", "value": "A"}],
    })["facts"]["kind"] == "numeric"


def test_invalid_sheet_and_iso_or_literal_ambiguous_inputs():
    with pytest.raises(IngestError, match="does not exist"):
        parse_upload("sample.xlsx", workbook_bytes(), "not a sheet")
    p = parse_upload("sample.csv", b"Date,Code,group,Amount\n03/04/2026,0001,NA,0\n05/06/2026,0002,(missing),\nDate,Code,group,Amount\n")
    assert p.details["import_audit"]["ambiguous_date_columns"] == ["Date"]
    assert p.df.iloc[0]["group"] == "NA" and p.df.iloc[0]["Code"] == "0001"
    assert len(p.df) == 3 and analysis_view(p.df)["Amount"].dtype.name == "Int64"


def test_statistics_handle_nulls_and_chart_matches_pooling():
    df = pd.DataFrame({"Group": ["A"] * 6 + ["B", "B", None, "(missing)", "C"], "Type": ["x"] * 5 + ["y", "x", "y", "x", "x", "y"],
                       "Reading": [0, 0, 0, 0, 0, 100, 30, 30, None, 0, None]})
    ov = build_overview(df)
    res = run_operation("group_aggregate", df, ov, {"group_by": "Group", "metrics": [
        {"agg": "sum", "target": "Reading"}, {"agg": "count_rows"}, {"agg": "count_valid", "target": "Reading"}]})
    rows = {row["group"]: row for row in res["table"]["rows"]}
    assert rows[None]["value_1"] is None and rows["(missing)"]["value_1"] == 0
    assert rows["C"]["value_2"] == 1 and rows["C"]["value_3"] == 0
    chart = run_operation("chart", df, ov, {"chart_type": "bar", "x": "Group", "y": "Reading", "color": "Type", "agg": "mean", "top_n": 1})
    assert {r["x"] for r in chart["table"]["rows"]} == {"B"}
    assert all(r["value"] == 30 for r in chart["table"]["rows"])
    assert numeric_summary(pd.Series([0] * 9 + [50]))["iqr_outliers"] == 1


def test_correlation_scope_filters_empty_cohort_and_constant_statistics():
    df = pd.DataFrame({"record id": list(range(8)), "Name": ["A"] + ["B"] * 7,
                       **{f"value{i}": [math.sin(j + i) for j in range(8)] for i in range(17)}})
    ov = build_overview(df)
    result = run_operation("correlation", df, ov, {})
    assert result["facts"]["columns_considered"] == 17 and "value16" in result["notes"][0]
    with pytest.raises(OpError, match="Identifiers"):
        run_operation("correlation", df, ov, {"columns": ["record id", "value0"]})
    result = run_operation("compare_entity", df, ov, {"entity_column": "Name", "entity": "A", "columns": ["value0"],
                            "filters": [{"column": "Name", "op": "eq", "value": "never"}]})
    assert result["table"]["rows"][0]["target"] == 0
    assert result["table"]["rows"][0]["rank"] is None and result["table"]["rows"][0]["reference_n"] == 0
    df["constant"] = 5
    result = run_operation("compare_entity", df, build_overview(df), {"entity_column": "Name", "entity": "A", "columns": ["constant"]})
    assert result["table"]["rows"][0]["z_score"] is None


def test_provider_failures_leave_local_operations_and_no_private_examples(monkeypatch):
    payload = upload("private-filename.csv", b"Name,Amount\nVery Private Entity,5\nAnother,8\n").json()
    path = f"/api/sessions/{payload['session_id']}"
    bad = {"type": "lookup_rows", "params": {"entity_column": "Name", "entity": "Very Private Entity"}}
    fake = _fake(monkeypatch, [json.dumps(bad), json.dumps(bad)])
    request = "How does the named record rank relative to its peers by amount?"
    reply = post_chat(path, request, allow_ai=True)
    assert reply["type"] == "decline" and "reference distribution" in reply["message"]
    assert len(fake.messages.calls) == 2  # one correction is requested, and it repeats no data either
    for call in fake.messages.calls:
        submitted = call["messages"][0]["content"]
        assert "Very Private Entity" not in submitted and "private-filename.csv" not in submitted
    monkeypatch.undo()
    assert post_chat(path, "Sum Amount")["explanation"] == "sum of Amount = 13."


def test_passive_session_check_does_not_extend_retention(monkeypatch):
    payload = upload().json()
    session = store.get(payload["session_id"], touch=False)
    initial = session.last_access
    assert client.get(f"/api/sessions/{session.id}").is_success
    assert session.last_access == initial
    session.last_access -= (payload["ttl_minutes"] + 1) * 60
    assert client.get(f"/api/sessions/{session.id}").json()["error"]["code"] == "session_not_found"
