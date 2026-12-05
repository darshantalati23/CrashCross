"""What the check on AI plans now lets through, each beside a wrong plan it must still refuse.

The tables are synthetic, shaped like the ones on which correct plans were rejected. Expected figures are
computed with pandas, independently of the application.
"""

import json

import pandas as pd
import pytest

from app.charts import ChartError, build_chart
from app.chat import _parse_plan
from app.intent import local_plan
from app.memory import Memory
from app.operations import run_operation
from app.plans import plan as make_plan, step, steps_of
from app.profile import build_overview
from app.verify import offerable, review
from test_api import _fake, upload
from test_reliability import post_chat


def table(frame: pd.DataFrame, codes: tuple = ()) -> tuple[pd.DataFrame, dict]:
    """A frame and its profile; `codes` are whole numbers documented as categories, as in the public library."""
    frame.attrs["roles"] = {**{c["name"]: c["kind"] for c in build_overview(frame)["column_info"]}, **{c: "categorical" for c in codes}}
    return frame, build_overview(frame)


DAYS = pd.date_range("2011-01-01", "2012-12-31")
RENTALS = table(pd.DataFrame({
    "dteday": DAYS, "yr": (DAYS.year == 2012).astype(int), "mnth": DAYS.month,
    "holiday": [int(i % 29 == 0) for i in range(len(DAYS))], "workingday": [int(d.weekday() < 5) for d in DAYS],
    "registered": [100 + (i * 37) % 900 for i in range(len(DAYS))], "cnt": [200 + (i * 53) % 1500 for i in range(len(DAYS))],
}), codes=("yr", "mnth", "holiday", "workingday"))
# Several sales on each day: here "daily" does ask for a figure per day.
ORDERS = table(pd.DataFrame({"Date": pd.to_datetime(["2025-01-01", "2025-01-01", "2025-01-02"] * 8), "Amount": range(24)}))
BIRDS = table(pd.DataFrame({
    "species": ["Adelie", "Gentoo", "Chinstrap"] * 20, "sex": (["male", "female", "male", None] * 15),
    "flipper": [180 + i % 40 for i in range(60)], "mass": [3000 + (i * 71) % 2500 for i in range(60)],
}))
PUPILS = table(pd.DataFrame({
    "sex": ["F", "M"] * 40, "guardian": ["mother", "father", "other", "mother"] * 20, "Medu": [i % 5 for i in range(80)],
    "Mjob": ["health", "teacher", "other", "services"] * 20, "paid": ["yes", "no", "no", "yes"] * 20,
    "higher": ["yes", "yes", "no", "yes"] * 20, "G1": [5 + i % 13 for i in range(80)], "G3": [4 + (i * 7) % 17 for i in range(80)],
}), codes=("Medu",))


def check(data, question, operation, memory=None, **params):
    return review(question, make_plan(step(operation, **params)), *data, memory or Memory())


def runs(data, question, operation, **params):
    found = check(data, question, operation, **params)
    assert not (found.refusal or found.problems or found.confirm), (found.problems, found.refusal, found.confirm)
    return found.plan


def refused(data, question, operation, **params):
    found = check(data, question, operation, **params)
    assert found.refusal or found.problems, found.plan
    assert not found.confirm


def result(data, plan):
    (item,) = steps_of(plan)
    return run_operation(item["operation"], *data, item["params"])


def where(column, value, op="eq"):
    return [{"column": column, "op": op, "value": value}]


# ---- "daily" in a table with one row per day --------------------------------------------------------
def test_daily_describes_the_rows_when_each_row_is_a_day():
    plan = runs(RENTALS, "what was the lowest daily cnt", "aggregate", agg="min", target="cnt")
    assert result(RENTALS, plan)["table"]["rows"][0]["value"] == RENTALS[0].cnt.min()
    runs(RENTALS, "mean daily cnt broken down by yr and workingday", "group_aggregate", group_by=["yr", "workingday"], target="cnt", agg="mean")
    runs(RENTALS, "draw a line chart of daily total cnt over time", "chart", chart_type="line", x="dteday", y="cnt")
    refused(ORDERS, "what was the lowest daily Amount", "aggregate", agg="min", target="Amount")


@pytest.mark.parametrize("question,params", [
    ("total cnt per day", {"agg": "sum", "target": "cnt"}),                # one grand total is not a figure per day
    ("which day had the most cnt", {"agg": "max", "target": "cnt"}),       # a figure does not say which day
    ("average monthly cnt", {"agg": "mean", "target": "cnt"}),             # months still have to be formed
])
def test_other_period_wording_still_has_to_be_applied(question, params):
    refused(RENTALS, question, "aggregate", **params)


