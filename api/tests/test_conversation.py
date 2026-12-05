"""Conversation memory and clarification replies, through the HTTP API with AI disabled.

The student table is synthetic (see datasets.py). Expected numbers come from pandas, not the app.
"""

import json

import pytest

from app.intent import revise
from app.memory import MAX_TURNS, Memory, interpret_reply
from app.sessions import store
from datasets import DATASETS, csv_bytes, students
from test_api import _fake, client, upload

S = students()
VELORA = "VELORA KUMAR FENWICK"


def session(name="students"):
    response = upload(f"{name}.csv", csv_bytes(name))
    assert response.status_code == 200, response.text
    return response.json()["session_id"]


def say(sid, question, **body):
    response = client.post(f"/api/sessions/{sid}/chat", json={"question": question, "allow_ai": False, **body})
    assert response.status_code == 200, response.text
    return response.json()


def compared(reply, entity, columns=None):
    assert reply["type"] == "answer" and reply["result"]["operation"] == "compare_entity", reply
    assert reply["result"]["facts"]["entity"] == entity
    if columns:
        assert [row["metric"] for row in reply["result"]["table"]["rows"]] == columns


def test_the_person_survives_unrelated_questions():
    sid = session()
    compared(say(sid, "Compare Velora Fenwick with classmates"), VELORA)
    assert say(sid, "Dataset overview")["result"]["operation"] == "overview"
    assert say(sid, "Which columns have the most missing values?")["result"]["operation"] == "missingness"
    reply = say(sid, "How did he perform in the project?")
    compared(reply, VELORA, ["Project"])
    expected = float(S.loc[S["Student Name"] == VELORA, "Project"].iloc[0])
    assert reply["result"]["table"]["rows"][0]["target"] == expected
    compared(say(sid, "and in quiz?"), VELORA, ["Quiz"])


def test_a_fragment_follows_the_latest_calculation_not_an_older_person():
    sid = session()
    compared(say(sid, "Compare Velora Fenwick with classmates"), VELORA)
    assert say(sid, "Average Total for Section North")["result"]["operation"] == "aggregate"
    reply = say(sid, "and for Section South?")
    assert reply["result"]["operation"] == "aggregate"
    assert reply["result"]["table"]["rows"][0]["value"] == pytest.approx(S.loc[S.Section == "South", "Total"].mean())


def test_a_value_the_column_lacks_is_questioned_not_ignored():
    sid = session()
    asked = say(sid, "Average Total for Section A")
    assert asked["type"] == "clarify" and "has no value" in asked["message"]
    reply = say(sid, asked["options"][0])
    expected = S.loc[S.Section == asked["options"][0], "Total"].mean()
    assert reply["result"]["table"]["rows"][0]["value"] == pytest.approx(expected)


def test_reset_and_new_sessions_carry_nothing_over():
    first, second = session(), session()
    compared(say(first, "Compare Velora Fenwick with classmates"), VELORA)
    for sid, question in ((second, "How did he do in the project?"), (first, "reset")):
        reply = say(sid, question)
        assert reply["type"] in ("clarify", "note") and VELORA not in json.dumps(reply)
    assert say(first, "How did he do in the project?")["type"] == "clarify"


def test_a_missing_person_is_asked_for_once_and_then_filled():
    sid = session()
    asked = say(sid, "How did he perform in the project?")
    assert asked["type"] == "clarify" and "Who" in asked["message"]
    compared(say(sid, "Priya Nair"), "Priya Nair", ["Project"])


@pytest.mark.parametrize("reply", ["the second one", "use the second option", "2"])
def test_options_can_be_chosen_in_words(reply):
    sid = session()
    asked = say(sid, "Compare V. Fenwick with classmates")
    assert asked["options"] == [VELORA, "Vidya Fenwick"]
    compared(say(sid, reply), "Vidya Fenwick")


@pytest.mark.parametrize("reply", ["Yes", "yes, use that instead"])
def test_a_single_clear_suggestion_is_accepted_with_yes(reply):
    sid = session()
    asked = say(sid, "Compare Kiran Patil with classmates")
    assert asked["type"] == "clarify" and "Did you mean “Kiran Patel”" in asked["message"]
    compared(say(sid, reply), "Kiran Patel")


