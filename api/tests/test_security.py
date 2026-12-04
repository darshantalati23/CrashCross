"""Hostile uploads and requests, and what a provider or a log may see of the uploaded data."""

import io
import json
import logging
import time
import zipfile

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import main
from app.config import settings
from app.ingest import MAX_COLUMN_NAME, analysis_view, parse_upload
from app.privacy import mask_question, private_columns
from app.sessions import store
from app.util import MAX_RATE_KEYS, RateLimiter
from test_api import client, upload


@pytest.mark.parametrize("name, data, message", [
    ("deep.json", b"[" * 100_000 + b"]" * 100_000, "nested too deeply"),
    ("deep.jsonl", b'{"a":' * 50_000 + b"1" + b"}" * 50_000, "line 1: it is nested too deeply"),
    ("long.json", b'[{"a":' + b"9" * 10_000 + b"}]", "number too long"),
], ids=["deep array", "deep line", "long number"])
def test_hostile_json_is_refused_with_a_reason(name, data, message):
    reply = upload(name, data)
    assert reply.status_code == 422 and message in reply.json()["error"]["message"]


@pytest.mark.parametrize("data", [b'",' * 40_000, b"a,b\n" + b'\n"x' * 22_000, b"a,b\n" + b'," ' * 22_000],
                         ids=["quote pairs", "quoted lines", "spaced quotes"])
def test_unbalanced_quotes_cannot_stall_the_parser(data):
    started = time.perf_counter()
    assert upload("quotes.csv", data).status_code in (200, 422)
    assert time.perf_counter() - started < 10  # csv.Sniffer needed 40 to 80 seconds for these


@pytest.mark.parametrize("text, columns, delimiter", [
    ('name,notes\nA,"x; y; z"\nB,"p; q; r"\n', ["name", "notes"], "comma"),
    ("price;qty\n1,5;2\n2,25;3\n3,0;4\n", ["price", "qty"], "semicolon"),
    ("a|b|c\n1|2|3\n4|5|6\n", ["a", "b", "c"], "pipe"),
    ("a\tb\n1\t2\n", ["a", "b"], "tab"),
    ('only\n"first, with a comma"\nsecond\n', ["only"], "comma"),
])
def test_the_delimiter_is_the_one_that_splits_consistently(text, columns, delimiter):
    parsed = parse_upload("t.csv", text.encode())
    assert list(parsed.df.columns) == columns and parsed.details["delimiter"] == delimiter


@pytest.mark.parametrize("text", ["name,score\nAnn,90,\nBo,80,\n", "name,score\nAnn,90\nBo,80, \n", "\nname,score\nAnn,90,,\nBo,80\n"],
                         ids=["every row", "one row", "after a blank line"])
def test_trailing_delimiters_do_not_move_values_into_other_columns(text):
    assert parse_upload("t.csv", text.encode()).df.to_dict("records") == [{"name": "Ann", "score": 90}, {"name": "Bo", "score": 80}]


@pytest.mark.parametrize("text, row", [("a,b\n1,2,3,4\n5,6,7,8\n", 1), ("a,b\n1,2\n3,4,5\n", 2)], ids=["every row", "a later row"])
def test_rows_with_more_values_than_the_header_are_refused(text, row):
    reply = upload("t.csv", text.encode())
    assert reply.status_code == 422 and f"Data row {row} has more values" in reply.json()["error"]["message"]


def test_very_long_column_names_are_shortened():
    parsed = parse_upload("t.csv", ("x" * 5000 + ",b\n1,2\n").encode())
    assert len(parsed.df.columns[0]) == MAX_COLUMN_NAME


def test_a_body_without_a_declared_length_is_still_limited():
    def pieces():
        for _ in range(40):
            yield b"x" * 100_000

    reply = client.post("/api/sessions/none/chat", content=pieces(), headers={"content-type": "application/json"})
    assert reply.status_code == 413 and reply.json()["error"]["code"] == "too_large"


def test_uploads_are_limited_in_total_as_well_as_per_client(monkeypatch):
    monkeypatch.setitem(settings.__dict__, "upload_rate_total_per_min", 0)
    assert upload("a.csv", b"a\n1\n").status_code == 429


def test_unexpected_errors_are_logged_without_the_uploaded_values(monkeypatch, caplog):
    uploaded = " ".join(["Velora", "Fenwick"])  # built here, so the source line in a traceback does not spell it

    def broken(*_):
        raise KeyError(uploaded)

    monkeypatch.setattr(main, "parse_upload", broken)
    with caplog.at_level(logging.ERROR):
        reply = TestClient(main.app).post("/api/sessions", files={"file": ("a.csv", b"a\n1\n")},
                                          headers={"origin": "http://localhost:5173"})
    assert reply.status_code == 500 and reply.json()["error"]["code"] == "internal"
    assert reply.headers["access-control-allow-origin"] == "http://localhost:5173"  # the page can show the message
    assert "unhandled KeyError on /api/sessions" in caplog.text and "Velora" not in caplog.text


def test_a_workbook_that_expands_too_far_is_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/sharedStrings.xml", b" " * (51 * 1024 * 1024))
    reply = upload("expands.xlsx", buffer.getvalue())
    assert reply.status_code == 422 and "more than 50 MB" in reply.json()["error"]["message"]


