"""Audit of upload limits and of the selected-column ("projected") extract.

Everything here is generated in memory and deterministic. Expected values are derived independently of the
code under test (numpy, the csv module, or arithmetic written out in the test).

The production rate limiter (`app.util.limiter`) does not interfere: tests/conftest.py raises every rate limit
to 100000 per minute before the app is imported, which is how the other API tests run too.

Heavier cases carry a "HEAVY" comment. All of them finish in a few seconds; nothing asserts on time.
Set AUDIT_MEASURE_MEMORY=1 and run with `-s` to print peak Python allocation (tracemalloc, which slows
the run several times) next to the wall time of each measured upload.
"""

import csv
import io
import itertools
import os
import random
import time
import tracemalloc

import numpy as np
import pandas as pd
import pytest

from app import ingest
from app.config import settings
from test_api import client

MAX_UPLOAD = settings.max_upload_bytes  # 10 MiB = 10,485,760 bytes
SECRET = "SECRET-CELL-VALUE"

# The server's combined limit for an extract with this many columns: min(1,000,000 rows, 1,500,000 cells / columns).
ROW_LIMIT = {1: 1_000_000, 2: 750_000, 3: 500_000, 4: 375_000, 5: 300_000, 6: 250_000, 7: 214_285,
             10: 150_000, 15: 100_000, 20: 75_000}


# ---- helpers -------------------------------------------------------------------------------------------------
def measured(label, work):
    """Run `work`, print its wall time (and peak allocation when AUDIT_MEASURE_MEMORY=1). Never asserted."""
    memory = os.environ.get("AUDIT_MEASURE_MEMORY") == "1"
    if memory:
        tracemalloc.start()
    start = time.perf_counter()
    try:
        return work()
    finally:
        seconds = time.perf_counter() - start
        peak = ""
        if memory:
            peak = f", peak {tracemalloc.get_traced_memory()[1] / 2**20:.0f} MiB"
            tracemalloc.stop()
        print(f"[measure] {label}: {seconds:.1f} s{peak}")


def post(raw, name="x.csv", projected=True):
    data = {"projected": "true"} if projected else {}
    return client.post("/api/sessions", files={"file": (name, raw, "text/csv")}, data=data)


def refused(response, fragment):
    """A 422 with the reason named, no stack trace and no echo of the uploaded cells."""
    assert response.status_code == 422, response.text[:300]
    error = response.json()["error"]
    assert error["code"] == "invalid_file"
    assert fragment in error["message"], error["message"]
    assert "Traceback" not in response.text and SECRET not in response.text
    return error["message"]


def csv_cell(i, j):
    """Digit cells: the value depends on i % 10 only, which keeps big fixtures cheap to build."""
    return (i + 3 * j) % 10


def make_csv(rows, cols):
    header = ",".join(f"c{j}" for j in range(cols)) + "\n"
    block = ["\n".join(",".join(str(csv_cell(i, j)) for j in range(cols)) for i in range(10)) + "\n"]
    whole, rest = divmod(rows, 10)
    tail = "\n".join(",".join(str(csv_cell(i, j)) for j in range(cols)) for i in range(rest)) + ("\n" if rest else "")
    return (header + block[0] * whole + tail).encode()


def expected_column(rows, j):
    return (np.arange(rows) + 3 * j) % 10


def snapshot(df):
    """Column names, cell values (missing as None) and dtypes: what two imports must agree on."""
    return (list(df.columns), df.astype(object).where(df.notna(), None).values.tolist(), [str(t) for t in df.dtypes])


def both(raw):
    """The same bytes through the ordinary CSV importer and the selected-column importer."""
    return ingest.parse_upload("same.csv", raw), ingest.parse_upload("same.csv", raw, projected=True)


def forget(response):
    client.delete(f"/api/sessions/{response.json()['session_id']}")


