"""An AI interpretation is shown only if its figures and comparisons match the evidence they cite."""

import json

import pytest

from app.grounding import problem_with
from app.narrate import MAX_EVIDENCE_CHARS, checked_interpretation, evidence_for_ai


def _result(operation, facts, rows, params=None, truncated=False):
    return {"operation": operation, "facts": facts, "table": {"rows": rows}, "params": params or {},
            "evidence": {"rows_matched": 240, "rows_searched": 240, "output_truncated": truncated}}


def _evidence(*results):
    text, _ = evidence_for_ai(list(results), set())
    return text


GROUPS = _evidence(_result("group_aggregate", {"group_by": "Region", "metrics": "mean Units"},
                           [{"group": "East", "value": 31.5, "n": 90}, {"group": "North", "value": 24.0, "n": 80},
                            {"group": "West", "value": 18.25, "n": 70}]))
TWO_METRICS = _evidence(_result("group_aggregate", {"group_by": "Region", "metrics": "mean Units, sum Revenue"},
                                [{"group": "East", "value_1": 31.5, "value_2": 9000.0, "valid_1": 90, "valid_2": 90},
                                 {"group": "West", "value_1": 18.25, "value_2": 4000.0, "valid_1": 70, "valid_2": 70}]))
COMPARISON = _evidence(_result("compare_entity", {"entity": "ITEM_1", "cohort_rows": 34}, [
    {"metric": "Midsem", "target": 71, "reference_n": 34, "reference_mean": 58.96, "reference_median": 60, "percentile": 85.3},
    {"metric": "Final", "target": 42, "reference_n": 34, "reference_mean": 55.1, "reference_median": 54, "percentile": 14.7}]))
CORRELATION = _evidence(_result("correlation", {"method": "pearson"},
                                [{"a": "Attendance", "b": "Midsem", "r": 0.57, "n": 240},
                                 {"a": "Hours", "b": "Midsem", "r": -0.12, "n": 240}]))
TESTED = _evidence(_result("group_compare", {"group_by": "Species", "target": "Petal", "groups": 3, "p_value": 0.0004,
                                            "test": "Kruskal-Wallis", "epsilon_squared": 0.8891, "spread": 1.061e-23},
                           [{"group": "virginica", "n": 40, "median": 5.59, "mean": 5.571},
                            {"group": "setosa", "n": 40, "median": 1.505, "mean": 1.518}]))
BANDS = _evidence(_result("bin_counts", {"column": "Petal", "bands": 3},
                          [{"band": "[1, 2.5)", "count": 30, "percent": 75.0}, {"band": "[2.5, 4)", "count": 0, "percent": 0.0},
                           {"band": "[4, 5.5]", "count": 10, "percent": 25.0}]))
SHARE = _evidence(_result("share", {"measure": "rows", "group_by": "Region", "groups": 2},
                          [{"group": "East", "whole": 90, "part": 45, "percent": 50.0},
                           {"group": "West", "whole": 70, "part": 14, "percent": 20.0}]))


@pytest.mark.parametrize("evidence, text", [
    (GROUPS, "East had the highest mean Units at 31.5, while West had the lowest at 18.25."),
    (GROUPS, "East averaged 31.5 over 90 rows and North averaged 24 over 80 rows."),
    (TWO_METRICS, "Units and Revenue were both higher in East than in West."),
    (GROUPS, "The mean was higher in East than in West, among 240 rows."),
    (GROUPS, "North had the second highest mean, 24.0, among the three groups."),
    (TWO_METRICS, "East had a mean Units of 31.5 and a total Revenue of 9,000."),
    (COMPARISON, "ITEM_1 scored 71 on Midsem against a class mean of 58.96, at the 85.3 percentile."),
    (COMPARISON, "ITEM_1 was below the mean on Final, with 42 against 55.1."),
    (CORRELATION, "Attendance and Midsem had a positive correlation of 0.57 over 240 rows."),
    (CORRELATION, "The correlation between Hours and Midsem was weak and negative, at -0.12."),
    (SHARE, "In East, 45 of 90 rows (50%) met the condition, compared with 20% in West."),
    (CORRELATION, "The strongest association was between Attendance and Midsem (r = 0.57); the other was weak."),
    (GROUPS, "Across 240 rows, the highest mean was in East."),
    (BANDS, "The smallest non\u2011zero count is 10, in the band [4, 5.5)."),
    (GROUPS, "Units were observed for three groups: East 31.5 and West 18.25."),
    (GROUPS, "East and North were listed first; the means ranged from 31.5 to 18.25."),
    (TESTED, "It was a large effect (0.8891), with a tiny figure of 1.061e-23; virginica had the higher median, 5.59."),
    (TESTED, "Each of the two species was listed, and ε² between groups was 0.8891 and virginica averaged 5.571."),
    (SHARE, "East met the condition 45 times."),
])
def test_faithful_interpretations_are_accepted(evidence, text):
    assert problem_with(text, evidence) is None