# ---- yes/no columns named in plain words ------------------------------------------------------------
@pytest.mark.parametrize("question,column,value", [
    ("average daily cnt on holidays", "holiday", 1), ("mean cnt on non-working days", "workingday", 0),
    ("mean cnt on working days", "workingday", 1),
])
def test_naming_a_yes_no_column_states_the_side_asked_for(question, column, value):
    plan = runs(RENTALS, question, "aggregate", agg="mean", target="cnt", filters=where(column, value))
    frame = RENTALS[0]
    assert result(RENTALS, plan)["table"]["rows"][0]["value"] == pytest.approx(frame[frame[column] == value].cnt.mean())
    refused(RENTALS, question, "aggregate", agg="mean", target="cnt", filters=where(column, 1 - value))
    refused(RENTALS, question, "aggregate", agg="mean", target="cnt")


@pytest.mark.parametrize("question", ["mean cnt by holiday", "how do holidays affect the mean cnt", "mean cnt on yr days"])
def test_a_yes_no_column_does_not_become_a_filter_otherwise(question):
    refused(RENTALS, question, "aggregate", agg="mean", target="cnt", filters=where("holiday", 1))


# ---- a condition restated through another column ----------------------------------------------------
def test_a_restated_period_runs_in_the_words_of_the_question():
    plan = runs(RENTALS, "total cnt in 2011", "aggregate", agg="sum", target="cnt", filters=where("yr", 0))
    assert {f["column"] for f in plan["params"]["filters"]} == {"dteday"}
    frame = RENTALS[0]
    assert result(RENTALS, plan)["table"]["rows"][0]["value"] == frame[frame.dteday.dt.year == 2011].cnt.sum()
    refused(RENTALS, "total cnt in 2011", "aggregate", agg="sum", target="cnt", filters=where("yr", 1))
    refused(RENTALS, "total cnt in 2011", "aggregate", agg="sum", target="cnt", filters=[*where("yr", 0), *where("workingday", 1)])
    memory = Memory()  # the follow-up replaces the period instead of contradicting the year code
    memory.record("total cnt in 2011", steps_of(plan), "")
    later = local_plan("how about 2012", *RENTALS, memory)
    assert result(RENTALS, later)["table"]["rows"][0]["value"] == frame[frame.dteday.dt.year == 2012].cnt.sum()


def test_a_month_column_answers_which_month_only_within_one_year():
    question = "In 2012, which month had the fewest registered rows in total?"
    params = {"group_by": "mnth", "target": "registered", "agg": "sum", "order": "asc", "top_n": 12}
    plan = runs(RENTALS, question, "group_aggregate", filters=where("yr", 1), **params)
    frame = RENTALS[0]
    expected = frame[frame.yr == 1].groupby("mnth").registered.sum()
    assert result(RENTALS, plan)["table"]["rows"][0]["group"] == expected.idxmin()
    refused(RENTALS, "which month had the fewest registered rows in total?", "group_aggregate", **params)  # pools two years


# ---- missing values said other ways -----------------------------------------------------------------
def test_a_missing_count_written_as_a_metric_list_is_recognised():
    plan = runs(BIRDS, "how many rows have no sex recorded?", "aggregate", metrics=[{"target": "sex", "agg": "count_missing"}])
    assert result(BIRDS, plan)["table"]["rows"][0]["value"] == BIRDS[0].sex.isna().sum()
    refused(BIRDS, "how many rows have no sex recorded?", "aggregate", metrics=[{"target": "species", "agg": "count_missing"}])


@pytest.mark.parametrize("wording", ["leaving out rows with unrecorded sex", "excluding missing sex", "excluding rows with no sex",
                                     "ignoring rows whose sex is not recorded"])
def test_leaving_out_the_unrecorded_keeps_the_recorded(wording):
    question = f"median flipper by species, {wording}"
    runs(BIRDS, question, "group_aggregate", group_by="species", target="flipper", agg="median", filters=[{"column": "sex", "op": "not_null"}])
    refused(BIRDS, question, "group_aggregate", group_by="species", target="flipper", agg="median", filters=[{"column": "sex", "op": "is_null"}])


def test_excluding_missing_values_is_not_read_as_selecting_them():
    local = local_plan("average mass excluding missing sex", *BIRDS, Memory())
    frame = BIRDS[0]
    assert result(BIRDS, local)["table"]["rows"][0]["value"] == pytest.approx(frame[frame.sex.notna()].mass.mean())


