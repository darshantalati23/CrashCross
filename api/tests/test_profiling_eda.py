"""Column typing, date formats, recomputation and the automatic analysis, checked against plain pandas."""

import numpy as np
import pandas as pd
import pytest

from app.eda import analyse, suggestions
from app.profile import build_overview, derived_columns
from datasets import DATASETS, sales, students
from test_api import client, upload
from test_plans import say, session

S, SA = students(), sales()


def kinds(df: pd.DataFrame) -> dict:
    return {c["name"]: c["kind"] for c in build_overview(df)["column_info"]}


def test_unique_consecutive_scores_stay_measurements():
    df = pd.DataFrame({"Learner": [f"Learner {i}" for i in range(30)], "Score": range(41, 71),
                       "Shuffled": np.random.default_rng(0).permutation(30) + 1})
    assert kinds(df)["Score"] == "numeric" and kinds(df)["Shuffled"] == "numeric"
    assert kinds(df[["Score", "Learner"]])["Score"] == "numeric"  # a measure name wins even in the first column


@pytest.mark.parametrize("columns", [["n", "value"], ["value", "Row"]])
def test_row_numbers_are_identifiers(columns):
    data = {"n": range(1, 31), "Row": range(1, 31), "value": np.arange(30) % 7}
    df = pd.DataFrame({c: data[c] for c in columns})
    assert kinds(df)[columns[0] if columns[0] != "value" else columns[1]] == "identifier"


def test_roles_say_why():
    info = {c["name"]: c for c in build_overview(students())["column_info"]}
    assert info["Roll No"]["role_reason"] == "the name marks an identifier" and info["Total"]["role_reason"] == "numeric measurements"


def test_calculated_columns_are_recognised():
    found = derived_columns(students(), ["Quiz", "Midsem", "Project", "Endsem", "Total", "Attendance"])
    assert found["Total"]["operation"] == "sum" and sorted(found["Total"]["parts"]) == ["Endsem", "Midsem", "Project", "Quiz"]
    assert derived_columns(sales(), ["Units", "Unit Price", "Revenue"])["Revenue"]["operation"] == "product"


def test_ambiguous_dates_need_a_chosen_format():
    csv = "When,Amount\n" + "\n".join(f"{day:02}/{month:02}/2025,{day}" for month in (1, 2, 3) for day in (1, 2, 5, 13))
    created = upload("dates.csv", csv.encode()).json()
    sid = created["session_id"]
    assert created["details"]["import_audit"]["ambiguous_date_columns"] == ["When"]
    wrong = client.post(f"/api/sessions/{sid}/roles", json={"roles": {}, "date_formats": {"When": "mdy"}})
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "invalid_date_format"  # 13 is not a month
    chosen = client.post(f"/api/sessions/{sid}/roles", json={"roles": {}, "date_formats": {"When": "dmy"}}).json()
    column = next(c for c in chosen["overview"]["column_info"] if c["name"] == "When")
    assert column["kind"] == "datetime" and column["stats"]["min"].startswith("2025-01-01") and column["stats"]["max"].startswith("2025-03-13")
    assert chosen["date_formats"] == {"When": "dmy"}
    trend = say(sid, "Show monthly trend of Amount by When")
    assert trend["type"] == "answer" and trend["result"]["operation"] == "chart"
    rows = client.get(f"/api/sessions/{sid}/rows").json()["rows"]
    assert rows[0]["When"] == "01/01/2025"  # the uploaded text is untouched


def test_saved_results_can_be_recomputed_after_a_role_change():
    sid = session("sales")
    first = say(sid, "Which product earns the most revenue and how is it split across regions?")
    saved = client.get(f"/api/sessions/{sid}").json()
    rid = saved["results"][0]["id"]
    changed = client.post(f"/api/sessions/{sid}/roles", json={"roles": {"Customer": "text"}}).json()
    assert changed["schema_version"] == saved["schema_version"] + 1
    again = client.post(f"/api/sessions/{sid}/results/{rid}/recompute").json()
    assert again["id"] == rid and again["schema_version"] == changed["schema_version"]
    assert again["more_results"][0]["table"] == first["more_results"][0]["table"]
    assert "$step1.top" in str(again["template"])  # later steps keep following the leader, whoever it is
    assert client.post(f"/api/sessions/{sid}/results/nothing/recompute").status_code == 404


