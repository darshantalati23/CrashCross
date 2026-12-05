"""Phase 3 workflows with synthetic uploads and pandas reference calculations."""

import io
import json

import pandas as pd
import pytest

from app.memory import Memory
from app.plans import plan, step
from app.privacy import mask_question
from app.profile import build_overview
from app.verify import review
from datasets import flowers, sales, students, transactions
from test_api import _fake, client, upload
from test_plans import say, session
from test_report import report


@pytest.fixture
def grades():
    # Include both exact cutoffs, tied scores, and a missing total in the uploaded workbook.
    data = students().iloc[:9][["Roll No", "Student Name", "Section", "Quiz", "Midsem", "Total"]].copy()
    data["Total"] = pd.array([38, 28, 29, 38, 19, 30, 31, 20, None], dtype="Int64")
    workbook = io.BytesIO()
    data.to_excel(workbook, engine="openpyxl", index=False)
    payload = upload("Synthetic grades.xlsx", workbook.getvalue()).json()
    return data, payload["session_id"]


@pytest.mark.parametrize("question, select", [
    ("who has scored 38 marks? list them", lambda total: total.eq(38)),
    ("who has above 28 marks? list them", lambda total: total.gt(28)),
    ("Who got 38?", lambda total: total.eq(38)),
    ("Who scored at least 30?", lambda total: total.ge(30)),
    ("List people between 20 and 30", lambda total: total.between(20, 30)),
    ("Show students with Total > 28", lambda total: total.gt(28)),
])
def test_marks_list_the_matching_records(grades, question, select):
    data, sid = grades
    answer = say(sid, question)
    assert answer["type"] == "answer", answer
    assert answer["provider"] == "local"
    expected = data.loc[select(data.Total), ["Roll No", "Student Name", "Total"]]
    result = answer["result"]
    assert result["facts"]["matches"] == len(expected)
    assert [(r["Roll No"], r["Student Name"], r["Total"]) for r in result["table"]["rows"]] == list(expected.itertuples(index=False, name=None))


def test_follow_ups_sort_and_average_the_filtered_population(grades):
    data, sid = grades
    matched = data[data.Total > 28]
    say(sid, "Show students above 28")
    ordered = say(sid, "Sort them by marks")["result"]["table"]["rows"]
    assert [row["Total"] for row in ordered] == sorted(matched.Total)
    average = say(sid, "What is their average?")["result"]["table"]["rows"][0]
    assert average["value"] == pytest.approx(matched.Total.mean()) and average["rows"] == len(matched)


def test_below_average_uses_the_nonmissing_values_and_counts_matching_rows(grades):
    data, sid = grades
    reply = say(sid, "How many scored below average?")
    assert reply["result"]["table"]["rows"][0]["value"] == pytest.approx(data.Total.mean())
    assert reply["more_results"][0]["table"]["rows"][0]["value"] == int(data.Total.lt(data.Total.mean()).sum())


def test_ambiguous_scores_get_a_column_choice():
    data = b"Name,Quiz Score,Exam Score\nAda,28,31\nNoah,31,28\nMaya,35,35\n"
    sid = upload("scores.csv", data).json()["session_id"]
    reply = say(sid, "Who scored 28 marks?")
    assert reply["type"] == "clarify" and reply["options"] == ["Quiz Score", "Exam Score"]
    chosen = say(sid, reply["question"], clarification_id=reply["clarification_id"], choice=1)
    assert [row["Name"] for row in chosen["result"]["table"]["rows"]] == ["Noah"]


def test_sales_row_list_keeps_total_and_pages_without_losing_filters():
    data = sales()
    sid = session("sales")
    expected = data.loc[data.Revenue > 100, "Order ID"].tolist()
    first = say(sid, "Which transactions had Revenue above 100?")["result"]
    second = say(sid, "Show the next page")["result"]
    assert first["facts"]["matches"] == second["facts"]["matches"] == len(expected)
    assert first["evidence"]["output_truncated"] and second["facts"]["offset"] == 50
    assert [r["Order ID"] for page in (first, second) for r in page["table"]["rows"]] == expected[:100]