# ---- PART A1: malformed JSON ---------------------------------------------------------------------------------
@pytest.mark.parametrize("name, raw, fragment", [
    ("a.json", b'[{"name":"' + SECRET.encode() + b'"},{"name":"x","a":', "Invalid JSON: Expecting value (line 1, column"),
    ("a.json", b'[{"a":1},{"a":', "Invalid JSON: Expecting value (line 1, column 15)."),
    ("a.json", b'{"data":[{"a":1},', "Invalid JSON"),
    ("a.jsonl", b'{"a":1}\n{"a":"' + SECRET.encode() + b'}\n', "Invalid JSON: Unterminated string starting at on line 2."),
    ("a.ndjson", b'{"a":1}\n{"a":2}\n{"a":\n', "on line 3."),
    ("a.jsonl", b'{"a":1}\n[1,2]\n', "Line 2 is not a JSON object."),
    ("a.json", b'{"a":1,"b":"' + SECRET.encode() + b'"}', "Unsupported JSON layout"),
    ("a.json", b'{"a":[1,2,3],"b":["' + SECRET.encode() + b'"]}', "Unsupported JSON layout"),  # unequal column arrays
    ("a.json", b'"' + SECRET.encode() + b'"', "Unsupported JSON layout"),
    ("a.json", b'[1,2,3]', "A JSON array must contain objects"),
    ("a.json", b'[]', "The JSON array is empty."),
    ("a.json", b'[{"a":1},{"b":2},3]', "A JSON array must contain objects"),
    ("a.json", b"[" * 200_000, "nested too deeply"),
    ("a.json", b'[{"a":' + b"9" * 5000 + b"}]", "number too long"),
    ("a.jsonl", b"\n\n  \n", "The file contains no JSON objects."),
], ids=lambda value: value[:24].decode("ascii", "replace") if isinstance(value, bytes) else str(value)[:40])
def test_malformed_json_is_refused_with_a_specific_message(caplog, name, raw, fragment):
    response = post(raw, name, projected=False)
    refused(response, fragment)
    assert SECRET not in caplog.text  # nothing the user uploaded reaches the server log


def test_a_truncated_array_message_names_only_the_position():
    message = refused(post(b'[{"a":1},{"a":', "a.json", projected=False), "Invalid JSON")
    assert message == "Invalid JSON: Expecting value (line 1, column 15)."


def test_a_selected_column_extract_must_be_a_csv_file():
    refused(post(b'[{"a":1}]', "a.json"), "Selected-column extracts must be CSV files.")
    response = client.post("/api/sessions", files={"file": ("a.csv", b"a\n1\n", "text/csv")},
                           data={"projected": "true", "sheet": "Sheet1"})
    refused(response, "Selected-column extracts must be CSV files.")


# ---- PART A2: byte, row, cell and column limits of a selected-column extract ----------------------------------
def test_health_advertises_the_limits_the_parser_enforces():
    projection = client.get("/api/health").json()["limits"]["projection"]
    assert projection == {"rows": 1_000_000, "cells": 1_500_000, "columns": 20}
    assert client.get("/api/health").json()["limits"]["max_upload_mb"] == 10 and MAX_UPLOAD == 10_485_760


