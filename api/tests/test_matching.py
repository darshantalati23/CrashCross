"""One matching engine for row search, filters, charts and chat. All records are synthetic."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.entities import match_entity, suggest
from app.filters import NeedsChoice, filter_rows, resolve_filters, search_entity
from app.main import app
from app.profile import build_overview
from app.sessions import store
from datasets import sales, students, survey
from test_api import upload
from test_reliability import post_chat

client = TestClient(app)

GRADES = b"""Name,Roll No,Section,Product,Marks
Vishesh Kumar Shah,001,Section 2,Product Series 5,31
Vishesh Amar Patel,002,Section 25,Product Series 6,22
Maya Avani Rao,003,Section 3,Product Series 5,27
Maya Avani Rao,004,Section 2,Product Series 6,18
Jos\xc3\xa9 \xc3\x81lvarez,005,Section 3,Product Series 7,29
"""


def grades() -> tuple[str, str]:
    payload = upload("grades.csv", GRADES).json()
    return payload["session_id"], f"/api/sessions/{payload['session_id']}"


def table() -> tuple[pd.DataFrame, dict]:
    session = store.get(grades()[0])
    return session.df, session.overview


@pytest.mark.parametrize("typed,method", [
    ("vishesh kumar shah", "exact"), ("Vishesh Shah", "ordered_tokens"), ("vishesh shah", "ordered_tokens"),
    ("Shah Vishesh", "reordered_tokens"), ("Vishsh Shah", "fuzzy_corrected"), ("V. K. Shah", "initials"),
    ("Vishesh  Kumar-Shah", "contiguous_tokens"),
])
def test_matches_finds_one_person_however_the_name_is_typed(typed, method):
    rows, found = search_entity(*table(), "Name", typed, "smart")
    assert rows["Name"].tolist() == ["Vishesh Kumar Shah"]
    assert (found["status"], found["method"], found["value"], found["query"]) == ("matched", method, "Vishesh Kumar Shah", typed)


def test_accents_candidates_and_shared_names():
    df, ov = table()
    assert search_entity(df, ov, "Name", "jose alvarez", "smart")[0]["Roll No"].tolist() == ["005"]
    rows, found = search_entity(df, ov, "Name", "Vishesh", "smart")
    assert found["status"] == "ambiguous" and "value" not in found
    assert found["candidates"] == ["Vishesh Kumar Shah", "Vishesh Amar Patel"] and len(rows) == 2
    rows, found = search_entity(df, ov, "Name", "Maya Rao", "smart")  # one label, two different records
    assert rows["Roll No"].tolist() == ["003", "004"] and found["matched_rows"] == 2


def test_contains_and_starts_with_stay_literal_and_offer_suggestions_apart():
    df, ov = table()
    rows, found = search_entity(df, ov, "Name", "vishesh", "contains")
    assert len(rows) == 2 and found["method"] == "contains"
    rows, found = search_entity(df, ov, "Name", "Vishesh Shah", "contains")
    assert rows.empty and found["status"] == "suggestions" and found["candidates"] == ["Vishesh Kumar Shah"]
    rows, found = search_entity(df, ov, "Name", "Vishes", "starts_with")  # a common prefix returns every literal hit
    assert len(rows) == 2 and found["status"] == "matched"
    rows, found = search_entity(df, ov, "Name", "Vishsh Kum", "starts_with")
    assert rows.empty and found["candidates"][0] == "Vishesh Kumar Shah"
    assert suggest(df["Name"], "Kumar Vis", prefix=True) == []  # reordered words are not a prefix
    assert suggest(df["Name"], "Vi", prefix=True) == []


def test_exact_text_only_changes_nothing():
    df, ov = table()
    rows, found = search_entity(df, ov, "Name", "Vishsh Shah", "eq")
    assert rows.empty and found["status"] == "unmatched" and found["candidates"] == []
    assert search_entity(df, ov, "Name", "VISHESH KUMAR SHAH", "eq")[0]["Roll No"].tolist() == ["001"]


@pytest.mark.parametrize("column,typed,expected", [
    ("Section", "Section 2", ["Section 2"]), ("Section", "Sectoin 2", ["Section 2"]), ("Section", "Section 4", []),
    ("Section", "Sectoin", None), ("Product", "Prodct Series 5", ["Product Series 5"]), ("Product", "Product Series 8", []),
])
def test_numbers_inside_labels_are_never_changed(column, typed, expected):
    rows, found = search_entity(*table(), column, typed, "smart")
    if expected is None:  # the number was left out: several labels could be meant, so none is chosen
        assert found["status"] in ("suggestions", "ambiguous") and "value" not in found
    else:
        assert rows[column].unique().tolist() == expected


@pytest.mark.parametrize("labels,typed", [
    (["Section 25", "Section 3"], "Section 2"),     # a digit is not the "initial" of a longer number
    (["Unit 1 23"], "Unit 12 3"),                   # digits may not regroup across words
    (["Series 1000"], "Series 10"),                 # a repeated digit is not a held-down key
    (["Block B2"], "Block B3"),
])
def test_different_numbers_never_match(labels, typed):
    hits, found = match_entity(pd.Series(labels), typed)
    assert not hits.any() and found["candidates"] == []


def test_codes_keep_exact_semantics_whatever_the_role():
    df = pd.DataFrame({"Mobile": ["98765 43210", "91234 56789"], "Contact": ["jon@example.org", "john@example.org"],
                       "Roll No": ["21CS013", "21CS014"]})
    ov = build_overview(df)
    for column, typed in (("Mobile", "98765"), ("Contact", "jon@exmple.org"), ("Roll No", "21CS01")):
        rows, found = search_entity(df, ov, column, typed, "smart")
        assert rows.empty and found["method"] == "eq", column


def test_short_input_is_never_corrected():
    df, ov = table()
    for typed in ("Vi", "Mya", "Q"):
        assert search_entity(df, ov, "Name", typed, "smart")[1]["status"] == "unmatched"


def test_long_descriptions_are_searched_for_words_not_respelled():
    words = "the delivery arrived late because the courier could not find the building entrance"
    df = pd.DataFrame({"Comment": [f"{words} number {i}" for i in range(30)] + ["quick and friendly service from the whole team today thanks"]})
    ov = build_overview(df)
    rows, found = search_entity(df, ov, "Comment", "friendly team", "smart")
    assert len(rows) == 1 and found["method"] == "text_words"
    assert search_entity(df, ov, "Comment", "frendly servise", "smart")[1]["status"] == "unmatched"
    # A filter never swaps in a whole description for a phrase.
    filters = [{"column": "Comment", "op": "eq", "value": "friendly team"}]
    assert resolve_filters(df, ov, filters) == (filters, [])


def test_filters_substitute_one_clear_label_once_and_say_so():
    df, ov = table()
    resolved, notes = resolve_filters(df, ov, [{"column": "Name", "op": "eq", "value": "Vishsh Shah"}])
    assert resolved == [{"column": "Name", "op": "eq", "value": "Vishesh Kumar Shah", "exact": True}]
    assert notes == ["Matched “Vishsh Shah” to the Name value “Vishesh Kumar Shah”."]
    resolved, notes = resolve_filters(df, ov, [{"column": "Name", "op": "in", "value": ["Jose Alvarez", "Maya Rao"]}])
    assert resolved[0]["value"] == ["José Álvarez", "Maya Avani Rao"] and len(notes) >= 2


@pytest.mark.parametrize("op,typed,chosen_op", [("ne", "Vishsh Shah", "ne"), ("contains", "Vishsh Shah", "eq"),
                                               ("starts_with", "Vishsh Kum", "eq")])
def test_other_conditions_are_never_changed_without_a_choice(op, typed, chosen_op):
    df, ov = table()
    filters = [{"column": "Name", "op": op, "value": typed}]
    with pytest.raises(NeedsChoice) as asked:
        resolve_filters(df, ov, filters)
    chosen = asked.value.replace(filters, "Vishesh Kumar Shah")
    assert chosen == [{"column": "Name", "op": chosen_op, "value": "Vishesh Kumar Shah", "exact": True}]
    assert len(filter_rows(df, chosen)) == (4 if chosen_op == "ne" else 1)


def test_conditions_that_are_literal_already_stay_untouched():
    df, ov = table()
    for filters in ([{"column": "Name", "op": "contains", "value": "Vishesh"}], [{"column": "Name", "op": "ne", "value": "Maya Avani Rao"}],
                    [{"column": "Name", "op": "contains", "value": "Zzyzx"}]):
        assert resolve_filters(df, ov, filters) == (filters, [])
    _, notes = resolve_filters(df, ov, [{"column": "Name", "op": "ne", "value": "Zzyzx"}])
    assert "excludes nothing" in notes[0]


def test_one_value_of_a_list_can_be_chosen():
    df, ov = table()
    filters = [{"column": "Name", "op": "in", "value": ["Vishesh", "Maya Rao"]}]
    with pytest.raises(NeedsChoice) as asked:
        resolve_filters(df, ov, filters)
    chosen = asked.value.replace(filters, "Vishesh Amar Patel")
    assert chosen[0]["value"] == ["Vishesh Amar Patel", "Maya Rao"]
    assert resolve_filters(df, ov, chosen)[0][0]["value"] == ["Vishesh Amar Patel", "Maya Avani Rao"]


def test_global_and_chart_filters_offer_choices_and_keep_the_chosen_label():
    _, path = grades()
    for url, body in ((path + "/filters", {"filters": [{"column": "Name", "op": "contains", "value": "Vishsh"}]}),
                      (path + "/charts", {"chart_type": "bar", "x": "Section", "filters": [{"column": "Name", "op": "ne", "value": "Vishsh Shah"}]})):
        refused = client.post(url, json=body)
        error = refused.json()["error"]
        assert refused.status_code == 422 and error["code"] == "needs_choice" and error["choices"]
    assert client.get(path).json()["scope"] is None  # nothing was applied while the choice was open

    applied = client.post(path + "/filters", json={"filters": [{"column": "Name", "op": "eq", "value": "Vishsh Shah"}]}).json()["scope"]
    assert applied["description"] == "Name = Vishesh Kumar Shah" and applied["rows"] == 1
    assert applied["notes"][0].startswith("Matched “Vishsh Shah”")
    report = client.post(path + "/report", json={"depth": "quick"}).text
    assert "Name = Vishesh Kumar Shah" in report and "Matched “Vishsh Shah”" in report  # computed on the label, and disclosed


def test_a_saved_chart_is_not_reinterpreted_under_other_global_filters():
    _, path = grades()
    chart = client.post(path + "/charts", json={"chart_type": "bar", "x": "Section",
                                                "filters": [{"column": "Name", "op": "eq", "value": "Vishsh Shah"}]}).json()
    assert chart["spec"]["filters"] == [{"column": "Name", "op": "eq", "value": "Vishesh Kumar Shah", "exact": True}]
    # Without the settled label, the typed words would now resolve against the only rows left.
    client.post(path + "/filters", json={"filters": [{"column": "Roll No", "op": "eq", "value": "002"}]})
    again = client.post(f"{path}/results/{chart['id']}/recompute")
    assert again.json()["rows_used"] == 0 if again.status_code == 200 else again.status_code == 422


def test_chat_keeps_the_settled_name_for_recomputation_and_follow_ups():
    _, path = grades()
    reply = post_chat(path, "What did Vishesh Shah score?")
    assert reply["plan"]["params"]["entity"] == "Vishesh Kumar Shah" and reply["plan"]["params"]["match"] == "eq"
    assert reply["result"]["notes"][0] == "Matched “Vishesh Shah” to “Vishesh Kumar Shah”."


def test_chat_never_excludes_a_guessed_label():
    _, path = grades()
    asked = post_chat(path, "average Marks excluding Vishsh Shah")
    assert asked["type"] == "clarify" and asked["options"] == ["Vishesh Kumar Shah"]
    done = post_chat(path, "yes")
    assert done["plan"]["params"]["filters"] == [{"column": "Name", "op": "ne", "value": "Vishesh Kumar Shah", "exact": True}]
    assert done["result"]["table"]["rows"][0]["value"] == pytest.approx((22 + 27 + 18 + 29) / 4)


@pytest.mark.parametrize("question,rows", [("average Marks for Section 2", [2]), ("How many records are in Section 25?", [1])])
def test_chat_reads_a_numbered_label_that_starts_with_the_column_name(question, rows):
    _, path = grades()
    reply = post_chat(path, question)  # asking "average Marks for Section 2" used to recurse until the server failed
    assert reply["type"] == "answer" and reply["result"]["evidence"]["rows_matched"] == rows[0]


def test_an_absent_numbered_label_asks_which_one_exists():
    _, path = grades()
    asked = post_chat(path, "average Marks for Section 4")
    assert asked["type"] == "clarify" and set(asked["options"]) == {"Section 2", "Section 25", "Section 3"}


@pytest.mark.parametrize("build,column,typed,expected", [
    (students, "Student Name", "Fenwick Velora", "VELORA KUMAR FENWICK"), (students, "Section", "nroth", "North"),
    (sales, "Customer", "stark", "Stark Industries"), (sales, "Product", "Gadgett", "Gadget"),
    (survey, "City", "Rivertwn", "Rivertown"), (survey, "Plan", "plus", "Plus"),
])
def test_names_sales_and_survey_labels(build, column, typed, expected):
    df = build()
    rows, found = search_entity(df, build_overview(df), column, typed, "smart")
    assert rows[column].unique().tolist() == [expected] and found["value"] == expected


def test_paging_a_search_reuses_it_until_the_view_changes():
    data = ("Name,Score\n" + "".join(f"Person {chr(65 + i % 26)},{i}\n" for i in range(130))).encode()
    sid = upload("people.csv", data).json()["session_id"]
    base = f"/api/sessions/{sid}/rows/search"
    body = {"column": "Name", "value": "person", "match": "contains"}
    first = client.post(base, json=body).json()
    cached = store.get(sid).last_search
    second = client.post(base, params={"offset": 100, "limit": 50}, json=body).json()
    assert store.get(sid).last_search is cached  # the next page did not search again
    assert first["total"] == second["total"] == 130 and len(second["rows"]) == 30 and second["offset"] == 100
    assert second["rows"][0]["Score"] == 100
    client.post(f"/api/sessions/{sid}/filters", json={"filters": [{"column": "Score", "op": "lt", "value": 10}]})
    assert client.post(base, json=body).json()["total"] == 10
