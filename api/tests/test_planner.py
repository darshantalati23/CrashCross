"""Wording the local planner must read correctly, found by questions written without seeing its code.

Expected values come from pandas on the synthetic fixtures, never from the application.
"""

import pandas as pd
import pytest

from datasets import flowers, sales, sensors, students
from test_api import client, upload
from test_conversation import compared, say, session

S, SA, SE, FL = students(), sales(), sensors(), flowers()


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


# ---- wording that must never be half applied ------------------------------------------------------
def value(reply, key="value"):
    return rows(reply)[0][key]


@pytest.mark.parametrize("name, question, expected", [
    ("students", "How many students scored above 20 in both Midsem and Endsem?", ((S.Midsem > 20) & (S.Endsem > 20)).sum()),
    ("students", "How many students excluding the East section?", (S.Section != "East").sum()),
    ("students", "median Total without the East section", S[S.Section != "East"].Total.median()),
    ("sales", "total Revenue from all customers but Globex", SA[SA.Customer != "Globex"].Revenue.sum()),
    ("sales", "total Revenue excluding Globex and Initech", SA[~SA.Customer.isin(["Globex", "Initech"])].Revenue.sum()),
    ("sensors", "How many readings have no Humidity value?", SE.Humidity.isna().sum()),
    ("sensors", "How many Beta readings have missing Humidity?", SE[SE.Station == "Beta"].Humidity.isna().sum()),
    ("students", "What's the lowest Endsem score anyone got?", S.Endsem.min()),
])
def test_conditions_are_applied_in_full(name, question, expected):
    assert value(say(session(name), question)) == pytest.approx(float(expected))


@pytest.mark.parametrize("name, question", [
    ("students", "How many students scored above the average in Midsem?"),
    ("students", "top 10 percent of students by Total"),
    ("students", "average Total of the top 10 students"),
    ("students", "outliers in Midsem and Endsem"),
    ("sales", "total Revenue last month"),
    ("sensors", "average Temperature where Humidity is missing"),
])
def test_what_cannot_be_applied_is_not_answered_with_something_else(name, question):
    assert say(session(name), question)["type"] != "answer"


@pytest.mark.parametrize("follow_up, expected", [
    ("how many of them are female?", ((S.Attendance > 90) & (S.Gender == "F")).sum()),
    ("what is their average Total?", S[S.Attendance > 90].Total.mean()),
])
def test_them_and_their_keep_the_rows_just_listed(follow_up, expected):
    sid = session()
    say(sid, "Compare Omkar Sawant with his classmates")  # an earlier person must not capture "their"
    say(sid, "List the students with Attendance above 90")
    reply = say(sid, follow_up)
    assert value(reply) == pytest.approx(float(expected))
    assert any("previous result" in note for note in reply["result"]["notes"])


def test_their_after_a_grouped_result_is_not_guessed():
    reply = say(session(), "Which section has the highest average Total and what is their average Attendance")
    assert reply["type"] != "answer"


def test_a_period_of_a_date_column_can_be_ranked():
    monthly = SA.groupby(SA["Order Date"].str[:7]).Revenue.sum()
    first = rows(say(session("sales"), "In which month was total Revenue the highest?"))[0]
    assert (first["group"], first["value"]) == (monthly.idxmax(), pytest.approx(float(monthly.max())))
    fewest = rows(say(session("sales"), "Which month had the lowest average Units?"))[0]
    assert fewest["value"] == pytest.approx(float(SA.groupby(SA["Order Date"].str[:7]).Units.mean().min()))


def test_every_measure_named_is_summarised_by_group():
    answer = rows(say(session(), "average Midsem and Endsem by Section"))
    means = S.groupby("Section")[["Midsem", "Endsem"]].mean()
    assert {r["group"]: (r["value_1"], r["value_2"]) for r in answer} == {
        section: pytest.approx((row.Midsem, row.Endsem)) for section, row in means.iterrows()}


