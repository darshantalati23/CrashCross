"""Explicit grouping by numbers and dates, and spellings that must be confirmed before they select rows.

Expected figures are computed with pandas, independently of the application.
"""

import json

import pandas as pd
import pytest

from app.entities import match_column, match_entity
from app.filters import NeedsChoice, resolve_filters, search_entity
from app.eda import spelling_variants
from app.ingest import parse_upload
from app.intent import local_plan
from app.memory import Memory
from app.operations import run_operation
from app.plans import steps_of
from app.profile import build_overview
from test_api import _fake, upload
from test_reliability import post_chat

# Wine-like and course-like tables: a rating, a semester and a continuous measurement, all numeric.
RATINGS = pd.DataFrame({
    "alcohol": [9.0 + (i * 7 % 23) / 10 for i in range(120)],
    "quality": [3 + (i * 5 % 6) for i in range(120)],
    "Semester": [1 + i % 4 for i in range(120)],
    "acidity": [3.0 + i / 100 for i in range(120)],
    "Marks": [None if i % 17 == 0 else 20 + i % 31 for i in range(120)],
    "Section": [("North", "South", "East")[i % 3] for i in range(120)],
})
OVERVIEW = build_overview(RATINGS)
CSV = RATINGS.to_csv(index=False).encode()


def planned(question: str, memory: Memory | None = None) -> dict:
    return local_plan(question, RATINGS, OVERVIEW, memory or Memory())


def computed(plan: dict) -> dict:
    (step,) = steps_of(plan)
    return run_operation(step["operation"], RATINGS, OVERVIEW, step["params"])


def by_group(result: dict) -> dict:
    return {row["group"]: row["value"] for row in result["table"]["rows"]}


@pytest.mark.parametrize("question,target,group,agg", [
    ("What is the average alcohol by quality?", "alcohol", "quality", "mean"),
    ("average alcohol for each quality", "alcohol", "quality", "mean"),
    ("average alcohol per quality", "alcohol", "quality", "mean"),
    ("average Marks by Semester", "Marks", "Semester", "mean"),
    ("mean alcohol across quality ratings", "alcohol", "quality", "mean"),
    ("median Marks grouped by Semester", "Marks", "Semester", "median"),
    ("maximum alcohol by quality", "alcohol", "quality", "max"),
])
def test_average_x_by_y_groups_by_a_numeric_column(question, target, group, agg):
    result = computed(planned(question))
    expected = getattr(RATINGS.groupby(group)[target], agg)()
    assert by_group(result) == pytest.approx(expected.to_dict())
    assert list(by_group(result)) == sorted(expected.index)  # ratings read in their own order


def test_and_still_means_two_separate_figures():
    plan = planned("What are the average alcohol and quality?")
    assert plan["operation"] == "aggregate" and [m["target"] for m in plan["params"]["metrics"]] == ["alcohol", "quality"]


def test_which_rating_has_the_highest_average_ranks_the_groups():
    result = computed(planned("Which quality has the highest average alcohol?"))
    expected = RATINGS.groupby("quality")["alcohol"].mean()
    assert result["table"]["rows"][0]["group"] == expected.idxmax()


def test_two_grouping_columns_missing_values_and_filters_are_kept():
    result = computed(planned("average Marks by Semester and Section where alcohol is above 10"))
    rows = RATINGS[RATINGS.alcohol > 10]
    expected = rows.groupby(["Semester", "Section"])["Marks"].mean()
    found = {(r["group_1"], r["group_2"]): r["value"] for r in result["table"]["rows"]}
    assert found == pytest.approx(expected.to_dict())
    counted = {(r["group_1"], r["group_2"]): r["n"] for r in result["table"]["rows"]}
    assert counted == rows.groupby(["Semester", "Section"])["Marks"].count().to_dict()  # missing marks are not counted


def test_counting_by_a_numeric_group():
    result = computed(planned("How many rows per Semester?"))
    assert by_group(result) == RATINGS.groupby("Semester").size().to_dict()


def test_a_value_named_with_a_code_column_filters_it():
    result = computed(planned("average alcohol for quality 5"))
    assert result["table"]["rows"][0]["value"] == pytest.approx(RATINGS[RATINGS.quality == 5]["alcohol"].mean())


