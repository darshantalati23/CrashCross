"""Bands, chart types and global filters, checked against plain pandas."""

import numpy as np
import pandas as pd
import pytest

from app.bins import BinError, make
from app.charts import build_chart
from datasets import sales, students
from test_api import client, upload
from test_plans import say, session

S, SA = students(), sales()


def draw(sid, **spec):
    response = client.post(f"/api/sessions/{sid}/charts", json=spec)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_width_of_ten_is_not_ten_bins():
    total = S.Total.dropna().astype(float)
    wide = make(total, {"bin_width": 10})
    assert set(np.diff(wide.edges)) == {10.0} and wide.edges[0] == total.min() // 10 * 10
    assert len(make(total, {"bins": 10}).labels) == 10


@pytest.mark.parametrize("closed,expected", [("left", [1, 3]), ("right", [3, 1])])
def test_boundary_values_follow_the_chosen_edge(closed, expected):
    bands = make(pd.Series([0, 10, 10, 20]), {"bin_edges": [0, 10, 20], "closed": closed})
    assert [row["count"] for row in bands.table(pd.Series([0, 10, 10, 20]))[0]] == expected


def test_values_outside_the_bands_are_counted_not_dropped():
    values = pd.Series([-1, 5, 25, None])
    bands = make(values, {"bin_edges": [0, 10, 20], "bin_labels": ["low", "high"]})
    _, left = bands.table(values)
    assert left == {"in_bands": 1, "missing": 1, "below_range": 1, "above_range": 1}
    assert bands.column(values).tolist() == [None, "low", None, None]


@pytest.mark.parametrize("spec", [{"bin_width": 0}, {"bin_width": 10, "bins": 5}, {"bin_edges": [1, 1]}, {"bins": 500},
                                  {"bin_width": 1e-9}, {"bin_edges": [0, 1], "bin_labels": ["a", "b"]}])
def test_invalid_bands_are_rejected(spec):
    with pytest.raises(BinError):
        make(pd.Series([0, 1000]), spec)


def test_histogram_table_matches_numpy():
    table = draw(session("students"), chart_type="histogram", x="Total", bin_width=10)["table"]["rows"]
    total = S.Total.dropna().astype(float)
    edges = [row["bin_start"] for row in table] + [table[-1]["bin_end"]]
    assert [row["count"] for row in table] == np.histogram(total, bins=edges)[0].tolist()


def test_banded_bar_and_pie_share_the_same_groups():
    sid = session("students")
    bar = draw(sid, chart_type="bar", x="Total", bin_width=20)
    pie = draw(sid, chart_type="pie", x="Total", bin_width=20)
    counts = {row["x"]: row["value"] for row in bar["table"]["rows"] if row["value"]}
    assert counts == {row["x"]: row["value"] for row in pie["table"]["rows"]}
    assert sum(counts.values()) == S.Total.notna().sum()
    assert sum(row["percent"] for row in pie["table"]["rows"]) == pytest.approx(100)
    assert any("2 missing" in note for note in pie["notes"])


def test_percent_stacks_sum_to_one_hundred_within_each_bar():
    rows = draw(session("students"), chart_type="bar", x="Section", color="Gender", barmode="percent")["table"]["rows"]
    shares = pd.DataFrame(rows).groupby("x").percent.sum()
    assert shares.round(6).eq(100).all()
    expected = pd.crosstab(S.Section, S.Gender, normalize="index") * 100
    assert {(r["x"], r["group"]): r["percent"] for r in rows} == pytest.approx(expected.stack().to_dict())


def test_averages_cannot_be_stacked():
    response = client.post(f"/api/sessions/{session('students')}/charts",
                           json={"chart_type": "bar", "x": "Section", "y": "Total", "color": "Gender", "barmode": "stack"})
    assert response.status_code == 422 and "average" in response.json()["error"]["message"]


def test_pie_pools_small_slices_so_the_whole_is_kept():
    rows = draw(session("sales"), chart_type="donut", x="Customer", y="Revenue", top_n=3)["table"]["rows"]
    assert rows[-1]["x"] == "Other (3 categories)"
    assert sum(r["value"] for r in rows) == pytest.approx(SA.Revenue.sum())


def test_trendline_is_least_squares():
    row = draw(session("students"), chart_type="scatter", x="Attendance", y="Total", trendline=True)["table"]["rows"][0]
    frame = S[["Attendance", "Total"]].dropna().astype(float)
    slope, intercept = np.polyfit(frame.Attendance, frame.Total, 1)
    assert (row["slope"], row["intercept"]) == (pytest.approx(slope), pytest.approx(intercept))