def test_a_grouping_survives_an_excluded_value():
    answer = rows(say(session(), "How many students are in each Section apart from East?"))
    assert {r["group"]: r["value"] for r in answer} == S[S.Section != "East"].Section.value_counts().to_dict()


@pytest.mark.parametrize("reply, roll", [("the male one", "21CS003"), ("21CS004", "21CS004")])
def test_a_shared_name_can_be_chosen_by_gender_or_identifier(reply, roll):
    sid = session()
    assert say(sid, "How does Aarav Mehta compare to the class?")["type"] == "clarify"
    answer = say(sid, reply)
    compared(answer, "Aarav Mehta")
    target = next(r["target"] for r in rows(answer) if r["metric"] == "Quiz")
    assert target == S.loc[S["Roll No"] == roll, "Quiz"].iloc[0]


def test_an_identifier_answers_a_question_about_which_record():
    sid = session()
    assert say(sid, "compare Nair with the class")["type"] == "clarify"
    compared(say(sid, "21CS005"), "Priya Nair")


def test_the_cohort_of_a_comparison_can_be_changed():
    sid = session()
    say(sid, "Compare Harsh Thornbury against the class")
    reply = say(sid, "now only against the South section")
    compared(reply, "Harsh Thornbury")
    assert reply["result"]["facts"]["cohort_rows"] == (S.Section == "South").sum()


def test_a_chart_can_be_switched_and_given_a_trend_line():
    sid = session()
    first = say(sid, "scatter chart of Quiz on x and Total on y")["plan"]["params"]
    assert (first["x"], first["y"]) == ("Quiz", "Total")
    assert say(sid, "add a trend line to it")["plan"]["params"]["trendline"] is True
    say(sid, "Plot a histogram of Attendance")
    assert say(sid, "switch it to a box plot")["plan"]["params"]["chart_type"] == "box"
    assert say(session("sales"), "I'd like a 15-bin histogram of Revenue")["plan"]["params"]["bins"] == 15


def test_total_before_another_measure_means_its_sum_even_when_a_column_is_called_total():
    quiz = S.groupby("Section").Quiz.sum()
    answer = rows(say(session(), "Which section has the highest total Quiz?"))
    assert (answer[0]["group"], answer[0]["value"]) == (quiz.idxmax(), quiz.max())
    assert value(say(session(), "total Midsem for female students")) == S[S.Gender == "F"].Midsem.sum()


def test_a_period_is_never_dropped_from_a_question():
    marks = [("A", 8, 27, "2026-01-12"), ("B", 6, 23, "2026-02-12"), ("C", 9, 32, "2026-02-20"), ("D", 5, 20, "2026-03-01")]
    csv = pd.DataFrame(marks, columns=["Name", "Quiz", "Total", "Date"]).to_csv(index=False).encode()
    sid = upload("marks.csv", csv).json()["session_id"]
    assert rows(say(sid, "In which month was total Quiz the highest?"))[0] == {"group": "2026-02", "value": 15, "n": 2}
    assert say(sid, "maximum Quiz this year")["type"] != "answer"


def test_a_five_row_file_answers_its_suggestions_and_follow_ups():
    table = pd.DataFrame({"Name": ["Maya Avani Rao", "Noah Kai Park", "Julia Rose Lima", "Sam Ellis Chen", "Isaac Elio Cruz"],
                          "Quiz": [8, 6, 8, 9, None], "Project": [19, 17, 19, 23, 16],
                          "Section": ["North", "South", "North", "South", "North"]})
    sid = upload("demo.csv", table.to_csv(index=False).encode()).json()["session_id"]
    for question in client.get(f"/api/sessions/{sid}").json()["suggestions"]:
        say(sid, "reset")
        assert say(sid, question)["type"] == "answer", question
    say(sid, "What is Maya Rao's Project?")
    assert rows(say(sid, "and for Noah Park?"))[0]["Project"] == 17