def test_too_many_values_offers_intervals_without_replacing_the_request():
    plan = planned("average alcohol by acidity")
    assert plan["type"] == "clarify" and "120 distinct values" in plan["message"]
    banded, each = plan["plans"]
    assert banded["operation"] == "bin_counts" and banded["params"]["target"] == "alcohol"
    assert each["params"]["group_by"] == "acidity" and each["params"]["top_n"] == 50
    explicit = computed(planned("average alcohol by acidity in intervals of 0.5"))
    bands = pd.cut(RATINGS.acidity, [3.0, 3.5, 4.0, 4.5], right=False, include_lowest=True)
    expected = RATINGS.groupby(bands, observed=False)["alcohol"].mean().dropna().tolist()
    shown = [row["mean of alcohol"] for row in explicit["table"]["rows"] if row["count"]]
    assert shown == pytest.approx(expected)


def test_follow_ups_regroup_and_keep_the_calculation():
    memory = Memory()
    first = planned("average alcohol", memory)
    memory.record("average alcohol", steps_of(first), "")
    second = planned("and by quality?", memory)
    assert by_group(computed(second)) == pytest.approx(RATINGS.groupby("quality")["alcohol"].mean().to_dict())
    memory.record("and by quality?", steps_of(second), "")
    third = planned("what about the median instead?", memory)
    assert by_group(computed(third)) == pytest.approx(RATINGS.groupby("quality")["alcohol"].median().to_dict())


def test_an_ai_plan_that_drops_the_grouping_is_refused(monkeypatch):
    path = f"/api/sessions/{upload('ratings.csv', CSV).json()['session_id']}"
    ungrouped = json.dumps({"type": "plan", "operation": "aggregate",
                            "params": {"metrics": [{"target": "alcohol", "agg": "mean"}, {"target": "quality", "agg": "mean"}]}})
    _fake(monkeypatch, [ungrouped, ungrouped])
    reply = post_chat(path, "kindly tabulate the average alcohol by quality", allow_ai=True)
    assert reply["type"] == "decline"
    grouped = json.dumps({"type": "plan", "operation": "group_aggregate",
                          "params": {"group_by": "quality", "target": "alcohol", "agg": "mean", "order": "group"}})
    _fake(monkeypatch, [ungrouped, grouped])  # the retry is told what was wrong
    reply = post_chat(path, "kindly tabulate the average alcohol by quality", allow_ai=True)
    assert reply["type"] == "answer" and reply["result"]["table"]["rows"][0]["group"] == 3


def test_a_listing_by_label_names_its_highest_group_correctly():
    path = f"/api/sessions/{upload('ratings.csv', CSV).json()['session_id']}"
    reply = post_chat(path, "average alcohol by quality")
    expected = RATINGS.groupby("quality")["alcohol"].mean()
    assert f"Highest group value for mean alcohol: {expected.idxmax()}" in reply["explanation"]


# ---- spellings that need confirmation ---------------------------------------------------------------
LABELS = pd.DataFrame({"Plan": ["yearly", "monthly", "yearly", "weekly"], "Region": ["country", "North", "South", "East"],
                       "Reason": ["causal", "leave", "sick", "sick"], "Amount": [10, 20, 30, 5]})


@pytest.mark.parametrize("column,typed,likely", [
    ("Plan", "early", "yearly"), ("Region", "county", "country"), ("Reason", "casual", "causal"), ("Region", "Nroth", "North"),
])
def test_a_lone_word_that_may_be_another_word_is_only_offered(column, typed, likely):
    with pytest.raises(NeedsChoice) as asked:
        resolve_filters(LABELS, build_overview(LABELS), [{"column": column, "op": "eq", "value": typed}])
    assert asked.value.candidates == [likely]


def test_a_different_first_letter_is_never_a_slip_even_when_only_searching():
    rows, found = search_entity(LABELS, build_overview(LABELS), "Plan", "early", "smart", discovering=True)
    assert rows.empty and found["status"] == "suggestions" and found["candidates"] == ["yearly"]
    assert match_column("early", ["yearly", "Amount"]) == (None, False)


def test_chat_asks_before_selecting_rows_by_a_doubtful_spelling():
    path = f"/api/sessions/{upload('plans.csv', LABELS.to_csv(index=False).encode()).json()['session_id']}"
    asked = post_chat(path, "total Amount for early")
    assert asked["type"] == "clarify" and asked["options"] == ["yearly"]
    done = post_chat(path, "yes")
    assert done["result"]["table"]["rows"][0]["value"] == 40