# ---- words that are not the column or value they resemble -------------------------------------------
def test_higher_or_lower_compares_and_names_no_column():
    question = "Do pupils with paid classes score higher or lower on G3 than those without?"
    runs(PUPILS, question, "group_aggregate", group_by="paid", target="G3", agg="mean")
    refused(PUPILS, question, "group_aggregate", group_by="guardian", target="G3", agg="mean")
    refused(PUPILS, "mean G3 by higher", "group_aggregate", group_by="paid", target="G3", agg="mean")  # there it is the column


# ---- a column the words do not name: the user decides -----------------------------------------------
def test_an_unnamed_comparison_column_is_offered_not_run():
    question = "list the pupils with a final grade above 15"
    found = check(PUPILS, question, "lookup_rows", filters=where("G3", 15, "gt"))
    assert found.confirm and "G3 above 15" in found.confirm and not found.problems
    refused(PUPILS, question, "lookup_rows", filters=where("G3", 15, "gte"))
    refused(PUPILS, question, "lookup_rows", filters=where("G3", 14, "gt"))
    refused(PUPILS, question, "lookup_rows", filters=[*where("G3", 15, "gt"), *where("sex", "F")])


def chat_on(data) -> str:
    return f"/api/sessions/{upload('t.csv', data[0].to_csv(index=False).encode()).json()['session_id']}"


def test_nothing_runs_until_the_column_is_confirmed(monkeypatch):
    path = chat_on(PUPILS)
    plan = json.dumps({"type": "plan", "operation": "lookup_rows", "params": {"filters": where("G3", 15, "gt")}})
    _fake(monkeypatch, [plan])
    asked = post_chat(path, "list the pupils with a final grade above 15", allow_ai=True)
    assert asked["type"] == "clarify" and asked["options"][0].startswith("Yes") and "result" not in asked
    done = post_chat(path, "yes")
    frame = PUPILS[0]
    assert done["result"]["evidence"]["rows_matched"] == (frame.G3 > 15).sum()
    assert any("you confirmed" in note for note in done["result"]["notes"])
    girls = post_chat(path, "how many of those are F?")  # the confirmed rows are what "those" means
    assert girls["result"]["table"]["rows"][0]["value"] == ((frame.G3 > 15) & (frame.sex == "F")).sum()


def test_a_figure_per_missing_column_is_offered_only_for_a_checked_plan(monkeypatch):
    path = chat_on(PUPILS)
    by_job = json.dumps({"type": "plan", "operation": "group_aggregate", "params": {"group_by": "Mjob", "target": "G3", "agg": "mean"}})
    _fake(monkeypatch, [by_job])
    asked = post_chat(path, "average G3 per occupation", allow_ai=True)
    assert asked["type"] == "clarify" and "occupation" in asked["message"] and "Mjob" in asked["message"]
    assert post_chat(path, "no")["type"] == "decline"
    ungrouped = json.dumps({"type": "plan", "operation": "aggregate", "params": {"agg": "median", "target": "G1"}})
    _fake(monkeypatch, [ungrouped, ungrouped])
    refusal = post_chat(path, "average G3 per occupation", allow_ai=True)
    assert refusal["type"] == "decline" and "no column for" in refusal["message"]
    assert post_chat(path, "average G3 per occupation")["type"] == "decline"  # without AI it stays a refusal


# ---- smaller causes ---------------------------------------------------------------------------------
def test_a_follow_up_changes_a_summary_the_ai_wrote_as_a_list():
    memory = Memory()
    memory.record("average mass", [step("aggregate", metrics=[{"agg": "mean", "target": "mass"}], filters=where("species", "Gentoo"))], "")
    later = local_plan("what about the median?", *BIRDS, memory)
    assert later["params"] == {"agg": "median", "target": "mass", "filters": where("species", "Gentoo")}


def test_a_rating_with_few_values_groups_a_box_plot():
    frame, _ = table(pd.DataFrame({"quality": [3, 4, 5, 6] * 10, "alcohol": range(40), "ph": range(40)}))
    assert len(build_chart(frame, {"chart_type": "box", "x": "quality", "y": "alcohol"})["table"]["rows"]) == 4
    with pytest.raises(ChartError, match="at most 20"):
        build_chart(frame, {"chart_type": "box", "x": "ph", "y": "alcohol"})