def test_sales_aggregate_and_correction_keep_the_intended_population():
    data = sales()
    sid = session("sales")
    asked = say(sid, "Average Revenue for East")["result"]["table"]["rows"][0]
    corrected = say(sid, "No, I meant West")["result"]["table"]["rows"][0]
    assert [asked["value"], corrected["value"]] == pytest.approx([data.loc[data.Region.eq(g), "Revenue"].mean() for g in ("East", "West")])
    leaders = say(sid, "Who are the top 3 customers by total Revenue?")["result"]["table"]["rows"]
    expected = data.groupby("Customer").Revenue.sum().nlargest(3)
    assert {row["group"]: row["value"] for row in leaders} == pytest.approx(expected.to_dict())


def test_group_comparison_produces_computed_values_and_a_chart():
    reply = say(session("flowers"), "Compare the average sepal_length across species and plot it")
    means = flowers().groupby("species").sepal_length.mean()
    assert {row["group"]: row["value"] for row in reply["result"]["table"]["rows"]} == pytest.approx(means.to_dict())
    assert reply["more_results"][0]["figure"]


def test_partial_name_and_spelling_correction_still_resolve_the_same_record():
    sid = session("sales")
    data = sales()
    umbrella = data.loc[data.Customer.eq("Umbrella Ltd"), "Revenue"].sum()
    assert say(sid, "How much total Revenue did Umbrella bring in?")["result"]["table"]["rows"][0]["value"] == pytest.approx(umbrella)
    assert say(sid, "mean Unit Prise")["result"]["table"]["rows"][0]["value"] == pytest.approx(data["Unit Price"].mean())


def test_signed_value_listing_gives_an_exact_count():
    reply = say(session("transactions"), "List transactions with Amount below zero")
    expected = transactions().query("Amount < 0")
    assert reply["result"]["facts"]["matches"] == len(expected)
    assert [row["Txn ID"] for row in reply["result"]["table"]["rows"]] == expected["Txn ID"].head(50).tolist()


def test_provider_needs_explicit_consent_and_rejects_changed_bound(monkeypatch):
    data = sales()
    ov = build_overview(data)
    wrong = plan(step("lookup_rows", filters=[{"column": "Revenue", "op": "gte", "value": 101.25}]))
    assert not data.Revenue.eq(101.25).any()
    assert review("Which transactions had Revenue above 101.25?", wrong, data, ov, Memory()).problems

    sid = session("sales")
    question = "For records where Region equals East, what was the combined Revenue?"
    correct = plan(step("aggregate", target="Revenue", agg="sum",
                        filters=[{"column": "Region", "op": "eq", "value": "East"}]))
    fake = _fake(monkeypatch, [json.dumps(correct)])
    local = client.post(f"/api/sessions/{sid}/chat", json={"question": question, "interpret": True}).json()
    assert local["type"] == "decline" and not fake.messages.calls
    assisted = say(sid, question, allow_ai=True)
    assert assisted["type"] == "answer", assisted
    assert len(fake.messages.calls) == 1 and "interpretation" not in assisted
    assert assisted["result"]["table"]["rows"][0]["value"] == pytest.approx(data.loc[data.Region.eq("East"), "Revenue"].sum())


def test_explicit_unknown_names_are_masked_without_reusing_a_typed_placeholder():
    data = students()
    sent, labels = mask_question('Compare the record named "Xiu Example" with ENTITY_1', data, build_overview(data))
    assert "Xiu Example" not in sent and labels == {"ENTITY_2": "Xiu Example"}


@pytest.mark.parametrize("name, objective, evidence", [
    ("students", "Total", ("Associations with Total", "Missingness patterns", "Built-in relationships")),
    ("sales", "Revenue", ("Associations with Revenue", "Revenue is calculated from other columns", "Unit Price")),
    ("sensors", "Temperature", ("Associations with Temperature", "Temperature rises over time")),
    ("survey", "Satisfaction", ("Associations with Satisfaction", "Monthly Spend")),
])
def test_detailed_report_adds_dataset_specific_investigations(name, objective, evidence):
    sid = session(name)
    quick = report(sid, objective=objective).text
    detailed = report(sid, depth="detailed", objective=objective).text
    assert evidence[0] not in quick
    assert all(item.replace("'", "&#x27;") in detailed for item in evidence)
    assert "default-src 'none'" in detailed