def test_the_matrix_uses_the_combined_row_and_cell_limit():
    # 1 column is bound by the row cap (1,000,000 < 1,500,000 cells); every wider extract by the cell cap.
    for cols, rows in ROW_LIMIT.items():
        assert rows == min(1_000_000, 1_500_000 // cols)
        assert rows * cols <= 1_500_000 < (rows + 1) * cols or cols == 1


@pytest.mark.parametrize("cols", sorted(ROW_LIMIT))
def test_one_row_over_the_limit_is_refused_with_the_limit_in_the_message(cols):
    limit = ROW_LIMIT[cols]
    # HEAVY for cols=1 (1,000,001 records, 2 MB): refused in about a second, before pandas allocates anything.
    raw = make_csv(limit + 1, cols)
    assert len(raw) < MAX_UPLOAD  # so it is the row/cell budget that speaks, not the byte limit
    message = refused(post(raw), "The extract exceeds the limit of")
    assert message == f"The extract exceeds the limit of {limit:,} rows for {cols} selected columns."


@pytest.mark.parametrize("cols, rows", [
    (1, 200_000), (1, 500_000), (1, 1_000_000),     # HEAVY: one column, up to the 1,000,000-row cap
    (2, 750_000),                                   # HEAVY: two columns, 750,000 rows = 1,500,000 cells exactly
    (3, 500_000),                                   # HEAVY
    (6, 250_000), (7, 214_285),                     # HEAVY: the row limit for 6 and 7 columns
    (20, 75_000),
])
def test_exactly_at_the_limit_is_accepted_and_every_record_is_used(cols, rows):
    raw = make_csv(rows, cols)
    assert rows <= ROW_LIMIT[cols] and len(raw) < MAX_UPLOAD
    response = measured(f"{cols} columns x {rows:,} rows ({len(raw) / 2**20:.1f} MiB)", lambda: post(raw))
    assert response.status_code == 200, response.text[:300]
    body = response.json()
    sid = body["session_id"]
    assert body["overview"]["rows"] == rows and body["overview"]["columns"] == cols
    assert body["details"]["selected_columns"] == [f"c{j}" for j in range(cols)]
    assert body["details"]["import_audit"]["parsed_rows"] == rows
    # First and last records carry the values the generator wrote (not a truncated or shifted table).
    for offset in (0, rows - 1):
        row = client.get(f"/api/sessions/{sid}/rows?offset={offset}&limit=1").json()["rows"][0]
        assert row == {f"c{j}": csv_cell(offset, j) for j in range(cols)}
    # Every record counted: a bar chart of the first column against numpy's tally of the same values.
    drawn = client.post(f"/api/sessions/{sid}/charts", json={"chart_type": "bar", "x": "c0", "save": False}).json()
    counts = np.bincount(expected_column(rows, 0), minlength=10)
    assert {int(r["x"]): r["value"] for r in drawn["table"]["rows"]} == {v: int(n) for v, n in enumerate(counts) if n}
    assert drawn["rows_used"] == rows
    forget(response)


def test_one_column_over_the_column_limit_is_refused():
    for cols in (21, 25):
        refused(post(make_csv(3, cols)), "Select between 1 and 20 columns.")
    refused(post(b"\n1\n"), "Select between 1 and 20 columns.")  # an empty header names no column


def test_twenty_columns_are_the_most_an_extract_may_hold():
    assert post(make_csv(5, 20)).status_code == 200


def test_a_header_with_no_records_is_refused():
    refused(post(b"a,b\n"), "No data rows were found in the file.")


def test_the_byte_limit_is_exact_for_one_column():
    """1 column: at 1,000,000 rows the byte limit needs >= 10.49 bytes per record, so 1-character cells never reach it
    (1,000,000 x 2 bytes = 2 MB) and the row cap speaks first. Cells of 10 characters do reach it."""
    one_char = len(make_csv(1_000_000, 1))
    assert one_char == 3 + 2 * 1_000_000 and one_char < MAX_UPLOAD  # a 3-byte header, then 2 bytes per record
    assert MAX_UPLOAD / 1_000_000 > 10.48  # bytes per record needed for 1,000,000 rows to fill 10 MiB

    header = b"c\n"
    # 11 bytes per record; 1,000 distinct values repeated, so that building and profiling stay cheap.
    count = (MAX_UPLOAD - len(header)) // 11
    pool = b"".join(b"r%09d\n" % i for i in range(1000))
    body = pool * (count // 1000) + pool[:11 * (count % 1000)]
    spare = MAX_UPLOAD - len(header) - len(body)  # 8 bytes: one more record of 7 characters
    at_limit = header + body + b"x" * (spare - 1) + b"\n"
    assert len(at_limit) == MAX_UPLOAD
    rows = len(body) // 11 + 1
    assert rows == 953_251 < 1_000_000  # the byte limit binds before the row cap

    # HEAVY: a 10 MiB single column of 953,251 records.
    response = measured("1 column at exactly the byte limit", lambda: post(at_limit))
    assert response.status_code == 200, response.text[:300]
    assert response.json()["overview"]["rows"] == rows
    last = client.get(f"/api/sessions/{response.json()['session_id']}/rows?offset={rows - 1}&limit=1").json()["rows"][0]
    assert last == {"c": "x" * (spare - 1)}
    forget(response)

    over = at_limit + b"y"
    assert len(over) == MAX_UPLOAD + 1
    assert refused(post(over), "is larger than the 10 MB limit") == "The file is larger than the 10 MB limit."


def test_wide_cells_hit_the_byte_limit_before_the_row_limit():
    cols = 6
    header = ",".join(f"c{j}" for j in range(cols)).encode() + b"\n"
    record = 6 * 7 + 5 + 1  # six 7-character cells, five commas, a newline
    assert len(header) + record * ROW_LIMIT[cols] > MAX_UPLOAD  # 250,000 such records are about 11.4 MiB
    fits = (MAX_UPLOAD - len(header)) // record
    assert fits < ROW_LIMIT[cols]

    pool = b"".join(b"v%06d,v%06d,v%06d,v%06d,v%06d,v%06d\n" % ((i,) * 6) for i in range(1000))  # 1,000 distinct records

    def build(count):
        return header + pool * (count // 1000) + pool[:record * (count % 1000)]

    # HEAVY: about 10 MiB, 218,000+ records, six text columns.
    ok = build(fits)
    assert len(ok) <= MAX_UPLOAD
    response = measured(f"6 columns of 7-character cells, {fits:,} rows", lambda: post(ok))
    assert response.status_code == 200 and response.json()["overview"]["rows"] == fits
    forget(response)
    refused(post(build(fits + (MAX_UPLOAD - len(ok)) // record + 1)), "larger than the 10 MB limit")


def test_a_body_over_twice_the_limit_is_stopped_before_parsing():
    response = client.post("/api/sessions", files={"file": ("big.csv", b"x" * (21 * 1024 * 1024), "text/csv")})
    assert response.status_code == 413 and response.json()["error"]["code"] == "too_large"


def test_the_ordinary_importer_keeps_its_own_smaller_row_limit():
    assert settings.max_rows == 200_000
    ok = make_csv(200_000, 2)
    assert post(ok, projected=False).status_code == 200
    refused(post(make_csv(200_001, 2), projected=False), "more than 200,000 rows")
    # The same 200,001 records are fine as a selected-column extract (limit 750,000 for two columns).
    assert post(make_csv(200_001, 2)).status_code == 200


# ---- PART A3: details of the extract format ------------------------------------------------------------------
def test_duplicate_headers_keep_every_column_and_each_value_with_its_source_column():
    for header, names in [(b"a,a,a", ["a", "a.1", "a.2"]), (b"a,a,a.1", ["a", "a.2", "a.1"])]:
        parsed = ingest.parse_upload("s.csv", header + b"\n1,2,3\n4,5,6\n", projected=True)
        assert list(parsed.df.columns) == names  # pandas' own renaming; nothing is overwritten
        assert parsed.df.values.tolist() == [[1, 2, 3], [4, 5, 6]]
        assert snapshot(parsed.df) == snapshot(ingest.parse_upload("s.csv", header + b"\n1,2,3\n4,5,6\n").df)


@pytest.mark.xfail(strict=True, reason="Defect (ingest.py _tidy): pandas renames duplicate headers before _tidy sees them, "
                   "so the import audit and notes never say that 'a' became 'a.1'. Observed in both import modes.")
def test_renamed_duplicate_headers_are_disclosed():
    parsed = ingest.parse_upload("s.csv", b"a,a\n1,2\n", projected=True)
    assert parsed.details["import_audit"]["renamed_columns"]


def test_empty_and_unnamed_headers_become_column_n():
    parsed = ingest.parse_upload("s.csv", b"a,,b\n1,2,3\n", projected=True)
    assert list(parsed.df.columns) == ["a", "column_2", "b"]
    assert parsed.details["import_audit"]["renamed_columns"] == ["Unnamed: 1 → column_2"]


def test_the_order_of_the_selected_columns_is_preserved():
    parsed = ingest.parse_upload("s.csv", b"zeta,alpha,mid\nq,w,e\nr,t,y\n", projected=True)
    assert list(parsed.df.columns) == parsed.details["selected_columns"] == ["zeta", "alpha", "mid"]
    assert parsed.df.values.tolist() == [["q", "w", "e"], ["r", "t", "y"]]


@pytest.mark.parametrize("raw, rows", [
    (b'a,b\n"",""\n1,2\n,\n"",\n', 4),                  # empty in the middle and at the end, quoted or not
    (b'a,b\n,\n,\n,\n', 3),                              # every record empty
    (b'only\n""\n"x"\n""\n', 3),                         # one column: an empty record must be written as ""
])
def test_records_whose_every_value_is_empty_are_kept(raw, rows):
    parsed = ingest.parse_upload("s.csv", raw, projected=True)
    assert len(parsed.df) == rows == parsed.details["import_audit"]["imported_rows"]
    assert parsed.details["import_audit"]["empty_rows_omitted"] == 0
    response = post(raw)
    assert response.status_code == 200 and response.json()["overview"]["rows"] == rows
    total = client.get(f"/api/sessions/{response.json()['session_id']}/rows").json()
    assert total["total"] == rows
    # The ordinary importer drops entirely blank rows: that is the documented difference.
    ordinary = ingest.parse_upload("s.csv", raw) if rows == 4 else None
    if ordinary is not None:
        assert len(ordinary.df) == 1


@pytest.mark.parametrize("raw, row", [
    (b"a,b\n1,2\n3\n5,6\n", 2),            # a short record
    (b"a,b\n1,2,x\n", 1),                  # a surplus, non-empty value
    (b"a,b\n1,2\n3,4,\n", 2),              # a surplus, empty field: still a different width
    (b"a,b\n1,2\n\n3,4\n", 2),             # a blank line is a record of width 0
    (b"a,b\n1,2\n3,4\n\n", 3),             # ... also at the end (one final newline is fine, two are not)
    (b'a,b\n1,2\n "x,y",5\n', 2),          # a space before the quote makes it an unquoted field, so the record is 3 wide
])
def test_a_record_of_the_wrong_width_is_refused_naming_its_position(raw, row):
    message = refused(post(raw), "does not match the extract header")
    assert message == f"Data row {row:,} does not match the extract header."


@pytest.mark.parametrize("raw", [b"a,b\n1,2", b"a,b\n1,2\n", b"a,b\r\n1,2\r\n", b"a,b\r1,2\r"])
def test_the_final_line_terminator_is_optional(raw):
    assert ingest.parse_upload("s.csv", raw, projected=True).df.values.tolist() == [[1, 2]]


@pytest.mark.parametrize("raw", [b"a,b\n1,x\x00y\n", b"a\x00,b\n1,2\n", b"\x00a,b\n1,2\n"])
def test_a_null_character_is_refused(raw):
    refused(post(raw), "The selected columns contain a null character.")


def test_invalid_utf8_is_refused_without_echoing_cells():
    raw = b"a,b\n" + SECRET.encode() + b",\xff\n"
    message = refused(post(raw), "Could not read the UTF-8 CSV extract")
    assert "0xff" in message
    refused(post(b"a,b\n1,\xe9\n"), "Could not read the UTF-8 CSV extract")  # Windows-1252 is not accepted here


def test_an_unterminated_quote_is_refused():
    refused(post(b'a,b\n1,"' + SECRET.encode() + b"\n"), "Could not read the UTF-8 CSV extract: unexpected end of data")


def test_a_byte_order_mark_is_dropped():
    assert list(ingest.parse_upload("s.csv", b"\xef\xbb\xbfa,b\n1,2\n", projected=True).df.columns) == ["a", "b"]


ENDINGS = {"crlf": "\r\n", "lf": "\n", "cr": "\r"}


def with_endings(records, endings):
    """Join CSV records, ending record i with endings[i % len(endings)] (the last one too)."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    pieces = []
    for i, record in enumerate(records):
        out.seek(0), out.truncate()
        writer.writerow(record)
        pieces.append(out.getvalue()[:-1] + endings[i % len(endings)])
    return "".join(pieces).encode()


RECORDS = [["id", "note", "n"], ["0007", "plain", "1"], ["0008", "two\nlines", "2"], ["0009", "cr\rinside", ""],
           ["0010", 'crlf\r\ninside, "quoted"', "4"], ["0011", "", "5"], ["0012", "last", "6"]]


def test_crlf_lf_cr_and_mixed_record_endings_give_identical_frames():
    variants = {name: with_endings(RECORDS, [end]) for name, end in ENDINGS.items()}
    variants["mixed"] = with_endings(RECORDS, ["\r\n", "\n", "\r"])
    variants["mixed, no final terminator"] = variants["mixed"].rstrip(b"\r\n")
    frames = {name: ingest.parse_upload("s.csv", raw, projected=True).df for name, raw in variants.items()}
    reference = snapshot(frames["lf"])
    for name, frame in frames.items():
        assert snapshot(frame) == reference, name
    columns, rows, _ = reference
    assert columns == ["id", "note", "n"] and len(rows) == 6
    # Newlines inside quoted fields are data and survive exactly as written.
    assert [row[1] for row in rows] == ["plain", "two\nlines", "cr\rinside", 'crlf\r\ninside, "quoted"', None, "last"]
    assert [row[0] for row in rows] == ["0007", "0008", "0009", "0010", "0011", "0012"]


def test_a_round_trip_of_awkward_random_text_through_every_line_ending():
    """Property check against the csv module that wrote the file: 300 records over a hostile alphabet."""
    rng = random.Random(20261206)
    alphabet = ['a', 'Z', ' ', ',', '"', "'", "\n", "\r", ";", "|", "\t", "é", "日", "😀", "\\", "0", "-", "=", "<", "&"]
    cols = 4
    records = [[f"c{j}" for j in range(cols)]]
    for _ in range(300):
        records.append(["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 9))) for _ in range(cols)])
    records.append(["zz"] * cols)  # a plain word in every column keeps pandas from converting any column to numbers/dates
    expected = [[None if v == "" else v for v in record] for record in records[1:]]
    for name, endings in [("crlf", ["\r\n"]), ("lf", ["\n"]), ("cr", ["\r"]), ("mixed", ["\n", "\r\n", "\r"])]:
        parsed = ingest.parse_upload("s.csv", with_endings(records, endings), projected=True)
        assert snapshot(parsed.df)[1] == expected, name
        assert parsed.details["import_audit"]["parsed_rows"] == len(expected)


# ---- PART A4: the ordinary CSV importer and the extract agree on shared fixtures ------------------------------
SHARED = {
    "quoted multiline field": b'id,note\n1,"line one\nline two"\n2,plain\n',
    "quoted multiline field, CRLF": b'id,note\r\n1,"line one\r\nline two"\r\n2,plain\r\n',
    "embedded comma": b'who,n\n"Smith, J",5\nJones,6\n',
    "escaped quote": b'who,n\n"say ""hi""",7\n"""",8\n',
    "leading zero id": b"id,n\n0007,1\n0008,2\n0100,3\n",
    "empty cells": b"a,b,c\n1,,x\n,2,\n3,4,z\n",
    "trailing empty field": b"a,b,c\n1,2,\n3,4,\n",
    "all together": (b'id,who,note,n,flag\n0007,"Smith, J","a ""b""\nc",1,\n0008,,plain,,\n0009,Jones,"x,y",3,true\n'),
    "text that looks like other types": b"a,b\nNA,null\nNaN,None\n1e3,0x1F\n",
    "unicode": "a,b\ncafé,日本\n😀,naïve\n".encode(),
    "bom": b"\xef\xbb\xbfa,b\n1,2\n",
    "thousands separators": b'a,b\n"1,234",5\n"2,500",6\n',
}


@pytest.mark.parametrize("name", sorted(SHARED))
def test_ordinary_and_extract_imports_give_identical_values_order_and_types(name):
    ordinary, projected = both(SHARED[name])
    assert snapshot(ordinary.df) == snapshot(projected.df)
    for key in ("type_conversions", "leading_zero_columns", "renamed_columns", "large_integer_columns", "ambiguous_date_columns"):
        assert ordinary.details["import_audit"][key] == projected.details["import_audit"][key], key


def test_shared_fixture_values_are_what_the_file_says():
    parsed = ingest.parse_upload("s.csv", SHARED["all together"], projected=True)
    columns, rows, _ = snapshot(parsed.df)
    assert columns == ["id", "who", "note", "n", "flag"]
    assert rows == [["0007", "Smith, J", 'a "b"\nc', 1, None], ["0008", None, "plain", None, None],
                    ["0009", "Jones", "x,y", 3, True]]
    assert ingest.parse_upload("s.csv", SHARED["leading zero id"], projected=True).df["id"].tolist() == ["0007", "0008", "0100"]
    assert ingest.parse_upload("s.csv", SHARED["thousands separators"], projected=True).df["a"].tolist() == [1234, 2500]


@pytest.mark.parametrize("name", ["all together", "empty cells", "leading zero id"])
def test_the_two_uploads_show_the_same_rows_page_and_column_kinds(name):
    pages, kinds = [], []
    for projected in (False, True):
        response = post(SHARED[name], projected=projected)
        assert response.status_code == 200
        sid = response.json()["session_id"]
        pages.append(client.get(f"/api/sessions/{sid}/rows").json()["rows"])
        kinds.append([(c["name"], c["kind"], c["missing"]) for c in response.json()["overview"]["column_info"]])
    assert pages[0] == pages[1] and kinds[0] == kinds[1]


# Deliberate differences, asserted so that they stay documented.
def test_difference_the_ordinary_importer_reads_windows_1252_and_the_extract_does_not():
    raw = b"a,b\n1,caf\xe9\n"
    ordinary = ingest.parse_upload("s.csv", raw)
    assert ordinary.df["b"].tolist() == ["café"] and ordinary.details["encoding"] == "cp1252 (fallback)"
    with pytest.raises(ingest.IngestError, match="UTF-8"):
        ingest.parse_upload("s.csv", raw, projected=True)


def test_difference_utf16_is_accepted_by_the_ordinary_importer_only():
    raw = "a,b\n1,2\n".encode("utf-16")
    assert ingest.parse_upload("s.csv", raw).df.values.tolist() == [[1, 2]]
    with pytest.raises(ingest.IngestError, match="UTF-8"):
        ingest.parse_upload("s.csv", raw, projected=True)


def test_difference_short_records_are_padded_by_the_ordinary_importer_and_refused_by_the_extract():
    raw = b"a,b\n1\n3,4\n"
    assert snapshot(ingest.parse_upload("s.csv", raw).df)[1] == [[1, None], [3, 4]]
    with pytest.raises(ingest.IngestError, match="Data row 1 does not match"):
        ingest.parse_upload("s.csv", raw, projected=True)


def test_difference_an_empty_surplus_field_is_harmless_to_the_ordinary_importer_only():
    raw = b"a,b\n1,2,\n3,4,\n"
    assert ingest.parse_upload("s.csv", raw).df.values.tolist() == [[1, 2], [3, 4]]
    with pytest.raises(ingest.IngestError, match="Data row 1 does not match"):
        ingest.parse_upload("s.csv", raw, projected=True)


def test_difference_a_non_empty_surplus_value_is_refused_by_both_with_different_words():
    raw = b"a,b\n1,2,x\n"
    with pytest.raises(ingest.IngestError, match="more values than the header names"):
        ingest.parse_upload("s.csv", raw)
    with pytest.raises(ingest.IngestError, match="does not match the extract header"):
        ingest.parse_upload("s.csv", raw, projected=True)


def test_difference_blank_lines_and_blank_records():
    raw = b"a,b\n1,2\n\n3,4\n"
    assert ingest.parse_upload("s.csv", raw).df.values.tolist() == [[1, 2], [3, 4]]  # blank line skipped
    with pytest.raises(ingest.IngestError, match="Data row 2"):
        ingest.parse_upload("s.csv", raw, projected=True)
    blank = b'a,b\n1,2\n"",""\n3,4\n'
    assert len(ingest.parse_upload("s.csv", blank).df) == 2  # entirely blank rows are left out, and said so
    assert any("entirely blank row" in note for note in ingest.parse_upload("s.csv", blank).notes)
    assert len(ingest.parse_upload("s.csv", blank, projected=True).df) == 3  # kept: in an extract they are real records


def test_difference_the_extract_is_comma_separated_only():
    raw = b"a;b\n1;2\n"
    assert list(ingest.parse_upload("s.csv", raw).df.columns) == ["a", "b"]
    assert list(ingest.parse_upload("s.csv", raw, projected=True).df.columns) == ["a;b"]


def test_difference_repeated_header_rows_are_structure_for_the_ordinary_importer_only():
    raw = b"a,b\n1,2\na,b\n3,4\n"
    ordinary, projected = both(raw)
    assert ordinary.details["structure"]["excluded_rows"] and not projected.details["structure"]["excluded_rows"]
    assert len(ingest.analysis_view(ordinary.df)) == 2 and len(ingest.analysis_view(projected.df)) == 3


def test_difference_a_null_character_is_refused_by_both():
    # Defect fixed in ingest._parse_delimited: the ordinary importer used to load "x\0y" as "x" without a word.
    with pytest.raises(ingest.IngestError, match="null character"):
        ingest.parse_upload("s.csv", b"a,b\n1,x\x00y\n")
    with pytest.raises(ingest.IngestError, match="null character"):
        ingest.parse_upload("s.csv", b"a,b\n1,x\x00y\n", projected=True)
    refused(post(b"a,b\n1,x\x00y\n", projected=False), "null character")


def test_difference_the_row_limit_of_the_ordinary_importer_is_lower_than_the_extracts():
    assert settings.max_rows < ROW_LIMIT[2]  # 200,000 against 750,000 for two columns (checked end to end above)