def test_year_month_is_a_period_not_a_missing_column():
    found = local_plan("total cnt per year-month", *RENTALS, Memory())
    assert found is None or "no column" not in found.get("message", "")


# ---- plans a provider writes correctly in meaning but not in form ------------------------------------
def test_provider_habits_that_would_only_fail_to_run_are_tidied():
    ranked = _parse_plan(json.dumps({"type": "plan", "operation": "group_aggregate", "params": {
        "group_by": "Mjob", "target": "G3", "agg": "mean", "order": "bottom", "top_n": 1}}))
    assert result(PUPILS, ranked)["table"]["rows"][0]["group"] == PUPILS[0].groupby("Mjob").G3.mean().idxmin()
    everything = [*PUPILS[0].columns] * 3
    listing = _parse_plan(json.dumps({"type": "plan", "operation": "lookup_rows", "params": {"columns": everything}}))
    assert result(PUPILS, listing)["total_results"] == len(PUPILS[0])
    chosen = _parse_plan(json.dumps({"type": "plan", "operation": "lookup_rows", "params": {"columns": ["G3"]}}))
    assert result(PUPILS, chosen)["table"]["columns"] == ["G3"]


def test_a_label_called_unknown_is_a_label_and_not_a_blank():
    data = table(pd.DataFrame({"sex": ["male", "female", "unknown", None] * 10, "mass": range(40)}))
    for wording, op in (("average mass where sex is unknown", "eq"), ("average mass excluding unknown sex", "ne")):
        assert local_plan(wording, *data, Memory())["params"]["filters"] == where("sex", "unknown", op)
    refused(data, "average mass where sex is unknown", "aggregate", agg="mean", target="mass", filters=[{"column": "sex", "op": "is_null"}])


# ---- ways a loosening could have answered wrongly ----------------------------------------------------
# Each case below ran, and gave a different figure from the one asked for, in an earlier draft.
def test_a_filter_on_an_earlier_step_result_is_never_replaced():
    steps = [step("group_aggregate", group_by="workingday", target="cnt", agg="sum", top_n=1, filters=where("yr", 0)),
             step("aggregate", target="cnt", agg="mean", filters=[*where("yr", 0), *where("workingday", "$step1.top")])]
    found = review("which workingday value had the highest total cnt in 2011, and what was the mean cnt there?",
                   make_plan(*steps), *RENTALS, Memory())
    assert "$step1.top" in str(steps_of(found.plan)[1]["params"]["filters"])


@pytest.mark.parametrize("question", [
    "mean cnt not on holidays", "mean cnt except on holidays", "mean cnt excluding all holidays", "mean cnt on days that aren't holidays",
    "mean cnt on holidays and on other days", "mean cnt two days after holidays", "mean cnt on the day before holidays",
    "mean cnt on holidays or working days", "mean cnt depending on holidays", "how much higher is mean cnt on holidays",
])
@pytest.mark.parametrize("value", [0, 1])
def test_only_a_plain_mention_of_a_yes_no_column_states_a_side(question, value):
    refused(RENTALS, question, "aggregate", agg="mean", target="cnt", filters=where("holiday", value))


@pytest.mark.parametrize("op,value", [("ne", 5), ("ne", "No"), ("eq", 0)])
def test_a_filter_that_does_not_pick_the_asked_side_is_refused(op, value):
    refused(RENTALS, "mean cnt on holidays", "aggregate", agg="mean", target="cnt", filters=where("holiday", value, op))


def test_an_earlier_answer_does_not_carry_the_other_side_into_a_yes_no_question():
    memory = Memory()
    memory.record("mean cnt on working days", [step("aggregate", agg="mean", target="cnt", filters=where("workingday", 1))], "")
    found = check(RENTALS, "and on non-working days?", "aggregate", memory, agg="mean", target="cnt", filters=where("workingday", 1))
    assert found.problems


@pytest.mark.parametrize("wording", ["species other than Gentoo with no sex", "rows not Gentoo with missing sex"])
def test_a_negation_of_a_value_does_not_turn_the_missing_condition_round(wording):
    found = local_plan(f"mean mass for {wording}", *BIRDS, Memory())
    assert {"column": "sex", "op": "is_null"} in found["params"]["filters"]


def test_a_missing_count_beside_another_figure_still_needs_the_filter():
    refused(BIRDS, "what is the mean mass of rows with no sex", "aggregate",
            metrics=[{"agg": "count_missing", "target": "sex"}, {"agg": "mean", "target": "mass"}])


