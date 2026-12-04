"""Wording the local planner must read correctly, found by questions written without seeing its code.

Expected values come from pandas on the synthetic fixtures, never from the application.
"""

import pytest

from datasets import flowers, sales, students
from test_conversation import compared, say, session

S, SA, FL = students(), sales(), flowers()


def rows(reply):
    assert reply["type"] == "answer", reply
    return reply["result"]["table"]["rows"]


def test_a_top_list_of_repeated_labels_totals_them_instead_of_ranking_single_rows():
    totals = SA.groupby("Customer").Revenue.sum().sort_values(ascending=False)
    answer = rows(say(session("sales"), "Who are the top 3 customers by total Revenue?"))
    assert [(r["group"], r["value"]) for r in answer] == [(name, pytest.approx(value)) for name, value in totals.head(3).items()]


def test_individuals_are_ranked_one_by_one_even_when_two_share_a_name():
    reply = say(session(), "Which student has the lowest Total?")
    lowest = S.loc[S.Total.astype(float).idxmin()]
    assert reply["result"]["operation"] == "rank"
    assert [(r["Student Name"], r["Roll No"]) for r in rows(reply)] == [(lowest["Student Name"], lowest["Roll No"])]


def test_how_many_of_a_label_column_counts_different_labels_not_rows():
    answer = rows(say(session("sales"), "How many customers are there?"))
    assert answer[0]["value"] == SA.Customer.nunique()


@pytest.mark.parametrize("name, question, expected", [
    ("students", "Give me the mean Attendance across all students", S.Attendance.mean()),
    ("students", "What do all the Quiz marks add up to?", S.Quiz.sum()),
    ("sales", "How much total Revenue did Umbrella bring in?", SA[SA.Customer == "Umbrella Ltd"].Revenue.sum()),
    ("sales", "mean Unit Prise", SA["Unit Price"].mean()),
    ("students", "Take only the students with Attendance above 90 and give me their average Total",
     S[S.Attendance > 90].Total.mean()),
])
def test_everyday_wording_is_computed(name, question, expected):
    assert rows(say(session(name), question))[0]["value"] == pytest.approx(float(expected))


def test_a_condition_before_the_question_filters_it_without_becoming_the_measure():
    means = S[S.Attendance > 80].groupby("Section").Total.mean()
    answer = rows(say(session(), "Among students with Attendance over 80, which section has the highest average Total?"))
    assert answer[0]["group"] == means.idxmax() and answer[0]["value"] == pytest.approx(float(means.max()))


def test_pronouns_follow_the_record_a_ranking_singled_out():
    sid = session()
    best = S.loc[S.Midsem.idxmax()]
    say(sid, "Who scored the most in Midsem?")
    reply = say(sid, "What is his Attendance?")
    assert rows(reply)[0]["Student Name"] == best["Student Name"] and rows(reply)[0]["Attendance"] == best.Attendance


def test_and_someone_else_repeats_the_comparison():
    sid = session()
    compared(say(sid, "Compare Omkar Sawant with his classmates"), "Omkar Sawant")
    compared(say(sid, "and Zoya Sheikh?"), "Zoya Sheikh")


def test_a_shared_name_can_be_chosen_by_what_differs():
    sid = session()
    assert say(sid, "Compare Aarav Mehta with the class")["type"] == "clarify"
    reply = say(sid, "the one in the East section")
    compared(reply, "Aarav Mehta")
    target = next(r["target"] for r in rows(reply) if r["metric"] == "Midsem")
    assert target == S[(S["Student Name"] == "Aarav Mehta") & (S.Section == "East")].Midsem.iloc[0]


def test_named_axes_decide_which_column_goes_where():
    reply = say(session(), "scatter plot with Endsem on the y axis and Midsem on the x axis, coloured by Gender")
    spec = reply["plan"]["params"]
    assert (spec["x"], spec["y"], spec["color"]) == ("Midsem", "Endsem", "Gender")


def test_compare_across_and_plot_it_gives_the_table_and_the_chart():
    reply = say(session("flowers"), "Compare the average sepal_length across species and plot it")
    means = FL.groupby("species").sepal_length.mean()
    assert {r["group"]: r["value"] for r in rows(reply)} == pytest.approx(means.to_dict())
    assert reply["more_results"][0]["figure"]


def test_a_causal_question_is_answered_with_the_limit_and_an_offer():
    sid = session("sales")
    asked = say(sid, "Does a higher Unit Price cause customers to buy fewer Units?")
    assert asked["type"] == "clarify" and "causes" in asked["message"]
    assert say(sid, "yes")["result"]["operation"] == "correlation"
