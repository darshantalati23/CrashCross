"""Black-box EDAgent question benchmark. Every case runs through the HTTP API with AI disabled.

    api/.venv/Scripts/python api/tests/benchmark.py [-v]

A case passes only if every checked turn passes. Expected numbers come from plain pandas on the
synthetic fixtures (datasets.py), so the application is never its own oracle.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

if __name__ == "__main__":  # pytest gets the same settings from conftest.py
    os.environ.update({"UPLOAD_RATE_PER_MIN": "100000", "CHAT_RATE_PER_MIN": "100000", "MAX_SESSIONS": "500",
                       "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "", "XAI_API_KEY": "", "GROQ_API_KEY": ""})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd
from fastapi.testclient import TestClient

from app.main import app
from datasets import csv_bytes, flowers, sales, sensors, students

S, SA, SE, FL = students(), sales(), sensors(), flowers()
V = "VELORA KUMAR FENWICK"


def mean(frame, column, **where):
    for key, value in where.items():
        frame = frame[frame[key] == value]
    return float(frame[column].mean())


def total(frame, column, **where):
    for key, value in where.items():
        frame = frame[frame[key] == value]
    return float(frame[column].sum())


def T(say, **expect):
    return (say, expect)


def C(category, dataset, *turns):
    return {"category": category, "dataset": dataset, "turns": list(turns)}


def metric(value, **where):
    """A numeric value expected in some result table row matching `where`."""
    return {"where": where, "value": value}


def compare(say, entity=V, **expect):
    return T(say, type="answer", op="compare_entity", entity=entity, **expect)


def chart(say, **spec):
    return T(say, type="answer", spec=spec)


CASES = [
    # --- deterministic numbers ---------------------------------------------------------------
    C("numeric", "students", T("What is the average Total?", type="answer", number=metric(S.Total.mean()))),
    C("numeric", "students", T("median Quiz", type="answer", number=metric(S.Quiz.median()))),
    C("numeric", "students", T("How many rows?", type="answer", number=metric(30))),
    C("numeric", "students", T("Count missing Project", type="answer", number=metric(2))),
    C("numeric", "students", T("maximum Midsem", type="answer", number=metric(S.Midsem.max()))),
    C("numeric", "students", T("standard deviation of Endsem", type="answer", number=metric(S.Endsem.std()))),
    C("numeric", "students", T("Average Total by Section", type="answer", number=metric(mean(S, "Total", Section="North"), group="North"))),
    C("numeric", "sales", T("total Revenue by Region", type="answer", number=metric(total(SA, "Revenue", Region="East"), group="East"))),
    C("numeric", "sales", T("sum of Units", type="answer", number=metric(SA.Units.sum()))),
    C("numeric", "sales", T("count distinct Customer", type="answer", number=metric(SA.Customer.nunique()))),
    C("numeric", "sensors", T("average Temperature by Station", type="answer", number=metric(mean(SE, "Temperature", Station="Beta"), group="Beta"))),
    C("numeric", "flowers", T("mean petal_length by species", type="answer", number=metric(mean(FL, "petal_length", species="setosa"), group="setosa"))),
    C("numeric", "students", T("Top 3 by Total", type="answer", op="rank", number=metric(S.Total.max()))),
    C("numeric", "students", T("Who has the highest Total?", type="answer", contains=S.loc[S.Total.astype(float).idxmax(), "Student Name"])),
    C("numeric", "students", T("How many students scored above 20 in Project?", type="answer", number=metric(int((S.Project > 20).sum())))),
    C("numeric", "sales", T("How many orders are in the North region?", type="answer", number=metric(int((SA.Region == "North").sum())))),
    C("numeric", "students", T("average Total of the South section", type="answer", number=metric(mean(S, "Total", Section="South")))),

    # --- entity spelling and identity resolution ----------------------------------------------
    C("entity", "students", compare("Compare Velora Fenwick with his classmates")),
    C("entity", "students", compare("Compare Velra Fenwick with his classmates")),
    C("entity", "students", compare("Compare Fenwick Velora with the class")),
    C("entity", "students", compare("Compare Velora Kumar with peers")),
    C("entity", "students", compare("Compare VELORA KUMAR FENWICK with the rest of the class")),
    C("entity", "students", compare("how is velora fenwick performing compared to classmates")),
    C("entity", "students", compare("Compare Priya Nair with classmates", "Priya Nair")),
    C("entity", "students", compare("Compare Mohammed Qureshi with classmates", "Mohammed Irfan Qureshi")),
    C("entity", "students", compare("Compare Jose Alvarez with classmates", "José Álvarez")),
    C("entity", "students", compare("Compare Riya Dsouza with classmates", "Riya D'Souza")),
    C("entity", "students", compare("Compare M. I. Qureshi with classmates", "Mohammed Irfan Qureshi")),
    C("entity", "students", compare("Compare Ananya Iyr with classmates", "Ananya Iyer")),
    C("entity", "students", compare("Compare Sidharth Rao with classmates", "Siddharth Rao")),
    C("entity", "students", compare("Compare Lavanya Krishnann with classmates", "Lavanya Krishnan")),
    C("entity", "students", T("Compare V. Fenwick with classmates", type="clarify", options=[V, "Vidya Fenwick"])),
    C("entity", "students", T("Compare Aarav Mehta with classmates", type="clarify")),
    C("entity", "students", T("Compare Kiran Patil with classmates", type="clarify", options=["Kiran Patel"])),
    C("entity", "students", T("Compare Zephyr Quill with classmates", not_type="answer")),
    C("entity", "students", T("What is the Total of Velra Fenwick?", type="answer", number=metric(71, **{"Student Name": V}))),
    C("entity", "students", T("Show the record for roll no 21CS999", type="answer", matches=0)),
    C("entity", "students", T("Show the record for roll no 21CS012", type="answer", matches=1, contains="Ananya Iyer")),
    C("entity", "students", T("What did Priyanka Nair score in Project?", type="answer", number=metric(int(S.Project[5]), **{"Student Name": "Priyanka Nair"}))),
    C("entity", "sales", T("total Revenue for Globx", type="answer", number=metric(total(SA, "Revenue", Customer="Globex")))),
    C("entity", "sales", T("total revenue in the Nroth region", type="answer", number=metric(total(SA, "Revenue", Region="North")))),
    C("entity", "students", T("average Total in the Soth section", type="answer", number=metric(mean(S, "Total", Section="South")))),
    C("entity", "sales", T("How many orders did Acme Crop place?", type="answer", number=metric(int((SA.Customer == "Acme Corp").sum())))),

    # --- column spelling ------------------------------------------------------------------------
    C("column", "students", T("average projct", type="answer", number=metric(S.Project.mean()))),
    C("column", "students", T("median midsm", type="answer", number=metric(S.Midsem.median()))),
    C("column", "students", T("mean of Atendance", type="answer", number=metric(S.Attendance.mean()))),
    C("column", "students", T("maximum quizz", type="answer", number=metric(S.Quiz.max()))),
    C("column", "students", T("average total by sectoin", type="answer", number=metric(mean(S, "Total", Section="East"), group="East"))),
    C("column", "sales", T("sum of revenu by regoin", type="answer", number=metric(total(SA, "Revenue", Region="West"), group="West"))),
    C("column", "sensors", T("average temprature by station", type="answer", number=metric(mean(SE, "Temperature", Station="Alpha"), group="Alpha"))),
    C("column", "flowers", T("mean petal lenght by species", type="answer", number=metric(mean(FL, "petal_length", species="virginica"), group="virginica"))),
    C("column", "sales", T("average unit price", type="answer", number=metric(SA["Unit Price"].mean()))),
    C("column", "students", chart("histogram of endsemm", chart_type="histogram", x="Endsem")),

    # --- multi-turn context -----------------------------------------------------------------------
    C("context", "students", compare("Compare Velora Fenwick with his classmates"), T("Dataset overview", type="answer", op="overview"),
      compare("How did he perform in the project?", columns=["Project"])),
    C("context", "students", compare("Compare Velora Fenwick with classmates"), compare("What about his midsem?", columns=["Midsem"])),
    C("context", "students", compare("Compare Velora Fenwick with classmates"), T("Show missing values", type="answer"),
      compare("and in quiz?", columns=["Quiz"])),
    C("context", "students", compare("Compare Priya Nair with classmates", "Priya Nair"), compare("Do the same for Rohan Das", "Rohan Das")),
    C("context", "students", compare("Compare Priya Nair with classmates", "Priya Nair"), T("Show this graphically", type="answer", figure=True)),
    C("context", "students", compare("Compare Velora Fenwick with classmates"), compare("Where can he improve?", explain="Project")),
    C("context", "students", chart("Show a histogram of Total", chart_type="histogram", x="Total"), chart("Change its colour to red", x="Total", colour="red")),
    C("context", "students", chart("Show a histogram of Total", x="Total"), chart("Make it intervals of 10", x="Total", bin_width=10)),
    C("context", "students", chart("Show a bar chart of Section", chart_type="bar", x="Section"), chart("Make it a pie chart", chart_type="pie", x="Section")),
    C("context", "students", T("Average Total by Section", type="answer"), chart("Show that as a bar chart", chart_type="bar", x="Section", y="Total")),
    C("context", "students", chart("Show a histogram of Midsem", x="Midsem"), chart("Now use Endsem instead", chart_type="histogram", x="Endsem")),
    C("context", "students", T("Average Total by Section", type="answer"), T("What about Quiz?", type="answer", number=metric(mean(S, "Quiz", Section="North"), group="North"))),
    C("context", "students", T("Average Total by Section", type="answer"), T("Now by Gender", type="answer", number=metric(mean(S, "Total", Gender="F"), group="F"))),
    C("context", "students", compare("Compare Velora Fenwick with classmates"), T("Dataset overview", type="answer"),
      T("What is the average Total?", type="answer"), compare("How does he rank in endsem?", columns=["Endsem"])),
    C("context", "students", chart("Show a bar chart of Gender", x="Gender"), chart("Group it by Section", x="Gender", color="Section")),
    C("context", "sales", T("total Revenue by Region", type="answer"), T("only for Widget", type="answer", number=metric(total(SA, "Revenue", Region="East", Product="Widget"), group="East"))),
    C("context", "sales", chart("Show a bar chart of Product", x="Product"), chart("Make it a donut", chart_type="donut", x="Product")),
    C("context", "students", compare("Compare Velora Fenwick with classmates"), compare("How about Karan Patel?", "Karan Patel")),
    C("context", "students", compare("Compare Velora Fenwick with classmates"), T("reset", not_type="error"), T("How did he do in project?", not_type="answer")),
    C("context", "students", chart("Show a histogram of Total", x="Total"), T("Dataset overview", type="answer"), chart("make the chart a box plot", chart_type="box", y="Total")),

    # --- clarification replies ----------------------------------------------------------------------
    C("clarify", "students", T("Compare V. Fenwick with classmates", type="clarify"), compare("Velora")),
    C("clarify", "students", T("Compare V. Fenwick with classmates", type="clarify"), compare("Vidya", "Vidya Fenwick")),
    C("clarify", "students", T("Compare V. Fenwick with classmates", type="clarify"), compare("the first one")),
    C("clarify", "students", T("Compare V. Fenwick with classmates", type="clarify"), compare("I mean Velora Kumar Fenwick")),
    C("clarify", "students", T("Compare Kiran Patil with classmates", type="clarify"), compare("Yes", "Kiran Patel")),
    C("clarify", "students", T("Compare Kiran Patil with classmates", type="clarify"), compare("yes, use that instead", "Kiran Patel")),
    C("clarify", "students", T("Compare Aarav Mehta with classmates", type="clarify"), compare("21CS004", "Aarav Mehta", number=metric(int(S.Quiz[3]), metric="Quiz", field="target"))),
    C("clarify", "students", T("Compare Aarav Mehta with classmates", type="clarify"), compare("roll no 21CS003", "Aarav Mehta", number=metric(int(S.Quiz[2]), metric="Quiz", field="target"))),
    C("clarify", "sales", T("Predict next year's Revenue", type="clarify"), T("yes", type="answer", figure=True)),
    C("clarify", "sales", T("Predict next year's Revenue", type="clarify"), T("no", type="decline")),
    C("clarify", "students", T("Compare V. Fenwick with classmates", type="clarify"), T("Dataset overview", type="answer", op="overview")),
    C("clarify", "sales", T("Predict next year's Revenue", type="clarify"), T("Yes, use that instead", type="answer", figure=True)),

    # --- complex analytical intentions ------------------------------------------------------------------
    C("complex", "students", compare("How is Velora performing compared with the rest of the class, and where can he improve?", explain="Project")),
    C("complex", "students", compare("Is Velra Fenwick doing well relative to classmates?")),
    C("complex", "students", compare("Compare Velora Fenwick with the other students in the South section", cohort=int((S.Section == "South").sum()))),
    C("complex", "students", chart("Show the distribution of Total in intervals of 10", x="Total", bin_width=10)),
    C("complex", "students", T("How many students are in each 10 mark band of Total?", type="answer", band_total=int(S.Total.notna().sum()))),
    C("complex", "students", chart("Pie chart of Section", chart_type="pie", x="Section")),
    C("complex", "students", T("Which section has the highest average Total?", type="answer", contains=str(S.groupby("Section").Total.mean().astype(float).idxmax()))),
    C("complex", "students", T("What factors are associated with Total?", type="answer", op="associations")),
    C("complex", "students", T("Is there a relationship between Attendance and Total?", type="answer", number=metric(float(S[["Attendance", "Total"]].astype(float).corr().iloc[0, 1]), field="r"))),
    C("complex", "students", T("Analyse this dataset and tell me the most interesting insights", type="answer", op="insights")),
    C("complex", "sales", chart("Show the monthly trend of total Revenue", chart_type="line", x="Order Date", y="Revenue", agg="sum")),
    C("complex", "sales", T("Which product earns the most revenue and how is it split across regions?", type="answer", steps=2,
                            contains=str(SA.groupby("Product").Revenue.sum().idxmax()))),
    C("complex", "students", T("Compare Total between male and female students", type="answer", number=metric(mean(S, "Total", Gender="M"), group="M"))),
    C("complex", "flowers", T("What distinguishes the species?", type="answer", op="associations", contains="petal")),
    C("complex", "students", T("Are there outliers in Attendance?", type="answer", op="outliers")),
    C("complex", "students", T("Which columns have missing values and how many students are affected?", type="answer", op="missingness")),
    C("complex", "students", T("Show students with Total below 50", type="answer", matches=int((S.Total < 50).sum()))),
    C("complex", "students", chart("Give me a box plot of Total for each Section", chart_type="box", x="Section", y="Total")),
    C("complex", "sensors", chart("How has Temperature changed over time for each Station?", chart_type="line", color="Station", y="Temperature")),
    C("complex", "students", T("Rank the sections by average Project marks", type="answer", number=metric(mean(S, "Project", Section="South"), group="South"))),

    # --- charts and custom intervals -------------------------------------------------------------------------
    C("chart", "students", chart("histogram of Total with bins of width 10", chart_type="histogram", x="Total", bin_width=10)),
    C("chart", "students", chart("histogram of Total with 8 bins", chart_type="histogram", x="Total", bins=8)),
    C("chart", "students", chart("Show Total in score bands 0-40, 40-60, 60-80, 80-100", x="Total", bin_edges=[0, 40, 60, 80, 100])),
    C("chart", "students", chart("donut chart of Gender", chart_type="donut", x="Gender")),
    C("chart", "students", chart("stacked bar chart of Section by Gender", chart_type="bar", x="Section", color="Gender", barmode="stack")),
    C("chart", "students", chart("violin plot of Total by Section", chart_type="violin", x="Section", y="Total")),
    C("chart", "students", chart("ecdf of Midsem", chart_type="ecdf", x="Midsem")),
    C("chart", "students", chart("scatter plot of Attendance vs Total with a trendline", chart_type="scatter", x="Attendance", y="Total", trendline=True)),
    C("chart", "students", chart("correlation heatmap", chart_type="heatmap")),
    C("chart", "students", chart("bar chart of average Endsem by Section", chart_type="bar", x="Section", y="Endsem", agg="mean")),
    C("chart", "students", chart("missing values chart", chart_type="missing")),
    C("chart", "students", chart("pie chart of Total in intervals of 20", chart_type="pie", x="Total", bin_width=20)),
    C("chart", "sales", chart("monthly line chart of Revenue by Order Date", chart_type="line", x="Order Date", y="Revenue", interval="month")),
    C("chart", "students", chart("grouped bar chart of average Total by Section and Gender", chart_type="bar", x="Section", y="Total", color="Gender", barmode="group")),

    # --- unsupported requests -------------------------------------------------------------------------------------
    C("unsupported", "students", T("Predict Velora's marks next semester", not_type="answer")),
    C("unsupported", "students", T("Write python code to train a model", type="decline")),
    C("unsupported", "students", T("Delete the rows with missing Project", type="decline")),
    C("unsupported", "students", T("Why did Velora score low in Project?", not_type="answer")),
    C("unsupported", "students", T("Email these results to the class", type="decline")),
]


def results_of(reply: dict) -> list[dict]:
    first = reply.get("result")
    return [first, *reply.get("more_results", [])] if first else []


def _close(actual, expected) -> bool:
    try:
        return abs(float(actual) - float(expected)) <= max(1e-6, 1e-6 * abs(float(expected)))
    except (TypeError, ValueError):
        return False


def _has_number(results, spec) -> bool:
    where = dict(spec["where"])
    field = where.pop("field", None)
    for result in results:
        for row in (result.get("table") or {}).get("rows", []):
            if all(str(row.get(k)) == str(v) for k, v in where.items()):
                values = [row.get(field)] if field else list(row.values())
                if any(_close(v, spec["value"]) for v in values):
                    return True
        if not where:
            facts = result.get("facts") or {}
            if any(_close(v, spec["value"]) for k, v in facts.items() if not field or k == field):
                return True
    return False


def check(reply: dict, expect: dict) -> str | None:
    """Return a reason for failure, or None."""
    kind = reply.get("type") or f"http {reply.get('error', {}).get('code')}"
    results = results_of(reply)
    text = str(reply.get("explanation") or reply.get("message") or "")
    if "type" in expect and kind != expect["type"]:
        return f"type {kind} != {expect['type']}: {text[:120]}"
    if "not_type" in expect and (kind == expect["not_type"] or kind.startswith("http")):
        return f"type should not be {kind}: {text[:120]}"
    if "op" in expect and not any(r.get("operation") == expect["op"] for r in results):
        return f"operation {[r.get('operation') for r in results]} != {expect['op']}"
    if "entity" in expect and not any((r.get("facts") or {}).get("entity") == expect["entity"] for r in results):
        return f"entity {[(r.get('facts') or {}).get('entity') for r in results]} != {expect['entity']}"
    if "columns" in expect:
        got = [[row.get("metric") for row in (r.get("table") or {}).get("rows", [])] for r in results if r.get("operation") == "compare_entity"]
        if expect["columns"] not in got:
            return f"metrics {got} != {expect['columns']}"
    if "options" in expect:
        got = reply.get("options") or []
        if not set(expect["options"]) <= set(got):
            return f"options {got} missing {expect['options']}"
    if "number" in expect and not _has_number(results, expect["number"]):
        return f"number {expect['number']} not found: {text[:120]}"
    if "contains" in expect and expect["contains"].lower() not in (text + str([r.get("table") for r in results])).lower():
        return f"'{expect['contains']}' not in answer"
    if "explain" in expect and expect["explain"].lower() not in text.lower():
        return f"explanation lacks '{expect['explain']}'"
    if "matches" in expect and not any((r.get("evidence") or {}).get("rows_matched") == expect["matches"] for r in results):
        return f"rows_matched {[(r.get('evidence') or {}).get('rows_matched') for r in results]} != {expect['matches']}"
    if "figure" in expect and not any(r.get("figure") for r in results):
        return "no figure"
    if "cohort" in expect and not any((r.get("facts") or {}).get("cohort_rows") == expect["cohort"] for r in results):
        return f"cohort rows {[(r.get('facts') or {}).get('cohort_rows') for r in results]} != {expect['cohort']}"
    if "band_total" in expect and not any(
            sum(row.get("count") or 0 for row in (r.get("table") or {}).get("rows", [])) == expect["band_total"] for r in results):
        return "band counts do not add up to the valid population"
    if "steps" in expect and len(results) < expect["steps"]:
        return f"only {len(results)} result step(s)"
    if "spec" in expect:
        specs = [r.get("spec") or {} for r in results if r.get("figure")]
        if not any(all(spec.get(k) == v for k, v in expect["spec"].items()) for spec in specs):
            return f"chart spec {specs} lacks {expect['spec']}"
    return None


def run_case(client: TestClient, case: dict) -> str | None:
    upload = client.post("/api/sessions", files={"file": (case["dataset"] + ".csv", csv_bytes(case["dataset"]), "text/csv")})
    path = "/api/sessions/" + upload.json()["session_id"]
    try:
        for number, (say, expect) in enumerate(case["turns"], 1):
            reply = client.post(path + "/chat", json={"question": say, "allow_ai": False}).json()
            if reason := check(reply, expect):
                return f"turn {number} “{say}”: {reason}"
        return None
    finally:
        client.delete(path)


def run(verbose: bool = False) -> dict[str, tuple[int, int, list[str]]]:
    client = TestClient(app, raise_server_exceptions=False)
    scores: dict[str, list] = {}
    for case in CASES:
        entry = scores.setdefault(case["category"], [0, 0, []])
        entry[1] += 1
        try:
            failure = run_case(client, case)
        except Exception as error:  # the benchmark must finish even on a crashing case
            failure = f"{case['turns'][0][0]}: {type(error).__name__}: {error}"
        if failure:
            entry[2].append(failure)
        else:
            entry[0] += 1
    if verbose:
        for name, (_, _, failures) in scores.items():
            for failure in failures:
                print(f"  [{name}] {failure}")
    return {name: tuple(entry) for name, entry in scores.items()}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import logging
    logging.disable(logging.CRITICAL)
    scores = run(verbose="-v" in sys.argv)
    for name, (passed, count, _) in scores.items():
        print(f"{name:12} {passed:3}/{count:<3} {100 * passed / count:5.1f}%")
    passed, count = sum(s[0] for s in scores.values()), sum(s[1] for s in scores.values())
    print(f"{'ALL':12} {passed:3}/{count:<3} {100 * passed / count:5.1f}%")
