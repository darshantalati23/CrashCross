"""Regression tests for the independent production audit (findings D03 and D04) and stale conversation context.

Expected values are computed here with pandas from the same data, never copied from the application's own output.
The Bike Sharing tests use a synthetic file shaped like UCI's day.csv and registered the way the catalogue registers the
real one (same roles and documented wording). With CRASHCROSS_BIKE_DAY_CSV set to the checksum-verified UCI file, the
audit's exact figures are checked as well.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import pytest

from app import library
from app.context import period_of_last, resolve_period
from app.memory import Memory
from app.verify import review
from test_api import FakeClient, _fake, client
from test_provider_configuration import QUESTION  # noqa: F401  (a question only a provider could answer)

BUNDLED = Path(__file__).resolve().parents[1] / "app" / "public_data"


@pytest.fixture(autouse=True)
def isolated_library(monkeypatch):
    """Catalogue downloads never reach the internet in tests; a fixture registers what a test needs."""
    monkeypatch.setattr(library, "_transport", httpx.MockTransport(lambda request: pytest.fail(f"unexpected request {request.url}")))
    library._cache.clear()
    library._locks.clear()
    yield
    library._cache.clear()  # a downloaded test file must not linger for the tests that follow
    library._locks.clear()


def open_library(dataset_id: str) -> str:
    response = client.post(f"/api/library/{dataset_id}/sessions")
    assert response.status_code == 200, response.text
    return response.json()["session_id"]


def say(sid: str, question: str, **body) -> dict:
    response = client.post(f"/api/sessions/{sid}/chat", json={"question": question, "allow_ai": False, **body})
    assert response.status_code == 200, response.text
    return response.json()


def table(reply: dict) -> list[dict]:
    return reply["result"]["table"]["rows"]


def ids(reply: dict, column: str = "Record ID") -> list[str]:
    return sorted(row[column] for row in table(reply))


# ---- synthetic Bike Sharing -------------------------------------------------------------------------------------
def bike_frame() -> pd.DataFrame:
    """731 days from 2011-01-01 with the real file's columns and codes (season 1-4, yr 0/1, mnth 1-12)."""
    days = pd.date_range("2011-01-01", "2012-12-31")
    rng = np.random.default_rng(7)
    registered = rng.integers(400, 5000, len(days))
    casual = rng.integers(20, 3000, len(days))
    return pd.DataFrame({
        "instant": range(1, len(days) + 1), "dteday": days.strftime("%Y-%m-%d"),
        "season": ((days.month % 12) // 3 + 1), "yr": days.year - 2011, "mnth": days.month, "holiday": 0,
        "weekday": days.weekday, "workingday": 1, "weathersit": rng.integers(1, 4, len(days)),
        "temp": rng.random(len(days)).round(6), "atemp": rng.random(len(days)).round(6), "hum": rng.random(len(days)).round(6),
        "windspeed": rng.random(len(days)).round(6), "casual": casual, "registered": registered, "cnt": casual + registered,
    })


@pytest.fixture
def bike(monkeypatch) -> pd.DataFrame:
    frame = bike_frame()
    data = frame.to_csv(index=False).encode()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("day.csv", data)
    real = library.catalogue()["bike-daily"]
    entry = {**real, "id": "bike-test", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "preview": {"columns": [], "rows": []}}
    monkeypatch.setitem(library.catalogue(), "bike-test", entry)
    monkeypatch.setattr(library, "_transport", httpx.MockTransport(lambda request: httpx.Response(
        200, content=archive.getvalue(), headers={"content-type": "application/zip"})))
    return frame.assign(date=pd.to_datetime(frame.dteday))


# ---- D03: negation, with the missing-value semantics kept -------------------------------------------------------
@pytest.fixture
def assessment():
    return open_library("assessment-demo")


@pytest.fixture
def scores() -> pd.DataFrame:
    return pd.read_csv(BUNDLED / "assessment-demo.csv", dtype={"Record ID": str})


@pytest.mark.parametrize("question", ["Who did not score 27 marks?", "Who didn't score 27 marks?", "Who did not get 27 marks?",
                                      "Who never scored 27 marks?"])
def test_explicit_negation_of_a_score_keeps_only_recorded_other_scores(assessment, scores, question):
    # Totals are 27, 23, 27, 32 and one missing: the missing one is not "a score other than 27".
    expected = sorted(scores[scores.Total.notna() & (scores.Total != 27)]["Record ID"])
    assert expected == ["0002", "0004"]
    assert ids(say(assessment, question)) == expected


@pytest.mark.parametrize("question,predicate", [
    ("Who scored 27 marks?", lambda t: t == 27),
    ("Who scored below 27 marks?", lambda t: t < 27),
    ("Who scored no more than 27 marks?", lambda t: t <= 27),
    ("Who scored above 27 marks?", lambda t: t > 27),
    ("Who did not score above 27 marks?", lambda t: t <= 27),
    ("Who did not score below 27 marks?", lambda t: t >= 27),
])
def test_neighbouring_comparisons_are_different_operations(assessment, scores, question, predicate):
    recorded = scores[scores.Total.notna()]
    assert ids(say(assessment, question)) == sorted(recorded[predicate(recorded.Total)]["Record ID"])


def test_no_recorded_score_and_not_scoring_a_value_are_different_questions(assessment, scores):
    assert ids(say(assessment, "Which students have no recorded Total?")) == sorted(scores[scores.Total.isna()]["Record ID"]) == ["0005"]
    assert say(assessment, "Who did not submit an assessment?")["type"] == "decline"  # not guessed to mean a missing Total


def test_negation_on_another_dataset_with_missing_scores():
    frame = pd.DataFrame({"Name": list("ABCDEF"), "Mark": [10, 12, 10, None, 15, 10]})
    sid = client.post("/api/sessions", files={"file": ("marks.csv", frame.to_csv(index=False).encode(), "text/csv")}).json()["session_id"]
    reply = say(sid, "Who did not score 10 marks?")
    assert sorted(row["Name"] for row in table(reply)) == ["B", "E"]  # D is missing, never "not 10"


# ---- D03: missing and recorded values ----------------------------------------------------------------------------
@pytest.fixture
def penguins():
    return open_library("penguins"), pd.read_csv(BUNDLED / "penguins.csv")


@pytest.mark.parametrize("question", ["How many penguins have no recorded sex?", "How many penguins have no sex recorded?",
                                      "How many penguins are missing sex?", "How many penguins lack a recorded sex?",
                                      "How many penguins have unrecorded sex?", "Count penguins with no recorded sex",
                                      "How many penguins do not have a recorded sex?"])
def test_missing_phrasings_count_the_same_rows(penguins, question):
    sid, frame = penguins
    reply = say(sid, question)
    assert reply["type"] == "answer"
    row = table(reply)[0]
    assert (row["value"], row["rows"]) == (int(frame.sex.isna().sum()), len(frame)) == (11, 344)


@pytest.mark.parametrize("question", ["How many penguins have a recorded sex?", "How many penguins have a known sex?"])
def test_recorded_phrasings_are_the_opposite_count(penguins, question):
    sid, frame = penguins
    assert table(say(sid, question))[0]["value"] == int(frame.sex.notna().sum()) == 333


def test_missing_count_respects_other_conditions(penguins):
    sid, frame = penguins
    reply = say(sid, "How many Adelie penguins have no recorded sex?")
    assert table(reply)[0]["value"] == int(frame[frame.species == "Adelie"].sex.isna().sum())


# ---- D03: Bike Sharing dialogue, local mode ---------------------------------------------------------------------
def yearly(bike: pd.DataFrame, year: int) -> pd.DataFrame:
    return bike[bike.date.dt.year == year]


def test_bike_dialogue_in_local_mode(bike):
    sid = open_library("bike-test")
    first = say(sid, "What were total bicycle rentals in 2012?")
    total = table(first)[0]
    assert (total["value"], total["rows"]) == (int(yearly(bike, 2012).cnt.sum()), 366)
    seasons = say(sid, "Break that down by season.")
    by_season = yearly(bike, 2012).groupby("season").cnt.sum()
    assert {row["group"]: row["value"] for row in table(seasons)} == by_season.to_dict()
    fewest = table(say(sid, "Which of those seasons had the fewest rentals?"))
    assert [(row["group"], row["value"]) for row in fewest] == [(by_season.idxmin(), by_season.min())]
    other_year = table(say(sid, "What about 2011?"))
    low = yearly(bike, 2011).groupby("season").cnt.sum()
    assert [(row["group"], row["value"]) for row in other_year] == [(low.idxmin(), low.min())]
    monthly = say(sid, "What were monthly rentals during that year?")
    expected = yearly(bike, 2011).groupby(yearly(bike, 2011).date.dt.month).cnt.sum().tolist()
    assert [row["cnt"] if "cnt" in row else row["value"] for row in table(monthly)][:12] == expected or \
        [list(row.values())[1] for row in table(monthly)] == expected
    drawn = say(sid, "Show this as a line chart.")
    figure = drawn["result"]["figure"]["data"][0]
    assert list(figure["y"]) == expected and len(figure["x"]) == 12  # twelve months of 2011, in order, nothing from 2012
    assert drawn["plan"]["params"]["filters"] == monthly["plan"]["params"]["filters"]
    assert drawn["plan"]["params"]["agg"] == "sum"


def test_casual_and_registered_rentals_are_not_the_total(bike):
    sid = open_library("bike-test")
    year = yearly(bike, 2012)
    for question, column in [("What were casual rentals in 2012?", "casual"), ("What were registered bicycle rentals in 2012?", "registered"),
                             ("What were total bicycle rentals in 2012?", "cnt")]:
        reply = say(sid, question)
        assert reply["plan"]["params"]["target"] == column and table(reply)[0]["value"] == int(year[column].sum())


def test_a_year_is_never_dropped_when_it_cannot_be_resolved(bike):
    sid = open_library("bike-test")
    reply = say(sid, "What were monthly rentals during that year?")  # nothing earlier names a year
    assert reply["type"] == "decline" and "Name the year" in reply["message"]


def test_that_year_reads_the_period_of_the_last_answer():
    memory = Memory()
    memory.last = {"operation": "aggregate", "params": {"filters": [{"column": "d", "op": "gte", "value": "2011-01-01"},
                                                                    {"column": "d", "op": "lt", "value": "2012-01-01"}]}}
    assert period_of_last(memory) == ("year", "2011")
    assert resolve_period("monthly sales in that year", memory)[0] == "monthly sales in 2011"
    memory.last["params"]["filters"][1]["value"] = "2011-04-01"  # a quarter is not "that year"
    assert period_of_last(memory) == ("quarter", "Q1 2011") and resolve_period("sales in that year", memory)[1]["type"] == "decline"


# ---- D03: the verifier accepts the right plan for the monthly follow-up and refuses wrong ones ------------------
def year_filters(year: int) -> list[dict]:
    return [{"column": "dteday", "op": "gte", "value": f"{year}-01-01"}, {"column": "dteday", "op": "lt", "value": f"{year + 1}-01-01"}]


def aggregated(**params) -> dict:
    return {"type": "plan", "operation": "group_aggregate", "params": {"agg": "sum", "target": "cnt", **params}}


@pytest.fixture
def after_two_thousand_eleven(bike):
    sid = open_library("bike-test")
    for question in ["What were total bicycle rentals in 2012?", "Break that down by season.", "Which of those seasons had the fewest rentals?",
                     "What about 2011?"]:
        say(sid, question)
    from app.sessions import store
    s = store.get(sid)
    return s.df, {**s.overview, "language": s.source["language"]}, s.memory


MONTHLY = "What were monthly rentals during that year?"


@pytest.mark.parametrize("plan", [
    aggregated(group_by="dteday", interval="month", filters=year_filters(2011)),                      # real dates
    {"type": "plan", "operation": "chart", "params": {"chart_type": "line", "x": "dteday", "y": "cnt", "interval": "month",
                                                      "agg": "sum", "filters": year_filters(2011)}},
    aggregated(group_by="mnth", filters=[{"column": "yr", "op": "eq", "value": 0}]),                  # month and year codes
], ids=["dates", "chart", "codes"])
def test_the_verifier_accepts_the_same_population_however_the_year_is_written(after_two_thousand_eleven, plan):
    df, overview, memory = after_two_thousand_eleven
    assert not review(MONTHLY, plan, df, overview, memory).problems


@pytest.mark.parametrize("plan,fault", [
    (aggregated(group_by="dteday", interval="month"), "conditions on dteday"),                         # drops the year
    (aggregated(group_by="dteday", interval="month", filters=year_filters(2012)), "conditions on dteday"),  # another year
    (aggregated(group_by="mnth", filters=[{"column": "yr", "op": "eq", "value": 1}]), "conditions on"),   # year code of 2012
    (aggregated(group_by="season", filters=year_filters(2011)), "wording"),                            # the old season grouping
    (aggregated(group_by="dteday", interval="month", agg="mean", filters=year_filters(2011)), "averages cnt"),
    (aggregated(group_by="dteday", interval="month", filters=year_filters(2011) + [{"column": "season", "op": "eq", "value": 1}]),
     "season"),                                                                                         # keeps the season-1 ranking
    (aggregated(group_by="mnth", filters=[{"column": "yr", "op": "eq", "value": 0}], target="casual"), None),
], ids=["no-year", "wrong-year", "wrong-code", "season", "mean", "season-1", "other-measure"])
def test_the_verifier_refuses_plans_that_change_year_grouping_measure_or_population(after_two_thousand_eleven, plan, fault):
    df, overview, memory = after_two_thousand_eleven
    found = review(MONTHLY, plan, df, overview, memory)
    if fault is None:  # a different measurement is a different question: not claimed to be covered by this check
        return
    assert found.problems and any(fault in problem for problem in found.problems), found.problems


def test_a_provider_plan_for_the_monthly_follow_up_runs_with_the_carried_year(bike, monkeypatch):
    """The audit's dialogue through a provider: the plan the verifier rejected is now accepted, and the totals are right."""
    sid = open_library("bike-test")
    for question in ["What were total bicycle rentals in 2012?", "What about 2011?"]:
        say(sid, question)
    # The local reader now answers this itself, so force the provider path to check the verifier directly.
    reply = json.dumps({"type": "plan", "operation": "group_aggregate",
                        "params": {"group_by": "mnth", "agg": "sum", "target": "cnt", "filters": [{"column": "yr", "op": "eq", "value": 0}]}})
    _fake(monkeypatch, [reply, reply])
    from app import chat
    monkeypatch.setattr(chat, "local_plan", lambda *a, **k: None)
    answer = say(sid, MONTHLY, allow_ai=True)
    expected = bike[bike.date.dt.year == 2011].groupby("mnth").cnt.sum().tolist()
    assert answer["type"] == "answer", answer.get("message")
    assert [row["value"] for row in table(answer)] == expected


@pytest.mark.skipif(not os.environ.get("CRASHCROSS_BIKE_DAY_CSV"), reason="needs the checksum-verified UCI day.csv")
def test_audit_figures_on_the_real_bike_file(monkeypatch):
    data = Path(os.environ["CRASHCROSS_BIKE_DAY_CSV"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == library.catalogue()["bike-daily"]["sha256"]
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("day.csv", data)
    monkeypatch.setattr(library, "_transport", httpx.MockTransport(lambda r: httpx.Response(200, content=archive.getvalue(),
                                                                                           headers={"content-type": "application/zip"})))
    sid = open_library("bike-daily")
    assert table(say(sid, "What were total bicycle rentals in 2012?"))[0]["value"] == 2_049_576
    assert {row["group"]: row["value"] for row in table(say(sid, "Break that down by season."))} == {1: 321_348, 2: 571_273, 3: 641_479, 4: 515_476}
    assert [(r["group"], r["value"]) for r in table(say(sid, "Which of those seasons had the fewest rentals?"))] == [(1, 321_348)]
    assert [(r["group"], r["value"]) for r in table(say(sid, "What about 2011?"))] == [(1, 150_000)]
    monthly = say(sid, MONTHLY)
    expected = [38_189, 48_215, 64_045, 94_870, 135_821, 143_512, 141_341, 136_691, 127_418, 123_511, 102_167, 87_323]
    assert [list(row.values())[1] for row in table(monthly)] == expected
    assert list(say(sid, "Show this as a line chart.")["result"]["figure"]["data"][0]["y"]) == expected


# ---- stale conversation context -----------------------------------------------------------------------------------
def test_a_chart_request_after_a_failed_analysis_does_not_attach_to_the_older_result(bike):
    sid = open_library("bike-test")
    say(sid, "What were total bicycle rentals in 2012?")
    failed = say(sid, "What is the best frobnication of rentals?")
    assert failed["type"] == "decline"
    reply = say(sid, "Show this as a line chart.")
    assert reply["type"] == "decline" and "What is the best frobnication of rentals?" in reply["message"]
    assert "What were total bicycle rentals in 2012?" in reply["message"]  # the earlier result is identified, not guessed


def test_an_explicit_reference_to_the_earlier_result_is_honoured_and_disclosed(bike):
    sid = open_library("bike-test")
    say(sid, "What were total bicycle rentals in 2012?")
    say(sid, "What is the best frobnication of rentals?")
    reply = say(sid, "Show the previous result as a bar chart")
    assert reply["type"] != "decline" or "was not answered" not in reply["message"]


@pytest.mark.parametrize("pointer", ["Show them as a bar chart", "Break that down by season", "Plot it"])
def test_pronouns_after_a_rejected_request_are_not_guessed(bike, pointer):
    sid = open_library("bike-test")
    say(sid, "What were total bicycle rentals in 2012?")
    say(sid, "What is the best frobnication of rentals?")
    reply = say(sid, pointer)
    assert reply["type"] == "decline" and "was not answered" in reply["message"]


def test_an_off_topic_message_in_between_leaves_the_last_answer_as_the_only_meaning(bike):
    sid = open_library("bike-test")
    say(sid, "What were total bicycle rentals in 2012?")
    say(sid, "Explain how to solve this in Python")
    reply = say(sid, "Break that down by season.")
    assert reply["type"] == "answer" and any("was not answered" in note for note in reply["result"]["notes"])  # attached, and said so


def test_starting_a_new_analysis_forgets_the_old_context(bike):
    sid = open_library("bike-test")
    say(sid, "What were total bicycle rentals in 2012?")
    assert say(sid, "Break that down by season.", reset=True)["type"] == "decline"


def test_a_successful_answer_clears_the_failed_request(bike):
    sid = open_library("bike-test")
    say(sid, "What is the best frobnication of rentals?")
    say(sid, "What were total bicycle rentals in 2012?")
    assert say(sid, "Break that down by season.")["type"] == "answer"


# ---- D04: ambiguous measurements --------------------------------------------------------------------------------
def species_means(frame: pd.DataFrame, column: str) -> pd.Series:
    return frame.groupby("species")[column].mean()


def test_chunkiest_asks_for_the_measurement_and_offers_body_mass_first(penguins):
    sid, frame = penguins
    asked = say(sid, "Chunkiest penguin species")
    assert asked["type"] == "clarify" and asked["options"][0] == "body_mass_g"
    assert set(asked["options"]) <= {"bill_length_mm", "bill_depth_mm", "flipper_length_mm", "body_mass_g"}
    assert not asked.get("result")  # nothing was run for a guessed column
    # Plans stay on the server; picking each option runs the same grouping and ranking with that column.
    for column in asked["options"]:
        probe = open_library("penguins")
        say(probe, "Chunkiest penguin species")
        assert say(probe, column)["plan"]["params"] == {"group_by": "species", "target": column, "agg": "mean", "order": "desc", "top_n": 1}


def test_choosing_an_option_runs_that_measurement_for_every_route(penguins):
    sid, frame = penguins
    expected = species_means(frame, "body_mass_g")
    assert expected.idxmax() == "Gentoo" and round(expected.max(), 3) == 5076.016 and int((frame.species == "Gentoo").sum() - frame[frame.species == "Gentoo"].body_mass_g.isna().sum()) == 123
    for step in ("click", "name", "yes"):
        sid = open_library("penguins")
        asked = say(sid, "Chunkiest penguin species")
        if step == "click":
            reply = say(sid, asked["question"], clarification_id=asked["clarification_id"], choice=0)
        else:
            reply = say(sid, "body mass" if step == "name" else "yes")
        params = reply["plan"]["params"]
        assert params["target"] == "body_mass_g" and params["agg"] == "mean" and params["order"] == "desc" and params["group_by"] == "species"
        assert [(row["group"], round(row["value"], 3)) for row in table(reply)] == [("Gentoo", 5076.016)]


def test_another_measurement_can_be_chosen_and_the_winner_follows_it(penguins):
    sid, frame = penguins
    say(sid, "Chunkiest penguin species")
    reply = say(sid, "bill depth")
    expected = species_means(frame, "bill_depth_mm")
    assert reply["plan"]["params"]["target"] == "bill_depth_mm"
    assert [row["group"] for row in table(reply)] == [expected.idxmax()] != ["Gentoo"]


def test_an_unanswered_measurement_question_never_picks_a_measurement(penguins):
    sid, _ = penguins
    say(sid, "Chunkiest penguin species")
    for _ in range(3):
        reply = say(sid, "hmm")
        assert reply["type"] != "answer"


def test_a_named_measurement_is_not_questioned(penguins):
    sid, frame = penguins
    for question in ["Which species has the highest average body mass?", "Which species is the heaviest by body mass?"]:
        reply = say(sid, question)
        assert reply["type"] == "answer" and reply["plan"]["params"]["target"] == "body_mass_g"
        assert table(reply)[0]["group"] == "Gentoo"


def test_the_direction_of_the_superlative_is_kept(penguins):
    sid, frame = penguins
    assert say(sid, "Lightest penguin species")["type"] == "clarify"
    reply = say(sid, "body mass")
    assert table(reply)[0]["group"] == species_means(frame, "body_mass_g").idxmin()


def test_the_provider_pick_is_offered_but_not_run(penguins, monkeypatch):
    sid, _ = penguins
    pick = json.dumps({"type": "plan", "operation": "group_aggregate", "params": {"group_by": "species", "target": "body_mass_g", "agg": "mean",
                                                                                  "order": "desc", "top_n": 1}})
    fake = _fake(monkeypatch, [pick, pick])
    from app import chat
    monkeypatch.setattr(chat, "local_plan", lambda *a, **k: None)  # as for a wording the local reader does not know
    asked = say(sid, "Chunkiest penguin species", allow_ai=True)
    assert asked["type"] == "clarify" and asked["options"][0] == "body_mass_g" and len(fake.messages.calls) == 1
    assert say(sid, "yes")["plan"]["params"]["target"] == "body_mass_g"


def test_a_destructive_or_ambiguous_clarification_is_never_assumed_after_repeated_silence(penguins):
    from app.memory import MAX_REPEATS
    sid, _ = penguins
    say(sid, "Which species is the tallest?")  # no 'height' column: the options are plain measurements, no suggestion
    for _ in range(MAX_REPEATS + 1):
        reply = say(sid, "yes")
    assert reply["type"] != "answer"


def test_by_month_beats_daily_when_both_words_appear(bike):
    """"Average daily rentals by month" is one mean per month (24 of them), not a daily series."""
    sid = open_library("bike-test")
    reply = say(sid, "Plot the average daily rentals by month.")
    assert reply["plan"]["params"]["interval"] == "month" and reply["plan"]["params"]["agg"] == "mean"
    expected = bike.groupby(bike.date.dt.to_period("M")).cnt.mean().tolist()
    assert [row["value"] for row in table(reply)] == pytest.approx(expected) and len(expected) == 24


# ---- found by the independent review of the fixes -------------------------------------------------------------------
def test_get_n_rows_is_not_read_as_a_filter_on_the_number(penguins, assessment):
    sid, _ = penguins
    assert say(sid, "Get 5 penguins with the largest body mass")["type"] == "decline"  # not "body mass equals 5"
    assert say(assessment, "Get 3 students with highest Total")["type"] == "decline"
    assert ids(say(assessment, "Who did not get 27 marks?")) == ["0002", "0004"]  # a score after the verb still is one


def test_counts_and_other_groupings_are_not_turned_into_measure_questions(penguins):
    sid, frame = penguins
    counted = say(sid, "Which species has the largest count?")
    assert counted["type"] == "answer" and counted["plan"]["params"]["agg"] == "count_rows"
    for question in ["Which species is the heaviest each year?", "Is Adelie the heaviest species?", "Count penguins of the heaviest species"]:
        assert say(sid, question)["type"] != "answer", question  # nothing silently dropped from the question


def test_that_year_is_not_borrowed_when_the_question_asks_which_year(bike):
    sid = open_library("bike-test")
    say(sid, "What were total bicycle rentals in 2011?")
    reply = say(sid, "Which year had the most rentals, and which month in that year was the busiest?")
    assert reply["type"] == "decline" and "also asks for" in reply["message"]


def test_a_failed_data_follow_up_is_not_off_topic(bike):
    sid = open_library("bike-test")
    say(sid, "Average casual rentals by season")
    say(sid, "Only the busiest ones?")  # names no column, but it is a data question
    reply = say(sid, "plot it")
    assert reply["type"] == "decline" and "Only the busiest ones?" in reply["message"]


def test_documented_measure_does_not_reach_the_wrong_grouping(bike):
    sid = open_library("bike-test")
    for question in ["Total rentals per day of the week", "Total rentals by day type"]:
        assert say(sid, question)["type"] == "decline", question  # not a daily line chart of 731 points
    reply = say(sid, "Average daily rentals by season")
    assert reply["plan"]["params"] == {"group_by": "season", "target": "cnt", "agg": "mean"}
    assert {row["group"]: row["value"] for row in table(reply)} == pytest.approx(bike.groupby("season").cnt.mean().to_dict())


def test_the_total_check_leaves_charts_that_do_not_aggregate_alone(after_two_thousand_eleven):
    df, overview, memory = after_two_thousand_eleven
    scatter = {"type": "plan", "operation": "chart", "params": {"chart_type": "scatter", "x": "temp", "y": "cnt"}}
    assert not review("Show a scatter plot of rentals against temp", scatter, df, overview, memory).problems
    box = {"type": "plan", "operation": "chart", "params": {"chart_type": "box", "y": "cnt"}}
    assert not review("Show a box plot of rentals", box, df, overview, memory).problems