def test_two_years_after_a_period_are_not_both_required():
    memory = Memory()
    memory.record("total cnt in 2011", [step("aggregate", agg="sum", target="cnt", filters=[
        {"column": "dteday", "op": "gte", "value": "2011-01-01"}, {"column": "dteday", "op": "lt", "value": "2012-01-01"}])], "")
    found = local_plan("what about 2011 and 2012", *RENTALS, memory)
    assert found is None or found["type"] != "plan" or result(RENTALS, found)["table"]["rows"][0]["value"] > 0


MONTHS = table(pd.DataFrame({"month_start": pd.date_range("2024-01-01", periods=24, freq="MS"), "revenue": range(24)}))
UNDATED = table(pd.DataFrame({"yr": [0, 1] * 12, "mnth": [i % 12 + 1 for i in range(24)], "cnt": range(24)}), codes=("yr", "mnth"))


@pytest.mark.parametrize("data,question,operation,params", [
    (MONTHS, "average daily revenue", "aggregate", {"agg": "mean", "target": "revenue"}),   # a row is a month
    (RENTALS, "how many cnt are there per day", "aggregate", {"agg": "count_rows"}),
    (RENTALS, "what is the 7 day moving average of cnt", "aggregate", {"agg": "mean", "target": "cnt"}),
    (RENTALS, "day to day change in mean cnt", "aggregate", {"agg": "mean", "target": "cnt"}),
    (RENTALS, "which days had the most cnt", "aggregate", {"agg": "max", "target": "cnt"}),
    (RENTALS, "show the day with the highest cnt", "aggregate", {"agg": "max", "target": "cnt"}),
    (RENTALS, "total daily cnt by mnth", "chart", {"chart_type": "bar", "x": "mnth", "y": "cnt", "agg": "sum"}),
    (UNDATED, "which month had the most total cnt", "group_aggregate", {"group_by": "mnth", "target": "cnt", "agg": "sum"}),
])
def test_day_and_month_words_still_refuse_other_quantities(data, question, operation, params):
    refused(data, question, operation, **params)


def test_a_possessive_label_still_selects_its_rows():
    refused(BIRDS, "how many of Gentoo's rows are there", "aggregate", agg="count_rows")


@pytest.mark.parametrize("question", ["mean G1 by paid or higher", "mean G1 by sex, paid or higher", "mean G1 by higher or not"])
def test_a_column_called_higher_is_still_a_column(question):
    refused(PUPILS, question, "group_aggregate", group_by="paid", target="G1", agg="mean")


@pytest.mark.parametrize("question", ["list pupils excluding a final grade above 15", "list pupils who did not get a final grade above 15"])
def test_no_offer_for_a_question_that_turns_the_comparison_round(question):
    found = check(PUPILS, question, "lookup_rows", filters=where("G3", 15, "gt"))
    assert found.problems and not found.confirm


def test_an_offer_describes_the_whole_plan_or_is_not_made():
    params = {"group_by": "guardian", "agg": "count_rows", "filters": where("G3", 15, "gt"), "order": "asc", "top_n": 1}
    question = "number of pupils for each guardian with a final grade above 15"
    found = check(PUPILS, question, "group_aggregate", **params)
    assert found.confirm and "only the 1 lowest" in found.confirm
    hidden = check(PUPILS, question, "group_aggregate", **{**params, "having": [{"agg": "count_rows", "op": "gt", "value": 2}]})
    assert not hidden.confirm
    chart = {"chart_type": "bar", "x": "guardian", "y": "G1", "agg": "sum", "color": "sex"}
    assert offerable("a chart", make_plan(step("chart", **chart))) == "draw a bar chart of total of G1 by guardian, split by sex"
    assert offerable("a chart", make_plan(step("chart", **chart, bins=3))) is None


def test_a_figure_per_missing_column_is_not_offered_without_a_split(monkeypatch):
    whole = json.dumps({"type": "plan", "operation": "aggregate", "params": {"agg": "mean", "target": "G3"}})
    _fake(monkeypatch, [whole, whole])
    assert post_chat(chat_on(PUPILS), "average G3 per occupation", allow_ai=True)["type"] == "decline"