@pytest.mark.parametrize("total", [3, "=A2+A3"], ids=["no formulas", "with a formula"])
def test_notes_under_a_workbook_table_are_flagged(total):
    book = Workbook()
    for row in [["Units", "Region"], [1, "North"], [2, "South"], [total, "East"], ["Source: finance team"]]:
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    structure = parse_upload("notes.xlsx", buffer.getvalue()).details["structure"]
    assert structure["rows_to_review"] == [{"row": 5, "reason": "Sparse text near the end resembles a note or footer."}]


@pytest.mark.parametrize("target, name, error", [
    (main, "parse_upload", MemoryError()),
    (pd, "read_csv", pd.errors.ParserError("Error tokenizing data. C error: out of memory")),
], ids=["raised by Python", "reported by the CSV parser"])
def test_running_out_of_memory_gets_a_clear_answer(monkeypatch, target, name, error):
    def exhausted(*_, **__):
        raise error

    monkeypatch.setattr(target, name, exhausted)
    reply = TestClient(main.app).post("/api/sessions", files={"file": ("a.csv", b"a\n1\n")})
    assert reply.status_code == 503 and reply.json()["error"]["code"] == "out_of_memory"


def test_space_is_freed_before_a_file_is_read(monkeypatch):
    first = upload("a.csv", b"a\n" + b"1\n" * 50_000).json()["session_id"]  # about 0.4 MB held
    monkeypatch.setitem(settings.__dict__, "session_memory_budget_mb", 0.5)
    assert upload("b.xlsx", b"not a zip").status_code == 422  # even a file that is then refused
    assert client.get(f"/api/sessions/{first}").status_code == 404


def test_the_rate_limiter_forgets_idle_keys_and_keeps_busy_ones():
    limiter = RateLimiter()
    assert limiter.allow("total", 2)
    for i in range(MAX_RATE_KEYS + 10):
        limiter.allow(f"client {i}", 5)
        if i % 1000 == 0:
            limiter.allow("total", 1_000)
    assert len(limiter._hits) <= MAX_RATE_KEYS and "total" in limiter._hits


PEOPLE = ('Student Name,Email,Phone,Student ID,Parent Notes,Marks\n'
          'Velora Fenwick,velora@mail.example,+44 7700 900123,S1001,"Asthma, inhaler",71\n'
          'Tamsin Okonjo,tamsin@mail.example,+44 7700 900456,S1002,Fee waived,64\n'
          'Bartholomew Quist,bq@mail.example,+44 7700 900789,S1003,None,58\n'
          'Anika Rao,anika@mail.example,+44 7700 900111,S1004,None,90\n')


@pytest.fixture(scope="module")
def people():
    session = store.get(upload("people.csv", PEOPLE.encode()).json()["session_id"])
    return analysis_view(session.df), session.overview


@pytest.mark.parametrize("question, secrets", [
    ("Compare Velora Fenwick with classmates on Marks", ["velora", "fenwick"]),
    ("compare velroa fenwick with the class", ["velroa", "fenwick"]),
    ("what are VELORA's marks?", ["velora"]),
    ("Is Tamsin better than Anika on marks?", ["tamsin", "anika"]),
    ("show marks for velora@mail.example and someone.else@private.example", ["mail.example", "private.example"]),
    ("who has phone +44 7700 900456?", ["7700", "900456"]),
    ("details of s1003", ["s1003"]),
])
def test_names_and_contact_details_in_a_question_are_masked(people, question, secrets):
    masked, labels = mask_question(question, *people)
    assert not any(secret in masked.lower() for secret in secrets), masked
    assert all(value in question for value in labels.values())


def test_a_misspelled_full_name_gets_one_placeholder(people):
    assert mask_question("compare velroa fenwick with the class", *people) == ("compare ENTITY_1 with the class",
                                                                               {"ENTITY_1": "velroa fenwick"})


def test_a_header_with_too_many_columns_is_refused_early():
    reply = upload("wide.csv", (",".join(["c"] * 50_000) + "\n").encode())
    assert reply.status_code == 422 and "columns; the limit" in reply.json()["error"]["message"]


def test_masking_leaves_the_rest_of_the_question_alone(people):
    question = "average marks above 5000000 by student name"
    assert mask_question(question, *people)[0] == question


def test_personal_and_free_text_columns_are_private(people):
    assert private_columns(*people) >= {"Student Name", "Email", "Phone", "Student ID", "Parent Notes"}
    assert "Marks" not in private_columns(*people)


def test_reports_without_charts_fetch_nothing_from_elsewhere():
    sid = upload("t.csv", b"a,b\n1,x\n2,y\n").json()["session_id"]
    assert "cdn.plot.ly" not in client.get(f"/api/sessions/{sid}/export/report.html").text
    client.post(f"/api/sessions/{sid}/charts", json={"chart_type": "bar", "x": "b"})
    assert "cdn.plot.ly" in client.get(f"/api/sessions/{sid}/export/report.html").text


def test_ai_interpretation_never_sends_values_of_private_columns(people, monkeypatch):
    from test_api import _fake

    sid = upload("people.csv", PEOPLE.encode()).json()["session_id"]
    fake = _fake(monkeypatch, ["ITEM_1 had 1 row."])
    reply = client.post(f"/api/sessions/{sid}/chat",
                        json={"question": "count of rows by Email", "allow_ai": True, "interpret": True}).json()
    sent = json.dumps([call["messages"] for call in fake.messages.calls])
    assert len(fake.messages.calls) == 1 and "ITEM_1" in sent and "mail.example" not in sent
    assert reply["interpretation"].endswith("had 1 row.") and "mail.example" in reply["interpretation"]  # restored here only
