"""Every part of a question must be applied, stated as an assumption, or refused: never dropped quietly.

Covers the development question set, the new share and group-threshold operations against plain
pandas, and the review every AI-written plan must pass.
"""

import json

import pandas as pd
import pytest

import devset
from app.ingest import analysis_view
from app.memory import Memory
from app.operations import OpError, run_operation
from app.sessions import store
from app.verify import review
from datasets import DATASETS, csv_bytes
from test_api import _fake, client, upload

SALES = DATASETS["sales"]()


@pytest.fixture(scope="module")
def sales():
    sid = upload("sales.csv", csv_bytes("sales")).json()["session_id"]
    session = store.get(sid)
    return sid, analysis_view(session.df), session.overview


def test_development_questions_are_never_answered_wrongly():
    outcomes = devset.run()
    wrong = [f"({dataset}) {say}: {why}" for dataset, say, outcome, why in outcomes if outcome == "WRONG"]
    assert not wrong, "\n".join(wrong)
    assert sum(outcome == "correct" for _, _, outcome, _ in outcomes) / len(outcomes) >= 0.97


def test_share_of_rows_and_of_a_sum_match_pandas(sales):
    _, df, overview = sales
    over = SALES["Units"] > 20
    rows = run_operation("share", df, overview, {"part": [{"column": "Units", "op": "gt", "value": 20}], "group_by": "Region"})
    expected = over.groupby(SALES["Region"]).mean() * 100
    assert {r["group"]: r["percent"] for r in rows["table"]["rows"]} == pytest.approx(expected.to_dict(), abs=0.01)
    money = run_operation("share", df, overview, {"part": [{"column": "Region", "op": "eq", "value": "East"}],
                                                  "agg": "sum", "target": "Revenue"})
    assert money["table"]["rows"][0]["percent"] == pytest.approx(
        100 * SALES.loc[SALES["Region"] == "East", "Revenue"].sum() / SALES["Revenue"].sum(), abs=0.01)


def test_group_threshold_keeps_only_groups_that_pass_it(sales):
    _, df, overview = sales
    totals = SALES.groupby("Customer")["Revenue"].sum()
    limit = float(totals.median())
    result = run_operation("group_aggregate", df, overview, {"group_by": "Customer", "target": "Revenue", "agg": "sum",
                                                             "having": {"op": "gt", "value": limit}})
    assert {r["group"] for r in result["table"]["rows"]} == set(totals[totals > limit].index)
    assert result["facts"]["groups_total"] == len(totals)
    for bad in ({"op": "near", "value": 1}, {"op": "gt", "value": "lots"}, {"op": "gt"}):
        with pytest.raises(OpError):
            run_operation("group_aggregate", df, overview, {"group_by": "Customer", "target": "Revenue", "agg": "sum", "having": bad})


def _plan(operation, **params):
    return {"type": "plan", "operation": operation, "params": params}


BY_REGION = {"group_by": "Region", "target": "Units", "agg": "sum"}
OUTSIDE_EAST = [{"column": "Region", "op": "ne", "value": "East"}]


@pytest.mark.parametrize("question, plan, fault", [
    ("total units by region outside East", _plan("group_aggregate", **BY_REGION), "conditions on Region"),
    ("total units by region outside East", _plan("group_aggregate", **BY_REGION,
                                                 filters=[{"column": "Region", "op": "eq", "value": "East"}]), "conditions on Region"),
    ("total units by region", _plan("group_aggregate", **BY_REGION, filters=OUTSIDE_EAST), "does not state"),
    ("which region has the lowest total units?", _plan("group_aggregate", **BY_REGION), "lowest"),
    ("top 2 regions by total units", _plan("group_aggregate", **BY_REGION), "2 entries"),
    ("which customers have total revenue above 5000?", _plan("group_aggregate", group_by="Customer", target="Revenue", agg="sum"),
     "threshold"),
    ("median units by region", _plan("group_aggregate", **BY_REGION), "median"),
    ("total units", _plan("aggregate", target="Units", agg="sum", filters="Region"), "unsupported shape"),
])
def test_ai_plans_that_change_the_question_are_rejected(sales, question, plan, fault):
    _, df, overview = sales
    found = review(question, plan, df, overview, Memory())
    assert found.problems and fault in "; ".join(found.problems), found


@pytest.mark.parametrize("question, plan", [
    ("total units by region outside East", _plan("group_aggregate", **BY_REGION, filters=OUTSIDE_EAST)),
    ("which region has the lowest total units?", _plan("group_aggregate", **BY_REGION, order="asc", top_n=1)),
    ("which customers have total revenue above 5000?",
     _plan("group_aggregate", group_by="Customer", target="Revenue", agg="sum", having={"op": "gt", "value": 5000})),
    ("total units for North and for South", {"type": "plan", "steps": [
        {"operation": "aggregate", "params": {"target": "Units", "agg": "sum", "filters": [{"column": "Region", "op": "eq", "value": r}]}}
        for r in ("North", "South")]}),
])
def test_faithful_ai_plans_pass(sales, question, plan):
    _, df, overview = sales
    found = review(question, plan, df, overview, Memory())
    assert not found.problems and not found.refusal, found


def test_ai_follow_up_keeps_the_rows_of_the_previous_result(sales):
    _, df, overview = sales
    memory = Memory()
    memory.record("total units for East", [{"operation": "aggregate", "params": {
        "target": "Units", "agg": "sum", "filters": [{"column": "Region", "op": "eq", "value": "East"}]}}], "")
    found = review("and the median units?", _plan("aggregate", target="Units", agg="median"), df, overview, memory)
    assert not found.problems, found
    assert found.plan["params"]["filters"] == [{"column": "Region", "op": "eq", "value": "East"}] and found.notes


QUESTION = {"question": "Would a cautious investor care about total units outside East?", "allow_ai": True}


def test_rejected_ai_plan_is_corrected_once(monkeypatch, sales):
    sid = sales[0]
    faithful = _plan("aggregate", target="Units", agg="sum", filters=OUTSIDE_EAST)
    fake = _fake(monkeypatch, [json.dumps(_plan("aggregate", target="Units", agg="sum")), json.dumps(faithful)])
    reply = client.post(f"/api/sessions/{sid}/chat", json=QUESTION).json()
    assert reply["type"] == "answer" and len(fake.messages.calls) == 2
    assert reply["result"]["table"]["rows"][0]["value"] == SALES.loc[SALES["Region"] != "East", "Units"].sum()
    correction = fake.messages.calls[1]["messages"][0]["content"]
    assert "rejected" in correction and "conditions on Region" in correction
    assert not any(name in correction for name in pd.unique(SALES["Customer"]))  # reasons name columns, never data


def test_ai_plan_that_stays_wrong_is_not_run(monkeypatch, sales):
    sid = sales[0]
    unfiltered = json.dumps(_plan("aggregate", target="Units", agg="sum"))
    fake = _fake(monkeypatch, [unfiltered, unfiltered])
    reply = client.post(f"/api/sessions/{sid}/chat", json=QUESTION).json()
    assert reply["type"] == "decline" and "was not run" in reply["message"] and "result" not in reply
    assert len(fake.messages.calls) == 2