@pytest.mark.parametrize("spec", [{"chart_type": "violin", "x": "Section", "y": "Total"}, {"chart_type": "ecdf", "x": "Midsem", "color": "Gender"},
                                  {"chart_type": "missing"}, {"chart_type": "box", "x": "Attendance", "y": "Total", "bin_width": 20},
                                  {"chart_type": "histogram", "x": "Total", "bin_edges": [0, 40, 100], "bin_labels": ["Low", "High"]}])
def test_new_chart_types_draw(spec):
    result = draw(session("students"), **spec)
    assert result["figure"]["data"] and result["table"]["rows"]


def test_missing_chart_counts():
    rows = draw(session("students"), chart_type="missing")["table"]["rows"]
    assert {r["column"]: r["missing"] for r in rows} == S.isna().sum().to_dict()


def test_labels_from_the_file_are_never_markup():
    df = pd.DataFrame({"<a href='http://x'>c</a>": ["<b>bold</b>", "ok"], "n": [1, 2]})
    figure = build_chart(df, {"chart_type": "bar", "x": df.columns[0], "y": "n"})["figure"]
    assert "<a " not in str({k: v for k, v in figure["layout"].items()}) and "<b>" not in str(figure["data"][0]["x"])


def test_global_filters_reach_rows_charts_and_chat():
    sid = session("students")
    south = S[S.Section == "South"]
    applied = client.post(f"/api/sessions/{sid}/filters", json={"filters": [{"column": "Section", "op": "eq", "value": "south"}]}).json()
    assert applied["scope"]["rows"] == len(south) and applied["scope"]["total_rows"] == len(S)
    assert client.get(f"/api/sessions/{sid}/rows").json()["total"] == len(south)
    chart = draw(sid, chart_type="bar", x="Gender")
    assert sum(r["value"] for r in chart["table"]["rows"]) == len(south) and chart["scope"]["rows"] == len(south)
    reply = say(sid, "What is the average Total?")
    assert reply["result"]["table"]["rows"][0]["value"] == pytest.approx(south.Total.mean())
    assert reply["result"]["evidence"]["global_filters"].casefold() == "section = south"
    unfiltered = draw(sid, chart_type="bar", x="Gender", use_global_filters=False)
    assert sum(r["value"] for r in unfiltered["table"]["rows"]) == len(S)
    cleared = client.post(f"/api/sessions/{sid}/filters", json={"filters": []}).json()
    assert cleared["scope"] is None and client.get(f"/api/sessions/{sid}/rows").json()["total"] == len(S)


def test_filters_that_match_nothing_are_not_applied():
    sid = session("students")
    response = client.post(f"/api/sessions/{sid}/filters", json={"filters": [{"column": "Total", "op": "gt", "value": 10_000}]})
    assert response.status_code == 422 and client.get(f"/api/sessions/{sid}").json()["scope"] is None


def test_chart_filters_are_kept_for_recomputing():
    sid = session("students")
    chart = draw(sid, chart_type="histogram", x="Total", filters=[{"column": "Gender", "op": "eq", "value": "F"}])
    assert chart["rows_used"] == S[S.Gender == "F"].Total.notna().sum()
    again = client.post(f"/api/sessions/{sid}/results/{chart['id']}/recompute").json()
    assert again["table"] == chart["table"]


def test_band_counts_in_chat_add_up():
    reply = say(session("students"), "How many students are in each 10 mark band of Total?")
    assert sum(row["count"] for row in reply["result"]["table"]["rows"]) == S.Total.notna().sum()


def test_group_comparison_in_chat():
    reply = say(session("flowers"), "Is there a significant difference in petal_length between species?")
    result = reply["result"]
    assert result["operation"] == "group_compare" and result["facts"]["p_value"] < .001
    assert "unlikely to be chance" in reply["explanation"]


def test_a_chart_follow_up_changes_only_what_was_asked():
    sid = session("students")
    say(sid, "Show a histogram of Total")
    banded = say(sid, "Make it intervals of 10")["result"]["spec"]
    assert banded["x"] == "Total" and banded["bin_width"] == 10 and "bins" not in banded
    red = say(sid, "Change its colour to red")["result"]
    assert red["spec"]["bin_width"] == 10 and red["figure"]["data"][0]["marker"]["color"] == "#c44e52"
    assert say(sid, "Make it a pie chart")["result"]["spec"]["chart_type"] == "pie"


def test_a_scoped_upload_with_text_numbers_still_filters():
    sid = upload("t.csv", b"group,score\na,1\nb,2\na,3\n").json()["session_id"]
    applied = client.post(f"/api/sessions/{sid}/filters", json={"filters": [{"column": "score", "op": "gte", "value": 2}]}).json()
    assert applied["scope"]["rows"] == 2
