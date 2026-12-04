"""The automatic EDA report and session exports: content, numbers, escaping and offline use."""

import io
import re
import zipfile

import pytest

from app import main
from app.charts import CHART_TYPES, build_chart
from app.eda_report import SECTIONS
from app.svg import render
from datasets import sales, students
from test_api import client, upload
from test_charts import draw
from test_plans import session

S, SA = students(), sales()


def report(sid, **body):
    response = client.post(f"/api/sessions/{sid}/report", json=body)
    assert response.status_code == 200, response.text
    return response


def cells(document, label):
    """The cells of the first table row that starts with `label`."""
    row = re.search(rf"<tr><td>{re.escape(label)}</td>(.*?)</tr>", document).group(1)
    return re.findall(r"<td>(.*?)</td>", row)


def test_report_needs_no_prior_analysis_and_is_self_contained():
    response = report(session("students"))
    assert response.headers["content-type"].startswith("text/html")
    assert 'filename="edagent_students_eda_quick.html"' in response.headers["content-disposition"]
    document = response.text
    for number, title in enumerate(SECTIONS.values(), 1):
        assert f"<h2>{number}. {title}</h2>" in document
    assert "<svg" in document and "default-src 'none'" in document
    assert not re.search(r"<script|<link|<img|<iframe|\ssrc=|url\(|href=['\"]https?:", document, re.I)


def test_report_numbers_match_pandas():
    document = report(session("students")).text
    assert cells(document, "Rows analysed") == ["30"]
    assert cells(document, "Missing cells") == [str(int(S.isna().sum().sum()))]
    midsem = cells(document, "Midsem")  # first row naming the column is the profile: role, dtype, missing, ...
    assert midsem[0] == "numeric"
    summary = re.search(r"<h3>Numeric columns</h3>.*?<tr><td>Midsem</td>(.*?)</tr>", document).group(1)
    values = re.findall(r"<td>(.*?)</td>", summary)  # values, missing, mean, sd, min, Q1, median, Q3, max
    assert float(values[2]) == pytest.approx(S.Midsem.mean(), abs=.01)
    assert float(values[6]) == pytest.approx(S.Midsem.median())
    assert float(values[8]) == S.Midsem.max()


def test_figures_are_numbered_in_reading_order():
    document = report(session("students"), depth="detailed").text
    numbers = [int(n) for n in re.findall(r"<b>Figure (\d+)\.</b>", document)]
    assert numbers == list(range(1, len(numbers) + 1)) and len(numbers) >= 6


def test_objective_ranks_named_columns_first():
    sid = session("students")
    document = report(sid, objective="What relates to Attendance?").text
    assert "findings involving Attendance are ranked first" in document
    first = re.search(r"id='F1'><h3>.*?</h3>", document).group(0)
    assert "Attendance" in first
    assert "names no column of this file" in report(sid, objective="Is anything odd?").text


def test_report_describes_only_the_filtered_rows():
    sid = session("students")
    client.post(f"/api/sessions/{sid}/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "South"}]})
    document = report(sid).text
    assert cells(document, "Rows analysed") == [str(int((S.Section == "South").sum()))]
    assert "passing the filter “Section = South”" in document


def test_a_repeated_request_is_served_from_the_cache(monkeypatch):
    calls = []
    real = main.build_report
    monkeypatch.setattr(main, "build_report", lambda *a, **k: calls.append(1) or real(*a, **k))
    sid = session("students")
    assert report(sid).text == report(sid).text and len(calls) == 1
    report(sid, depth="detailed")
    client.post(f"/api/sessions/{sid}/filters", json={"filters": [{"column": "Gender", "op": "eq", "value": "F"}]})
    report(sid, depth="detailed")
    assert len(calls) == 3


def test_report_input_is_validated():
    sid = session("students")
    assert client.post(f"/api/sessions/{sid}/report", json={"depth": "huge"}).status_code == 422
    assert client.post(f"/api/sessions/{sid}/report", json={"objective": "x" * 301}).status_code == 422
    assert client.post("/api/sessions/nothing/report", json={}).status_code == 404


def test_hostile_text_in_the_file_stays_text():
    rows = "\n".join(f'"</td><img src=x onerror=alert(1)>",{i},{i * 2 + i % 3}' for i in range(30))
    rows += "\n" + "\n".join(f'"plain \'quoted\'",{i},{i}' for i in range(12))
    data = ('"<script>alert(1)</script>",a,b\n' + rows).encode()
    sid = upload("<b>x.csv", data).json()["session_id"]
    document = report(sid, objective="<svg onload=alert(2)>", depth="detailed").text
    assert not re.search(r"<script|<img|<svg onload|<b>x", document, re.I)
    assert "&lt;script&gt;alert(1)" in document


def test_fixed_values_per_group_are_not_presented_as_an_effect():
    document = report(session("sales")).text
    assert "Unit Price is fixed within each Product" in document
    assert "Unit Price differs by Product" not in document


@pytest.mark.parametrize("spec", [
    {"chart_type": "histogram", "x": "Total"}, {"chart_type": "bar", "x": "Section"},
    {"chart_type": "bar", "x": "Section", "color": "Gender", "barmode": "stack"}, {"chart_type": "pie", "x": "Section"},
    {"chart_type": "donut", "x": "Gender"}, {"chart_type": "line", "x": "Midsem", "y": "Total"},
    {"chart_type": "scatter", "x": "Midsem", "y": "Total", "trendline": True}, {"chart_type": "box", "x": "Section", "y": "Total"},
    {"chart_type": "violin", "y": "Total"}, {"chart_type": "ecdf", "x": "Total", "color": "Gender"},
    {"chart_type": "missing"}, {"chart_type": "heatmap", "columns": ["Quiz", "Midsem", "Total"]},
])
def test_every_chart_type_has_a_static_drawing(spec):
    drawing = render(build_chart(S, spec)["figure"])
    assert drawing.startswith("<svg") and drawing.endswith("</svg>") and "nan" not in drawing


def test_the_static_drawing_covers_every_chart_type():
    marks = test_every_chart_type_has_a_static_drawing.pytestmark[0].args[1]
    assert {spec["chart_type"] for spec in marks} == set(CHART_TYPES)


def test_session_export_works_offline_and_records_filters():
    sid = session("students")
    client.post(f"/api/sessions/{sid}/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "South"}]})
    draw(sid, chart_type="bar", x="Gender")
    document = client.get(f"/api/sessions/{sid}/export/report.html").text
    assert "<svg" in document and "Global filters at export" in document
    assert client.get(f"/api/sessions/{sid}/export/results.json").json()["global_filters"]["rows"] == int((S.Section == "South").sum())
    bundle = zipfile.ZipFile(io.BytesIO(client.get(f"/api/sessions/{sid}/export/bundle.zip").content))
    assert "<svg" in bundle.read("report.html").decode()