# ---- found by the second pass: wording the narrow rules must not read past ---------------------------
@pytest.mark.parametrize("question", [
    "mean cnt unless on holidays", "mean cnt on all days but on holidays", "mean cnt minus those on holidays", "mean cnt save on holidays",
    "mean cnt instead of on holidays", "mean cnt as opposed to on holidays", "mean cnt for days that haven't been on holidays",
    "mean cnt on holidays as well as all days", "mean cnt on holidays, plus overall", "mean cnt for holiday status",
    "mean cnt for holiday, then for every day", "average rentals unless on holidays",
])
def test_a_yes_no_side_is_not_read_out_of_an_unfamiliar_sentence(question):
    refused(RENTALS, question, "aggregate", agg="mean", target="cnt", filters=where("holiday", 1))


def test_two_yes_no_filters_cannot_be_joined_as_alternatives():
    refused(RENTALS, "mean cnt on holidays on working days", "aggregate", agg="mean", target="cnt",
            filters=[*where("holiday", 1), *where("workingday", 1)], filter_mode="any")


def test_a_measure_may_go_by_another_name():
    runs(RENTALS, "average daily rentals on holidays", "aggregate", agg="mean", target="cnt", filters=where("holiday", 1))
    runs(RENTALS, "mean cnt a day on non-working days", "aggregate", agg="mean", target="cnt", filters=where("workingday", 0))


@pytest.mark.parametrize("question,agg", [
    ("what is the 7 day average of cnt", "mean"), ("mean cnt over a 30 day window", "mean"), ("mean cnt every 3 days", "mean"),
    ("mean cnt per day trailing 7 days", "mean"), ("how much does mean cnt grow each day", "mean"), ("mean cnt increase per day", "mean"),
    ("what was the busiest day for cnt, the highest", "max"), ("on which single day was cnt highest", "max"),
    ("when was the day of maximum cnt", "max"),
])
def test_other_uses_of_day_are_not_answered_by_one_figure(question, agg):
    refused(RENTALS, question, "aggregate", agg=agg, target="cnt")


TWO_DATES = table(pd.DataFrame({"signup": pd.date_range("2012-01-01", periods=24, freq="D"),
                                "ordered": pd.date_range("2011-01-01", periods=24, freq="MS"),
                                "mnth": [i % 12 + 1 for i in range(24)], "cnt": range(24)}), codes=("mnth",))


@pytest.mark.parametrize("data,question,keys,agg", [
    (RENTALS, "what is the average monthly cnt", ["yr", "mnth"], "mean"),
    (RENTALS, "what is the average yearly cnt", "yr", "mean"),
    (TWO_DATES, "which month had the most total cnt", "mnth", "sum"),
])
def test_grouping_by_a_period_column_is_not_a_figure_per_period(data, question, keys, agg):
    refused(data, question, "group_aggregate", group_by=keys, target="cnt", agg=agg)


@pytest.mark.parametrize("wording", ["by sex unrecorded excluded", "by sex, unknown ones excluded", "by sex unknown removed",
                                     "by sex unknown ones left out", "excluding those with no sex", "leaving out those whose sex is missing"])
def test_missing_values_said_to_be_removed_are_removed(wording):
    refused(BIRDS, f"average mass {wording}", "aggregate", agg="mean", target="mass", filters=[{"column": "sex", "op": "is_null"}])


@pytest.mark.parametrize("opening", [
    "list pupils who haven't got", "list pupils who cannot show", "list pupils who failed to get", "list pupils apart from those with",
    "list all pupils but those with", "list pupils skipping those with", "list pupils unless they have", "list pupils instead of those with",
])
def test_no_offer_for_other_ways_of_turning_a_comparison_round(opening):
    found = check(PUPILS, f"{opening} a final grade above 15", "lookup_rows", filters=where("G3", 15, "gt"))
    assert found.problems and not found.confirm


def test_an_offer_is_not_made_when_the_sentence_would_depend_on_a_default():
    ranked = make_plan(step("group_aggregate", group_by="guardian", agg="count_rows", order="group", top_n=1))
    assert offerable("number of pupils for each guardian", ranked) is None
    assert offerable("a chart", make_plan(step("chart", chart_type="bar", x="guardian", y="G1"))) is None


# ---- found by the measurement: a filter in the wrong code must not pass as an empty answer -----------
@pytest.mark.parametrize("data,question,params", [
    (RENTALS, "monthly total cnt for 2011", {"group_by": ["mnth", "yr"], "target": "cnt", "agg": "sum", "filters": where("yr", 2011)}),
    (BIRDS, "female rows: mean mass by species", {"group_by": "species", "target": "mass", "agg": "mean", "filters": where("sex", "F")}),
])
def test_a_filter_that_matches_nothing_is_refused(data, question, params):
    refused(data, question, "group_aggregate", **params)