def test_shared_names_are_told_apart_by_identifier():
    sid = session()
    asked = say(sid, "Compare Aarav Mehta with classmates")
    assert [option.split(" (")[0] for option in asked["options"]] == ["Roll No 21CS003", "Roll No 21CS004"]
    assert all("Section " in option for option in asked["options"])
    reply = say(sid, "21CS004")
    compared(reply, "Aarav Mehta")
    assert reply["result"]["table"]["rows"][0]["target"] == float(S.loc[S["Roll No"] == "21CS004", "Quiz"].iloc[0])
    # The follow-up keeps meaning the same record, not the shared name.
    follow = say(sid, "What about his midsem?")
    assert follow["result"]["table"]["rows"][0]["target"] == float(S.loc[S["Roll No"] == "21CS004", "Midsem"].iloc[0])


def test_an_unanswered_question_is_not_repeated_forever():
    sid = session()
    first = say(sid, "Compare V. Fenwick with classmates")
    assert say(sid, "yes")["options"] == first["options"]
    reply = say(sid, "yes")
    compared(reply, VELORA)
    assert "was assumed" in reply["result"]["notes"][0]


def test_a_new_question_replaces_an_open_one():
    sid = session()
    say(sid, "Compare V. Fenwick with classmates")
    assert say(sid, "Dataset overview")["result"]["operation"] == "overview"
    assert say(sid, "the second one")["type"] != "answer"


def test_unsupported_requests_offer_the_alternative_and_can_be_refused():
    sid = session("sales")
    offered = say(sid, "Predict next year's Revenue")
    assert offered["type"] == "clarify" and offered["options"][-1] == "No thanks"
    refused = say(sid, offered["question"], clarification_id=offered["clarification_id"], choice=1)
    assert refused["type"] == "decline" and "nothing was run" in refused["message"]
    again = say(sid, "Predict next year's Revenue")
    accepted = say(sid, "yes")
    assert accepted["result"]["figure"] and accepted["result"]["operation"] == "chart"
    assert again["clarification_id"] != offered["clarification_id"]


def test_changing_a_role_forgets_only_what_used_it():
    sid = session()
    compared(say(sid, "Compare Velora Fenwick with classmates on Quiz"), VELORA, ["Quiz"])
    assert client.post(f"/api/sessions/{sid}/roles", json={"roles": {"Attendance": "categorical"}}).status_code == 200
    compared(say(sid, "How did he perform in the project?"), VELORA, ["Project"])
    client.post(f"/api/sessions/{sid}/roles", json={"roles": {"Student Name": "text", "Attendance": "categorical"}})
    assert say(sid, "How did he perform in the project?")["type"] == "clarify"


def test_a_failed_ai_request_leaves_memory_untouched():
    sid = session()
    compared(say(sid, "Compare Velora Fenwick with classmates"), VELORA)
    before = store.get(sid).memory
    # No server key is configured in tests, so AI planning cannot start.
    failed = client.post(f"/api/sessions/{sid}/chat", json={"question": "Who deserves a scholarship?", "allow_ai": True})
    assert failed.status_code == 503
    assert store.get(sid).memory is before
    compared(say(sid, "and in quiz?"), VELORA, ["Quiz"])


def test_ai_planning_never_receives_names_or_filter_values(monkeypatch):
    sid = session()
    compared(say(sid, "Compare Velora Fenwick with classmates on Quiz"), VELORA)
    fake = _fake(monkeypatch, [json.dumps({"type": "clarify", "message": "Which measure?", "options": ["Quiz", "Total"]}),
                               json.dumps({"type": "plan", "operation": "describe_column", "params": {"column": "Total"}})])
    asked = client.post(f"/api/sessions/{sid}/chat", json={"question": "Who deserves a scholarship?", "allow_ai": True}).json()
    assert asked["options"] == ["Quiz", "Total"] and "clarification_id" not in asked
    reply = client.post(f"/api/sessions/{sid}/chat", json={"question": "Total", "allow_ai": True}).json()
    assert reply["result"]["operation"] == "describe_column"
    sent = [call["messages"][0]["content"] for call in fake.messages.calls]
    assert all("VELORA" not in text.upper() for text in sent)
    assert "Who deserves a scholarship? Clarification: Total" in sent[1]  # the original question is kept


def test_memory_is_bounded():
    memory = Memory()
    for i in range(MAX_TURNS * 3):
        memory.record(f"question {i}", [{"operation": "overview", "params": {}}], "x" * 1000)
    assert len(memory.turns) == MAX_TURNS and len(memory.turns[-1]["summary"]) == 300


