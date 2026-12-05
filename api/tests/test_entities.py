"""Entity, value and column resolution on the synthetic student and sales tables."""

import pandas as pd
import pytest

from app.entities import is_slip, match_column, match_entity
from app.filters import NeedsChoice, filter_rows, resolve_filters, search_entity
from app.operations import run_operation
from app.profile import build_overview
from datasets import sales, students

STUDENTS, SALES = students(), sales()


@pytest.mark.parametrize("typed,expected,method", [
    ("Velora Fenwick", "VELORA KUMAR FENWICK", "ordered_tokens"),      # omitted middle name
    ("velora  kumar fenwick", "VELORA KUMAR FENWICK", "exact"),
    ("Velra Fenwick", "VELORA KUMAR FENWICK", "fuzzy_corrected"),      # dropped letter
    ("Fenwick Velora", "VELORA KUMAR FENWICK", "reordered_tokens"),
    ("Velra", "VELORA KUMAR FENWICK", "fuzzy_corrected"),
    ("Jose Alvarez", "José Álvarez", "contiguous_tokens"),          # accents
    ("Riya Dsouza", "Riya D'Souza", "contiguous_tokens"),           # apostrophe
    ("Riya D Souza", "Riya D'Souza", "compact"),
    ("M. I. Qureshi", "Mohammed Irfan Qureshi", "initials"),
    ("Sidharth Rao", "Siddharth Rao", "fuzzy_corrected"),          # missing doubled letter
    ("Priya Nair", "Priya Nair", "exact"),                          # not confused with Priyanka Nair
])
def test_a_clearly_intended_name_resolves(typed, expected, method):
    # A lone corrected word ("Velra") may be shown by a row search but is confirmed before it filters analyses.
    hits, found = match_entity(STUDENTS["Student Name"], typed, discovering=typed == "Velra")
    assert STUDENTS.loc[hits, "Student Name"].tolist() == [expected]
    assert found["status"] == "matched" and found["method"] == method


@pytest.mark.parametrize("typed,candidates", [
    ("V. Fenwick", ["VELORA KUMAR FENWICK", "Vidya Fenwick"]),
    ("Fenwick", ["VELORA KUMAR FENWICK", "Vidya Fenwick"]),
    ("Nair", ["Priya Nair", "Priyanka Nair"]),
])
def test_several_possible_people_are_listed_not_guessed(typed, candidates):
    _, found = match_entity(STUDENTS["Student Name"], typed)
    assert found["status"] == "ambiguous" and found["candidates"] == candidates


def test_a_changed_letter_is_only_suggested():
    hits, found = match_entity(STUDENTS["Student Name"], "Kiran Patil")
    assert not hits.any() and found["status"] == "suggestions" and found["candidates"][0] == "Kiran Patel"


@pytest.mark.parametrize("typed", ["Zephyr Quill", "21CS999", "Q"])
def test_unrelated_text_matches_nothing(typed):
    hits, found = match_entity(STUDENTS["Student Name"], typed)
    assert not hits.any() and found["status"] == "unmatched"


def test_duplicate_names_stay_separate_and_offer_identifiers():
    ov = build_overview(STUDENTS)
    result = run_operation("compare_entity", STUDENTS, ov, {"entity_column": "Student Name", "entity": "Aarav Mehta"})
    assert "table" not in result and result["resolution"]["matched_rows"] == 2
    records = result["resolution"]["records"]
    assert [(r["column"], r["value"]) for r in records] == [("Roll No", "21CS003"), ("Roll No", "21CS004")]
    assert len({r["detail"] for r in records}) == 2  # something besides the identifier separates them


def test_identifiers_are_never_corrected():
    ov = build_overview(STUDENTS)
    rows, found = search_entity(STUDENTS, ov, "Roll No", "21CS013 ")
    assert rows["Student Name"].tolist() == ["Rohan Das"] and found["method"] == "eq"
    for wrong in ("21CS999", "21CS01", "CS013"):
        rows, found = search_entity(STUDENTS, ov, "Roll No", wrong)
        assert rows.empty and found["status"] == "unmatched"


@pytest.mark.parametrize("typed,column", [
    ("projct", "Project"), ("midsm", "Midsem"), ("Atendance", "Attendance"), ("quizz", "Quiz"), ("sectoin", "Section"),
    ("student name", "Student Name"), ("studentname", "Student Name"), ("roll_no", "Roll No"), ("totals", "Total"),
])
def test_column_spelling(typed, column):
    assert match_column(typed, list(STUDENTS.columns))[0] == column


@pytest.mark.parametrize("typed", ["marks", "xyz", "id", "name of the thing"])
def test_unknown_columns_are_not_forced(typed):
    assert match_column(typed, list(STUDENTS.columns))[0] is None


@pytest.mark.parametrize("a,b,expected", [
    ("projct", "project", True), ("nroth", "north", True), ("marianaaa", "mariana", True),
    ("patil", "patel", False), ("karan", "kiran", False), ("north", "south", False),
])
def test_typing_slips(a, b, expected):
    assert is_slip(a, b) is expected


@pytest.mark.parametrize("column,typed,expected", [
    ("Customer", "Acme Crop", "Acme Corp"), ("Customer", "Stark", "Stark Industries"),
])
def test_filter_values_resolve_and_disclose_the_substitution(column, typed, expected):
    ov = build_overview(SALES)
    result = run_operation("aggregate", SALES, ov, {"target": "Revenue", "agg": "sum",
                                                    "filters": [{"column": column, "op": "eq", "value": typed}]})
    assert result["table"]["rows"][0]["value"] == pytest.approx(SALES.loc[SALES[column] == expected, "Revenue"].sum())
    assert expected in result["notes"][0] and result["params"]["filters"][0]["value"] == expected


@pytest.mark.parametrize("column,typed,expected", [("Region", "Nroth", "North"), ("Customer", "Globx", "Globex")])
def test_a_lone_misspelt_filter_value_is_confirmed_not_applied(column, typed, expected):
    with pytest.raises(NeedsChoice) as raised:
        resolve_filters(SALES, build_overview(SALES), [{"column": column, "op": "eq", "value": typed}])
    assert raised.value.candidates == [expected]


def test_exact_filters_and_ambiguous_values():
    ov = build_overview(STUDENTS)
    literal = [{"column": "Section", "op": "eq", "value": "Nroth", "exact": True}]
    assert filter_rows(STUDENTS, resolve_filters(STUDENTS, ov, literal)[0]).empty
    with pytest.raises(NeedsChoice) as raised:
        resolve_filters(STUDENTS, ov, [{"column": "Student Name", "op": "eq", "value": "Fenwick"}])
    assert raised.value.candidates == ["VELORA KUMAR FENWICK", "Vidya Fenwick"]


def test_large_vocabularies_skip_approximation_and_say_so():
    series = pd.Series([f"person {chr(97 + i % 26)}{i}" for i in range(12_000)])
    _, found = match_entity(series, "persn")
    assert found["method"] == "fuzzy_skipped"