def test_an_ai_plan_cannot_confirm_a_doubtful_spelling_for_the_user(monkeypatch):
    path = f"/api/sessions/{upload('plans.csv', LABELS.to_csv(index=False).encode()).json()['session_id']}"
    guess = json.dumps({"type": "plan", "operation": "aggregate", "params": {
        "metrics": [{"target": "Amount", "agg": "sum"}], "filters": [{"column": "Plan", "op": "eq", "value": "yearly"}]}})
    _fake(monkeypatch, [guess, guess])
    reply = post_chat(path, "kindly tabulate the total Amount for early", allow_ai=True)
    assert reply["type"] == "clarify" and reply["options"] == ["yearly"]


def test_numbers_and_signs_keep_labels_apart_in_variant_findings():
    written, similar = spelling_variants(pd.Series(["-5", "5", "0.5 mg", "5 mg", "North ", "north", "early", "yearly"]))
    assert [sorted(group) for group in written] == [["North ", "north"]] and similar == []


@pytest.mark.parametrize("labels,typed", [(["10 mcg"], "10 mg"), (["Section 25"], "Section 2")])
def test_units_and_numbers_stay_protected_when_discovering(labels, typed):
    hits, found = match_entity(pd.Series(labels), typed, discovering=True)
    assert not hits.any() and found["candidates"] == []


# ---- defects found by the independent holdout, kept as regressions ----------------------------------
SCHOOL = pd.DataFrame({
    "internet": ["yes", "no"] * 30, "Mjob": ["at_home", "teacher", "other"] * 20, "studytime": [1, 2, 3, 4] * 15,
    "reason": ["course", "home", "other"] * 20, "G1": [8 + i % 7 for i in range(60)], "G3": [7 + i % 9 for i in range(60)],
})
WINES = pd.DataFrame({"Cultivar": ["a", "b", "c"] * 20, "Alcohol": [12 + i % 30 / 10 for i in range(60)],
                      "Proline": [500 + i * 7 for i in range(60)], "OD280/OD315 of diluted wines": [1 + i % 20 / 10 for i in range(60)]})


def test_a_phrase_that_cannot_be_placed_is_not_answered_with_a_guessed_condition():
    result = local_plan("For students with internet at home, what's the mean G3 for each study time level?",
                        SCHOOL, build_overview(SCHOOL), Memory())
    assert result is None or result["type"] != "plan"


def test_a_column_called_reason_is_not_a_request_for_causes():
    result = local_plan("Which reason has the lowest mean G1?", SCHOOL, build_overview(SCHOOL), Memory())
    assert result["type"] == "plan" and result["params"]["group_by"] == "reason" and result["params"]["order"] == "asc"
    why = local_plan("why is G3 low", SCHOOL, build_overview(SCHOOL), Memory())
    assert why["type"] != "plan"


def test_a_row_noun_inside_a_long_column_name_does_not_select_that_column():
    overview, memory = build_overview(WINES), Memory()
    for question in ("average Proline for each Cultivar", "use the median instead"):
        memory.record(question, steps_of(local_plan(question, WINES, overview, memory)), "")
    result = local_plan("now only include wines with alcohol above 13", WINES, overview, memory)
    assert result is None or result["params"].get("target") == "Proline"


def test_a_difference_between_two_named_groups_compares_only_those():
    result = local_plan("difference in Proline between Cultivar a and b", WINES, build_overview(WINES), Memory())
    assert result["operation"] == "group_compare"
    assert result["params"]["filters"] == [{"column": "Cultivar", "op": "in", "value": ["a", "b"]}]


def test_that_one_after_an_unanswered_message_is_not_guessed():
    overview, memory = build_overview(SCHOOL), Memory()
    memory.unanswered = "total G1 in the odd year"
    result = local_plan("split that one by studytime", SCHOOL, overview, memory)
    assert result["type"] == "decline"


def test_an_ai_plan_may_not_pick_one_of_several_like_named_columns(monkeypatch):
    acids = pd.DataFrame({"fixed acidity": [7.0, 8.0, 9.0], "volatile acidity": [0.2, 0.4, 0.6], "grade": [1, 2, 3]})
    path = f"/api/sessions/{upload('acids.csv', acids.to_csv(index=False).encode()).json()['session_id']}"
    guess = json.dumps({"type": "plan", "operation": "aggregate", "params": {"metrics": [{"target": "fixed acidity", "agg": "mean"}]}})
    _fake(monkeypatch, [guess, guess])
    reply = post_chat(path, "kindly tabulate the average acidity", allow_ai=True)
    assert reply["type"] == "decline" and "volatile acidity" in reply["message"]
