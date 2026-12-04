"""Restoring a saved workspace, and protecting a small server from heavy or oversized requests."""

import threading

import pytest

from app import chat, util
from datasets import students
from test_api import client, upload
from test_charts import draw
from test_plans import say, session

S = students()


def recipe(payload):
    """What the website saves: settings and the descriptions of results (see web/src/edagent/workspace.ts)."""
    scope = payload["scope"]
    return {"roles": {c["name"]: c["role"] for c in payload["overview"]["column_info"] if c["role_source"] == "user"},
            "date_formats": payload["date_formats"], "filters": scope["filters"] if scope else [],
            "filter_mode": scope["mode"] if scope else "all",
            "results": [{"kind": "chart", "spec": r["spec"], "global_filters": r["global_filters"]} if r["kind"] == "chart"
                        else {"kind": "chat", "question": r["question"], "plan": r.get("template") or r["plan"]}
                        for r in payload["results"]]}


def restore(sid, body):
    response = client.post(f"/api/sessions/{sid}/restore", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_saved_workspace_is_rebuilt_with_the_same_numbers(monkeypatch):
    sid = session("students")
    client.post(f"/api/sessions/{sid}/roles", json={"roles": {"Quiz": "categorical"}})
    client.post(f"/api/sessions/{sid}/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "South"}]})
    draw(sid, chart_type="bar", x="Gender", y="Total", agg="mean")
    say(sid, "Average Midsem by Gender")
    say(sid, "Which section has the highest average Total and what is its average Midsem?")
    before = client.get(f"/api/sessions/{sid}").json()
    assert len(before["results"]) == 3

    async def no_ai(*args, **kwargs):
        raise AssertionError("restoring must not call a provider")
    monkeypatch.setattr(chat, "_ai_plan", no_ai)
    after = restore(session("students"), recipe(before))

    assert after["skipped"] == []
    assert after["scope"]["description"] == before["scope"]["description"]
    assert [c["role"] for c in after["overview"]["column_info"]] == [c["role"] for c in before["overview"]["column_info"]]
    tables = lambda payload: [[r.get("result", r)["table"], *(m["table"] for m in r.get("more_results", []))] for r in payload["results"]]
    assert tables(after) == tables(before)
    assert [r.get("question") for r in after["results"]] == [r.get("question") for r in before["results"]]
    chart = after["results"][0]["table"]["rows"]
    south = S[S.Section == "South"].groupby("Gender").Total.mean()
    assert {row["x"]: row["value"] for row in chart} == pytest.approx(south.to_dict())


@pytest.mark.parametrize("item", [
    {"kind": "chat", "plan": {"operation": "run_python", "params": {"code": "1"}}},
    {"kind": "chat", "plan": {"steps": "all"}},
    {"kind": "chat", "plan": {}},
    {"kind": "chat", "plan": {"operation": "aggregate", "params": {"column": "Nope", "agg": "mean"}}},
    {"kind": "chart"},
    {"kind": "chart", "spec": {"chart_type": "radar"}},
])
def test_restore_only_runs_approved_valid_work_and_reports_the_rest(item):
    good = {"kind": "chart", "spec": {"chart_type": "bar", "x": "Section"}}
    after = restore(session("students"), {"results": [item, good]})
    assert len(after["skipped"]) == 1 and after["skipped"][0].startswith("Result 1 could not be rebuilt")
    assert len(after["results"]) == 1


def test_settings_that_no_longer_fit_are_reported_not_applied():
    after = restore(session("students"), {"roles": {"Gone": "numeric"}, "filters": [{"column": "Gone", "op": "eq", "value": 1}]})
    assert len(after["skipped"]) == 2 and after["scope"] is None and after["schema_version"] == 1


def test_restore_size_is_bounded():
    item = {"kind": "chart", "spec": {"chart_type": "bar", "x": "Section"}}
    assert client.post(f"/api/sessions/{session('students')}/restore", json={"results": [item] * 31}).status_code == 422


def test_a_full_queue_is_refused_and_changes_nothing(monkeypatch):
    sid = session("students")
    full = threading.BoundedSemaphore(1)
    full.acquire()
    monkeypatch.setattr(util, "_slots", full)
    response = client.post(f"/api/sessions/{sid}/roles", json={"roles": {"Quiz": "categorical"}})
    assert response.status_code == 429 and response.json()["error"]["code"] == "server_busy"
    assert client.post(f"/api/sessions/{sid}/report", json={}).status_code == 429
    after = client.get(f"/api/sessions/{sid}").json()
    assert after["schema_version"] == 1
    assert next(c for c in after["overview"]["column_info"] if c["name"] == "Quiz")["kind"] == "numeric"


def test_queue_slots_are_returned_after_use(monkeypatch):
    one = threading.BoundedSemaphore(1)
    monkeypatch.setattr(util, "_slots", one)
    sid = session("students")
    for _ in range(3):
        draw(sid, chart_type="bar", x="Section")
    assert one.acquire(timeout=2)


def test_an_oversized_body_is_refused_before_it_is_read():
    response = upload("huge.csv", b"a\n" + b"1\n" * (11 * 1024 * 1024))
    assert response.status_code == 413 and response.json()["error"]["code"] == "too_large"
