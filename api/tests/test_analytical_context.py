import pandas as pd

from app.intent import local_plan
from app.memory import Memory
from app.plans import step, steps_of
from test_plan_checker import check, result, table


DATES = [
    {"column": "dteday", "op": "gte", "value": "2012-01-01"},
    {"column": "dteday", "op": "lt", "value": "2013-01-01"},
]


def test_relative_breakdown_and_ranking_keep_the_year():
    data = table(pd.DataFrame({
        "dteday": pd.to_datetime(["2011-03-01", "2011-06-01", "2012-03-01", "2012-06-01"]),
        "season": [1, 2, 1, 2], "cnt": [20, 1, 2, 5],
    }), codes=("season",))
    memory = Memory()
    memory.record("total rentals in 2012?", [step("aggregate", target="cnt", agg="sum", filters=DATES)], "")
    group = {"group_by": "season", "target": "cnt", "agg": "sum"}

    for question, params, expected in [
        ("break that down by season", group, {1: 2, 2: 5}),
        ("which of those was the lowest", {**group, "top_n": 1, "order": "asc"}, {1: 2}),
    ]:
        checked = check(data, question, "group_aggregate", memory, **params)
        assert not (checked.problems or checked.refusal or checked.confirm)
        assert {row["group"]: row["value"] for row in result(data, checked.plan)["table"]["rows"]} == expected
        local = local_plan(question, *data, memory)
        assert local and {row["group"]: row["value"] for row in result(data, local)["table"]["rows"]} == expected
        memory.record(question, steps_of(checked.plan), "")

    wrong = check(data, "which of those was the lowest", "group_aggregate", memory, **{**group, "target": "season", "order": "asc"})
    assert wrong.problems or wrong.refusal or wrong.confirm
    independent = check(data, "Sum cnt by season", "group_aggregate", memory, **group)
    assert "filters" not in independent.plan["params"]


def test_replacing_the_year_keeps_the_other_parameters():
    data = table(pd.DataFrame({
        "dteday": pd.to_datetime(["2011-06-01", "2011-09-01", "2012-06-01", "2012-09-01"]),
        "season": [1, 2, 1, 2], "cnt": [10, 20, 30, 40],
    }), codes=("season",))
    memory = Memory()
    other = {"column": "season", "op": "ne", "value": 1}
    previous = [{**f, "value": f["value"].replace("2012", "2011").replace("2013", "2012")} for f in DATES]
    memory.record("Total cnt by season in 2011, excluding season 1", [
        step("group_aggregate", group_by="season", target="cnt", agg="sum", order="asc", top_n=1,
             filters=[other, *previous])
    ], "")
    followup = local_plan("What about 2012?", *data, memory)
    assert followup["params"]["filters"][0] == other
    assert followup["params"]["order"] == "asc"
    assert result(data, followup)["table"]["rows"] == [{"group": 2, "value": 40, "n": 1}]


def test_unnamed_ranking_measure_requires_a_choice():
    data = table(pd.DataFrame({
        "species": ["A", "B", "C"] * 12,
        "bill_depth_mm": [3.5, 4.2, 3.2] * 12,
        "body_mass_g": [80, 60, 90] * 12,
    }))
    params = dict(group_by="species", agg="mean", top_n=1)
    vague = check(data, "which species is the chunkiest on average?", "group_aggregate", target="bill_depth_mm", **params)
    assert vague.choose and vague.choose["kind"] == "measure" and "bill_depth_mm" in vague.choose["options"]  # asked, not run
    named = check(data, "which species has the highest average body_mass_g?", "group_aggregate", target="body_mass_g", **params)
    assert not (named.problems or named.refusal or named.confirm or named.choose)
    assert result(data, named.plan)["table"]["rows"][0]["group"] == "C"


def test_which_quality_score_ranks_grouped_averages():
    data = table(pd.DataFrame({"quality": [3, 4, 4, 5, 5], "volatile acidity": [0.85, 0.1, 1.1, 0.3, 0.4]}))
    question = "which quality score has the worst (highest) volatile acidity on average"
    local = local_plan(question, *data, Memory())
    assert local and local["operation"] == "group_aggregate"
    assert result(data, local)["table"]["rows"] == [{"group": 3, "value": 0.85, "n": 1}]
    wrong = check(data, question, "aggregate", target="volatile acidity", agg="mean")
    assert wrong.problems
    reverse = check(data, question, "group_aggregate", group_by="quality", target="volatile acidity", agg="mean", order="asc")
    assert reverse.problems


def test_pie_of_a_category_split_counts_the_rows():
    data = table(pd.DataFrame({
        "Cultivar": [1, 1, 2, 3],
        "OD280/OD315 of diluted wines": [12.0, 8.0, 6.0, 4.0],
    }), codes=("Cultivar",))
    question = "pie of how the wines split between cultivars"
    local = local_plan(question, *data, Memory())
    assert local
    assert {row["x"]: row["value"] for row in result(data, local)["table"]["rows"]} == {"1": 2, "2": 1, "3": 1}
    wrong = check(data, question, "chart", chart_type="pie", x="Cultivar", y="OD280/OD315 of diluted wines", agg="sum")
    assert wrong.problems
    correct = check(data, question, "chart", chart_type="pie", x="Cultivar", agg="count")
    assert not (correct.problems or correct.refusal or correct.confirm)
