"""Wording that must change the answer, or be refused: pointers to earlier messages and easily dropped qualifiers.

Each case is a general form of a wrong answer found in independent evaluation, rewritten on the synthetic tables.
"""

import pandas as pd
import pytest

from datasets import students
from test_api import upload
from test_conversation import say, session

S = students()
SPEND = pd.DataFrame({"cust_nm": ["Acme", "Birch", "Cedar", "Dune"] * 6, "ord_cnt": range(10, 34),
                      "age_band": ["young", "old", "mid"] * 8, "weekly_spend": [float(i * 3 % 17) for i in range(24)],
                      "joined_on": pd.date_range("2025-01-01", periods=24, freq="9D").astype(str)})


def spend() -> str:
    return upload("spend.csv", SPEND.to_csv(index=False).encode()).json()["session_id"]


@pytest.mark.parametrize("follow_up", ["what share of them are in the North?", "how many is that?", "list his top 3 marks"])
def test_a_word_pointing_at_an_unanswered_message_is_not_guessed(follow_up):
    sid = session("sales")
    assert say(sid, "total units by region")["type"] == "answer"
    assert say(sid, "how jolly were the Globex deals?")["type"] == "decline"
    assert say(sid, follow_up)["type"] == "decline"


@pytest.mark.parametrize("question", ["how many of his orders were in the West?", "what share of them are Widget?"])
def test_a_pointing_word_with_nothing_before_it_is_not_ignored(question):
    assert say(session("sales"), question)["type"] == "decline"


def test_a_follow_up_after_an_unanswered_message_says_what_it_builds_on():
    sid = session("sales")
    say(sid, "total units by region")
    say(sid, "leave the jolly ones out")
    reply = say(sid, "and by product?")
    assert reply["type"] == "answer"
    note = reply["result"]["notes"][0]
    assert "leave the jolly ones out" in note and "not applied" in note and "total units by region" in note
    assert "not applied" not in " ".join(say(sid, "only West")["result"]["notes"])  # the next one builds on an answer


@pytest.mark.parametrize("asked", ["highest", "lowest"])
def test_its_in_a_second_request_means_the_group_the_first_found(asked):
    reply = say(session(), f"Which section has the {asked} average Total and what is its average Midsem?")
    totals = S.groupby("Section").Total.mean()
    leader = totals.idxmax() if asked == "highest" else totals.idxmin()
    second = reply["more_results"][0]
    assert second["table"]["rows"][0]["value"] == pytest.approx(S[S.Section == leader].Midsem.mean())


def test_a_count_is_never_answered_with_a_listing():
    reply = say(session(), "number of students with a project who aren't in the North section")
    assert reply["type"] != "answer" or reply["result"]["operation"] != "lookup_rows"


def test_a_threshold_on_totals_is_never_applied_to_single_rows():
    reply = say(session("sales"), "which products made more than 100 in total revenue?")
    assert reply["type"] != "answer" or "having" in reply["result"]["params"]


def test_running_totals_over_time_are_not_replaced_by_another_chart():
    assert say(session("sales"), "show cumulative revenue over time")["type"] == "decline"


def test_series_asked_for_combined_are_not_split():
    reply = say(session("sensors"), "line chart of temperature over time, both stations combined")
    assert reply["type"] != "answer" or not reply["result"]["params"].get("color")


def test_period_and_band_words_inside_column_names_are_not_requests():
    reply = say(spend(), "average weekly spend by age band")
    assert reply["result"]["operation"] == "group_aggregate", reply
    assert {row["group"]: row["value"] for row in reply["result"]["table"]["rows"]} == pytest.approx(
        SPEND.groupby("age_band").weekly_spend.mean().to_dict())


def test_a_count_column_is_not_replaced_by_counting_rows():
    reply = say(spend(), "what is the order count for Acme?")
    assert reply["type"] != "answer" or "ord_cnt" in str(reply["result"]["params"])