@pytest.mark.parametrize("text,expected", [
    ("yes", ("unclear", None)), ("no thanks", ("cancel", None)), ("the last one", ("choose", 1)),
    ("karan", ("choose", 1)), ("Dataset overview", ("other", None)),
])
def test_reply_reading(text, expected):
    pending = {"options": ["Kiran Patel", "Karan Patel"], "plans": [{"type": "plan"}, {"type": "plan"}], "kind": "choice"}
    assert interpret_reply(pending, text) == expected


SALES = DATASETS["sales"]()


def value(reply):
    assert reply["type"] == "answer", reply
    return reply["result"]["table"]["rows"][0]["value"]


def grouped(reply):
    assert reply["type"] == "answer" and reply["result"]["operation"] == "group_aggregate", reply
    return {row["group"]: row["value"] for row in reply["result"]["table"]["rows"]}


def test_a_correction_changes_one_part_and_keeps_the_rest():
    sid, west = session("sales"), SALES[SALES["Region"] == "West"]
    say(sid, "Average units for East")
    assert value(say(sid, "no, I meant West")) == pytest.approx(west["Units"].mean())
    assert value(say(sid, "sorry, median not average")) == pytest.approx(west["Units"].median())
    assert value(say(sid, "I meant revenue")) == pytest.approx(west["Revenue"].median())
    assert value(say(sid, "actually for all regions")) == pytest.approx(SALES["Revenue"].median())


@pytest.mark.parametrize("text, expected", [
    ("no, I meant West", "and West"), ("actually, what is the total revenue?", "what is the total revenue?"),
    ("no more than 70", "no more than 70"), ("rather than East", "rather than East"), ("no thanks", "no thanks"),
])
def test_only_a_real_correction_is_rewritten(text, expected):
    memory = Memory()
    memory.record("average units", [{"operation": "aggregate", "params": {"target": "Units", "agg": "mean"}}], "")
    assert revise(text, memory) == expected
    assert revise(text, Memory()) == text  # nothing to correct yet


def test_filters_can_be_removed_one_at_a_time_or_all_at_once():
    sid, south = session("sales"), SALES[SALES["Region"] == "South"]
    say(sid, "Total units for South")
    say(sid, "now exclude Widget")
    assert value(say(sid, "remove that filter")) == south["Units"].sum()
    assert value(say(sid, "clear all filters")) == SALES["Units"].sum()
    assert say(sid, "clear all filters")["type"] == "decline"


def test_a_ranking_is_resized_and_keeps_later_changes():
    sid = session("sales")
    say(sid, "Top 3 customers by total revenue")
    assert len(grouped(say(sid, "make it 2"))) == 2
    units = SALES.groupby("Customer")["Units"].sum().nlargest(2)
    assert grouped(say(sid, "by units instead")) == units.to_dict()  # still a table
    north = SALES[SALES["Region"] == "North"].groupby("Customer")["Units"].sum().nlargest(2)
    assert grouped(say(sid, "in North only")) == north.to_dict()     # not back to revenue


def test_a_chart_is_narrowed_widened_and_shown_as_a_table():
    sid = session("sales")
    say(sid, "Show total revenue by region as a bar chart")
    narrowed = say(sid, "show only North and South")
    assert narrowed["result"]["operation"] == "chart" and narrowed["result"]["rows_used"] == 120
    assert say(sid, "add West back")["result"]["rows_used"] == 180
    shown = grouped(say(sid, "as a table"))
    assert shown == pytest.approx(SALES[SALES["Region"] != "East"].groupby("Region")["Revenue"].sum().to_dict())
    say(sid, "Show a histogram of Units")
    assert say(sid, "and for Revenue?")["plan"]["params"] == {"chart_type": "histogram", "x": "Revenue"}


def test_going_back_to_a_person_and_asking_how_someone_did():
    sid = session()
    compared(say(sid, "Compare Velora Fenwick with classmates"), VELORA)
    say(sid, "Average Total for Section North")
    compared(say(sid, "go back to Velora Fenwick"), VELORA)
    asked = say(sid, "How did Aarav Mehta do?")
    assert asked["type"] == "clarify" and len(asked["options"]) == 2
    compared(say(sid, "the second one"), "Aarav Mehta")