def measurements() -> pd.DataFrame:
    rng = np.random.default_rng(4)
    x = rng.normal(50, 8, 120)
    group = np.where(np.arange(120) % 2, "treated", "control")
    return pd.DataFrame({"x": x, "double_x": 2 * x + rng.normal(0, 5, 120), "noise": rng.normal(0, 1, 120), "arm": group,
                         "response": rng.normal(10, 1, 120) + 4 * (group == "treated"),
                         "subject": ["Chemistry", "chemistry ", "Physics", "Physics"] * 30})


def test_findings_match_independent_calculations():
    df = measurements()
    report = analyse(df, build_overview(df), depth="detailed")
    by_columns = {tuple(f["columns"]): f for f in report["findings"] if f["section"] in ("relationship", "group")}
    pair = by_columns[("x", "double_x")]
    assert pair["summary"].startswith(f"Pearson r = {df.x.corr(df.double_x):.2f}")
    gap = by_columns[("arm", "response")]
    medians = df.groupby("arm").response.median()
    assert {row["group"]: row["median"] for row in gap["table"]["rows"]} == pytest.approx(medians.to_dict())
    assert gap["p_adjusted"] < .001
    assert not any("noise" in f["columns"] for f in report["findings"] if f["section"] in ("relationship", "group"))
    spelling = next(f for f in report["findings"] if "inconsistent spellings" in f["title"])
    assert "Chemistry" in spelling["summary"]


def test_arithmetic_is_not_reported_as_a_discovery():
    report = analyse(students(), build_overview(students()), depth="detailed")
    assert any(f["title"] == "Total is calculated from other columns" for f in report["findings"])
    parts = {"Quiz", "Midsem", "Project", "Endsem"}
    assert not any(f["section"] == "relationship" and "Total" in f["columns"] and parts & set(f["columns"]) for f in report["findings"])


def test_an_objective_moves_related_findings_up():
    df = measurements()
    report = analyse(df, build_overview(df), objective="what explains response?")
    assert report["focus"] == ["response"] and "response" in report["findings"][0]["columns"]


def test_empty_and_tiny_files_do_not_break_the_analysis():
    for df in (pd.DataFrame({"a": [1.0], "b": ["x"]}), pd.DataFrame({"a": [None, None, None]})):
        assert analyse(df, build_overview(df))["findings"] is not None


def test_associations_exclude_arithmetic_and_match_spearman():
    reply = say(session("students"), "What factors are associated with Total?")
    rows = {r["variable"]: r for r in reply["result"]["table"]["rows"]}
    frame = S[["Total", "Attendance", "Quiz"]].astype(float).dropna()
    assert rows["Attendance"]["value"] == pytest.approx(frame.Total.rank().corr(frame.Attendance.rank()))
    assert rows["Quiz"]["built_in"] == "yes" and reply["result"]["table"]["rows"][0]["built_in"] == "no"
    assert "does not show that anything affects Total" in reply["explanation"]


def test_cause_questions_get_a_limitation_and_an_offer():
    sid = session("students")
    asked = say(sid, "Why is Total low?")
    assert asked["type"] == "clarify" and asked["options"][0] == "Show what is associated with Total"
    assert say(sid, "yes")["result"]["operation"] == "associations"
    assert say(sid, "and Attendance?")["result"]["facts"]["target"] == "Attendance"


def test_insights_can_be_requested_with_a_focus():
    reply = say(session("sales"), "Give me detailed insights about Revenue")
    assert reply["plan"]["params"] == {"depth": "detailed", "objective": "Revenue"}
    assert "Revenue" in reply["result"]["table"]["rows"][0]["finding"]


@pytest.mark.parametrize("name", list(DATASETS))
def test_every_suggested_question_is_answered_without_ai(name):
    sid = session(name)
    offered = client.get(f"/api/sessions/{sid}").json()["suggestions"]
    assert len(offered) >= 3 and offered == suggestions(client.get(f"/api/sessions/{sid}").json()["overview"])
    for question in offered:
        client.post(f"/api/sessions/{sid}/chat", json={"question": "reset", "allow_ai": False})
        assert say(sid, question)["type"] == "answer", question