@pytest.mark.parametrize("evidence, text, reason", [
    (GROUPS, "West had a mean of 31.5.", "does not belong"),
    (GROUPS, "East averaged 18.25 and West averaged 31.5.", "does not belong"),
    (GROUPS, "East had a median of 31.5.", "different statistic"),
    (GROUPS, "East had a total of 31.5.", "different statistic"),
    (GROUPS, "East reached 31.5% of units.", "percentage"),
    (GROUPS, "West had the highest mean Units.", "ranked"),
    (GROUPS, "East had the lowest mean.", "ranked"),
    (GROUPS, "The mean was higher in West than in East.", "higher than another"),
    (GROUPS, "East had a mean of 240.", "does not belong"),
    (GROUPS, "East averaged 31.5, 7.5 more than North.", "not in the computed results"),
    (GROUPS, "East averaged twice as much as North.", "derived"),
    (GROUPS, "The four groups differed.", "not in the computed results"),
    (TWO_METRICS, "East had a total Units of 9000.", "does not belong"),
    (COMPARISON, "ITEM_1 scored 71 on Final.", "does not belong"),
    (COMPARISON, "ITEM_1 had a mean of 71 on Midsem.", "different statistic"),
    (COMPARISON, "ITEM_1 was above the mean on Final.", "higher than another"),
    (CORRELATION, "Hours and Midsem had a correlation of 0.57.", "does not belong"),
    (CORRELATION, "Attendance and Midsem were negatively correlated.", "negative"),
    (GROUPS, "East was lower than North.", "lower than another"),
    (CORRELATION, "Hours and Midsem were strongly correlated.", "strong"),
    (SHARE, "West accounted for 50% of its rows.", "does not belong"),
    (CORRELATION, "The strongest association was between Hours and Midsem.", "strongest"),
    (BANDS, "The band [4, 5.5) holds the largest count.", "ranked"),
    (BANDS, "The band [1, 2.5] has a count of 10.", "does not belong"),
    (CORRELATION, "Attendance and Midsem had a correlation of 1.", "not in the computed results"),
    (TESTED, "The figure was 1.061e-3.", "not in the computed results"),
    (TESTED, "The p value was 0.0004.", "not in the computed results"),
    (TESTED, "The groups differ with a small effect.", "small"),
    (TESTED, "The p value of 0.2 shows no statistically reliable difference.", "significance"),
])
def test_misattributed_or_reversed_claims_are_withheld(evidence, text, reason):
    found = problem_with(text, evidence)
    assert found and reason in found, found


def test_only_the_end_of_a_ranking_that_was_sent_can_be_claimed():
    rows = [{"group": f"Team {chr(65 + i)}", "value": 100 - i, "n": 9} for i in range(20)]
    evidence = _evidence(_result("group_aggregate", {"group_by": "Team", "metrics": "sum Tickets"}, rows))
    assert problem_with("Team A had the highest total, 100.", evidence) is None
    assert "ranked" in problem_with("Team L had the lowest total.", evidence)
    assert "range" in problem_with("Totals ranged from 89 to 100.", evidence)


def test_test_results_are_not_sent_for_rewording():
    sent = json.loads(TESTED)[0]
    assert "p_value" not in sent["facts"] and "test" not in sent["facts"]


def test_long_evidence_is_trimmed_by_whole_rows_and_stays_readable():
    rows = [{"group": f"{'x' * 400} {i}", "value": i, "n": 1} for i in range(12)]
    results = [_result("group_aggregate", {"group_by": "Label", "metrics": "sum Units"}, rows) for _ in range(4)]
    text, _ = evidence_for_ai(results, set())
    assert len(text) <= MAX_EVIDENCE_CHARS and all(item["partial"] for item in json.loads(text))


def test_placeholders_are_restored_only_in_accepted_text():
    assert checked_interpretation("ITEM_1 scored 71 on Midsem.", COMPARISON, {"ITEM_1": "Ada"}) == ("Ada scored 71 on Midsem.", None)
    assert checked_interpretation("ITEM_1 scored 99.", COMPARISON, {"ITEM_1": "Ada"})[0] is None
