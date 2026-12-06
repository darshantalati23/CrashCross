"""Audit: the data behind a chart is the population that was asked for, aggregated as asked.

Every expectation is computed independently of app/charts.py, either with plain Python (a literal reading of the
documented band and aggregation rules) or with pandas/numpy on the DataFrame that was written to the upload.
The endpoint under test is POST /api/sessions/{sid}/charts, with global filters set through POST .../filters.
"""

import math
import re
import statistics
from collections import Counter

import numpy as np
import pandas as pd
import pytest

from app import svg
from test_api import client


# ---- helpers -------------------------------------------------------------------------------------------------
def open_csv(raw: bytes, name="pop.csv") -> str:
    response = client.post("/api/sessions", files={"file": (name, raw, "text/csv")})
    assert response.status_code == 200, response.text
    return response.json()["session_id"]


def open_frame(df: pd.DataFrame) -> str:
    return open_csv(df.to_csv(index=False).encode())


def draw(sid, **spec) -> dict:
    response = client.post(f"/api/sessions/{sid}/charts", json={**spec, "save": False})
    assert response.status_code == 200, response.text
    return response.json()


def refuse(sid, **spec) -> str:
    response = client.post(f"/api/sessions/{sid}/charts", json={**spec, "save": False})
    assert response.status_code == 422, response.text
    return response.json()["error"]["message"]


def filter_rows(sid, filters, mode="all"):
    response = client.post(f"/api/sessions/{sid}/filters", json={"filters": filters, "mode": mode})
    assert response.status_code == 200, response.text
    return response.json()["scope"]


def table(chart) -> dict:
    """x (and group) -> value, from the table behind the chart."""
    rows = chart["table"]["rows"]
    return {((r["x"], r["group"]) if "group" in r else r["x"]): r["value"] for r in rows}


def same(actual, expected):
    """None equals None; numbers compare to within float noise."""
    assert actual.keys() == expected.keys()
    for key in expected:
        if expected[key] is None:
            assert actual[key] is None, key
        else:
            assert actual[key] == pytest.approx(expected[key], rel=1e-12, abs=1e-12), key


def present(values):
    return [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]


# ---- category counts and ranking ------------------------------------------------------------------------------
# alpha and beta tie at 10, delta and gamma tie at 7, three rows have no category.
CATS = ["alpha"] * 10 + ["beta"] * 10 + ["delta"] * 7 + ["gamma"] * 7 + [None] * 3


def cat_frame(shuffle_seed=None):
    df = pd.DataFrame({"id": range(len(CATS)), "cat": CATS})
    return df if shuffle_seed is None else df.sample(frac=1, random_state=shuffle_seed).reset_index(drop=True)


def ranked(df, column, ascending=False):
    """Counts by category, ties broken by label, a missing category last: the documented order."""
    counts = Counter(None if pd.isna(v) else v for v in df[column])
    sign = 1 if ascending else -1
    return sorted(counts.items(), key=lambda item: (sign * item[1], item[0] is None, item[0] or ""))


def test_category_counts_equal_the_population_and_ties_break_alphabetically():
    chart = draw(open_frame(cat_frame()), chart_type="bar", x="cat")
    expected = ranked(cat_frame(), "cat")
    assert expected == [("alpha", 10), ("beta", 10), ("delta", 7), ("gamma", 7), (None, 3)]
    assert [(r["x"], r["value"]) for r in chart["table"]["rows"]] == expected
    assert [(r["rows"], r["valid"]) for r in chart["table"]["rows"]] == [(10, 10), (10, 10), (7, 7), (7, 7), (3, 0)]
    assert chart["rows_total"] == chart["rows_used"] == 37
    trace = chart["figure"]["data"][0]
    assert trace["x"] == ["alpha", "beta", "delta", "gamma", "(missing)"] and trace["y"] == [10, 10, 7, 7, 3]
    assert chart["figure"]["layout"]["xaxis"]["categoryarray"] == trace["x"]


def test_the_ranking_does_not_depend_on_row_order_or_on_repeating_the_request():
    results = []
    for seed in (None, 1, 2):
        sid = open_frame(cat_frame(seed))
        results.append(draw(sid, chart_type="bar", x="cat"))
        results.append(draw(sid, chart_type="bar", x="cat"))
    assert all(r["table"] == results[0]["table"] and r["figure"] == results[0]["figure"] for r in results)


def test_sort_directions_and_top_n_cut_through_a_tie_deterministically():
    sid = open_frame(cat_frame())
    ascending = draw(sid, chart_type="bar", x="cat", sort="ascending")
    assert [(r["x"], r["value"]) for r in ascending["table"]["rows"]] == ranked(cat_frame(), "cat", ascending=True)
    by_label = draw(sid, chart_type="bar", x="cat", sort="label")
    assert [r["x"] for r in by_label["table"]["rows"]] == ["alpha", "beta", "delta", "gamma", None]
    top = draw(sid, chart_type="bar", x="cat", top_n=3)  # the cut falls between delta and gamma, which both have 7
    assert [(r["x"], r["value"]) for r in top["table"]["rows"]] == [("alpha", 10), ("beta", 10), ("delta", 7)]
    assert "Showing 3 of 5 categories; the rest are not drawn (not pooled)." in top["notes"]


def test_label_order_puts_a_missing_category_last_not_among_the_words():
    # Fixed in charts._ordered_categories: missing used to sort as the text "nan", between "beta" and "omega".
    df = pd.DataFrame({"id": range(8), "cat": ["alpha", "omega", "omega", "beta", None, None, None, "zeta"]})
    chart = draw(open_frame(df), chart_type="bar", x="cat", sort="label")
    assert [r["x"] for r in chart["table"]["rows"]] == ["alpha", "beta", "omega", "zeta", None]
    assert chart["figure"]["layout"]["xaxis"]["categoryarray"] == ["alpha", "beta", "omega", "zeta", "(missing)"]


def test_missing_categories_are_counted_by_default_and_left_out_on_request():
    sid = open_frame(cat_frame())
    leave_out = draw(sid, chart_type="bar", x="cat", include_missing=False)
    assert [(r["x"], r["value"]) for r in leave_out["table"]["rows"]] == [("alpha", 10), ("beta", 10), ("delta", 7), ("gamma", 7)]
    assert leave_out["rows_total"] == 37 and leave_out["rows_used"] == 34  # the 3 rows left out are visible in the totals


def test_a_category_that_is_literally_missing_is_not_confused_with_a_missing_value():
    df = pd.DataFrame({"id": range(6), "c": ["(missing)", "(missing)", "x", None, None, None]})
    chart = draw(open_frame(df), chart_type="bar", x="c")
    assert {(r["x"], r["value"]) for r in chart["table"]["rows"]} == {(None, 3), ("(missing)", 2), ("x", 1)}
    labels = chart["figure"]["data"][0]["x"]
    assert len(set(labels)) == 3 and "(missing) (null)" in labels  # the empty cells get a label of their own


def test_a_pie_ranks_ties_alphabetically_and_pools_the_rest_into_other():
    df = pd.DataFrame({"id": range(20), "cat": ["b"] * 4 + ["a"] * 4 + ["d"] * 3 + ["c"] * 3 + ["e"] * 2 + ["f"] * 2 + ["g"] * 2})
    chart = draw(open_frame(df), chart_type="pie", x="cat", top_n=4)
    rows = chart["table"]["rows"]
    assert [(r["x"], r["value"]) for r in rows] == [("a", 4), ("b", 4), ("c", 3), ("Other (4 categories)", 9)]
    assert sum(r["value"] for r in rows) == 20 and sum(r["percent"] for r in rows) == pytest.approx(100)
    assert [r["percent"] for r in rows] == pytest.approx([20, 20, 15, 45])


# ---- numeric bands -------------------------------------------------------------------------------------------
def band_oracle(values, edges, closed="left"):
    """A literal reading of the documented rule: a band includes its lower edge (closed left; the last band includes
    both edges) or its upper edge (closed right; the first band includes both)."""
    counts, below, above, missing = [0] * (len(edges) - 1), 0, 0, 0
    for v in values:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            missing += 1
        elif v < edges[0]:
            below += 1
        elif v > edges[-1]:
            above += 1
        else:
            for i, (low, high) in enumerate(zip(edges, edges[1:])):
                first, last = i == 0, i == len(edges) - 2
                if (low <= v < high or (last and v == high)) if closed == "left" else (low < v <= high or (first and v == low)):
                    counts[i] += 1
                    break
    return counts, {"below": below, "above": above, "missing": missing}


# Values sit exactly on every edge, just either side of them, outside the range, or are missing.
BAND_VALUES = [0, 10, 10, 20, 30, 30, -1, 31, 5, 15, 25, 9.999999999, 10.000000001, 19.999999, 20.000001, 29.5, None, None, None]


def band_frame():
    return pd.DataFrame({"id": range(len(BAND_VALUES)), "v": BAND_VALUES})


@pytest.mark.parametrize("closed", ["left", "right"])
def test_histogram_with_custom_edges_counts_boundary_values_as_documented(closed):
    edges = [0, 10, 20, 30]
    chart = draw(open_frame(band_frame()), chart_type="histogram", x="v", bin_edges=edges, closed=closed)
    counts, out = band_oracle(BAND_VALUES, edges, closed)
    assert [r["count"] for r in chart["table"]["rows"]] == counts
    assert [(r["bin_start"], r["bin_end"]) for r in chart["table"]["rows"]] == [(0, 10), (10, 20), (20, 30)]
    assert chart["figure"]["data"][0]["y"] == counts
    assert chart["rows_total"] == len(BAND_VALUES) and chart["rows_used"] == sum(counts)
    assert f"Left out of the bands: {out['missing']} missing, {out['below']} below 0, {out['above']} above 30." in chart["notes"]
    # pandas' cut() is a second, independent reference for the same rule. It has no "last band also closed on the
    # right" option, so for closed="left" the last edge is nudged up by far less than any value differs from 30.
    frame = band_frame().dropna()
    cut = (pd.cut(frame.v, edges, right=True, include_lowest=True) if closed == "right"
           else pd.cut(frame.v, edges[:-1] + [30.0000001], right=False))
    assert cut.value_counts(sort=False).tolist() == counts


def test_bands_with_negative_edges_and_the_same_population_in_a_banded_bar_and_pie():
    values = [-25, -20, -10, -10, -0.5, 0, 0.5, 10, 14.9, None, -30, 99]
    sid = open_frame(pd.DataFrame({"id": range(len(values)), "v": values}))
    edges = [-20, -10, 0, 10]
    counts, out = band_oracle(values, edges)
    histogram = draw(sid, chart_type="histogram", x="v", bin_edges=edges)
    bar = draw(sid, chart_type="bar", x="v", bin_edges=edges)
    pie = draw(sid, chart_type="pie", x="v", bin_edges=edges)
    assert [r["count"] for r in histogram["table"]["rows"]] == counts == [1, 3, 3]  # [-20,-10): -20 | [-10,0): -10,-10,-0.5 | [0,10]: 0,0.5,10
    assert [r["value"] for r in bar["table"]["rows"]] == counts
    assert [r["value"] for r in pie["table"]["rows"]] == counts
    assert sum(counts) == len(present(values)) - out["below"] - out["above"]


def test_a_bin_width_cuts_at_multiples_of_the_width_and_covers_every_value():
    values = [3, 7, 10, 12.5, 19.999, 20, 20, 37, 41, -4]
    chart = draw(open_frame(pd.DataFrame({"id": range(len(values)), "v": values})), chart_type="histogram", x="v", bin_width=10)
    rows = chart["table"]["rows"]
    assert [r["bin_start"] for r in rows] == [-10, 0, 10, 20, 30, 40] and rows[-1]["bin_end"] == 50
    expected = Counter(math.floor(v / 10) * 10 for v in values)
    assert [r["count"] for r in rows] == [expected.get(start, 0) for start in range(-10, 50, 10)]
    assert sum(r["count"] for r in rows) == chart["rows_used"] == len(values)


def test_a_bin_count_makes_equal_bands_between_the_smallest_and_largest_value():
    values = list(range(0, 101, 5)) + [None]  # 21 values from 0 to 100
    chart = draw(open_frame(pd.DataFrame({"id": range(len(values)), "v": values})), chart_type="histogram", x="v", bins=5)
    edges = [0, 20, 40, 60, 80, 100]
    counts, _ = band_oracle(values, edges)
    assert [r["count"] for r in chart["table"]["rows"]] == counts == [4, 4, 4, 4, 5]  # 100 is in the last band
    assert [r["bin_start"] for r in chart["table"]["rows"]] == edges[:-1]


def test_custom_band_labels_are_attached_to_the_right_bands():
    sid = open_frame(band_frame())
    chart = draw(sid, chart_type="bar", x="v", bin_edges=[0, 10, 20, 30], bin_labels=["low", "mid", "high"])
    counts, _ = band_oracle(BAND_VALUES, [0, 10, 20, 30])
    assert table(chart) == dict(zip(["low", "mid", "high"], counts))


# ---- aggregation of a measure by group -----------------------------------------------------------------------
GROUPS = {"a": [1, 2, 3, 4], "b": [10, None, 30], "c": [None, None], "d": [-5], "e": [2.5, 2.5, 2.5]}  # c has nothing valid


def group_frame():
    rows = [(g, v, "left" if i % 2 == 0 else "right") for g, vs in GROUPS.items() for i, v in enumerate(vs)]
    df = pd.DataFrame(rows, columns=["g", "y", "side"])
    df.insert(0, "id", range(len(df)))
    return df


def aggregate_oracle(values, agg):
    """Plain-Python aggregation of one group. A sum of nothing is unavailable, not zero (the documented convention)."""
    valid, n = present(values), len(values)
    if agg == "count_rows":
        return n
    if agg == "count":
        return len(valid)
    if agg == "count_missing":
        return n - len(valid)
    if agg == "count_distinct":
        return len(set(valid))
    if not valid:
        return None
    return {"sum": math.fsum, "mean": statistics.fmean, "median": statistics.median, "min": min, "max": max,
            "std": lambda v: statistics.stdev(v) if len(v) > 1 else None}[agg](valid)


@pytest.mark.parametrize("agg", ["sum", "mean", "median", "min", "max", "count", "count_rows", "count_missing", "count_distinct", "std"])
def test_group_aggregations_match_an_independent_calculation(agg):
    chart = draw(open_frame(group_frame()), chart_type="bar", x="g", y="y", agg=agg)
    same(table(chart), {g: aggregate_oracle(vs, agg) for g, vs in GROUPS.items()})
    by_group = {r["x"]: r for r in chart["table"]["rows"]}
    assert {g: (r["rows"], r["valid"]) for g, r in by_group.items()} == {g: (len(vs), len(present(vs))) for g, vs in GROUPS.items()}
    assert by_group["c"]["valid"] == 0 and "c" in by_group  # the all-missing group stays in the chart
    assert chart["rows_total"] == chart["rows_used"] == 13
    dropped = sum(len(vs) - len(present(vs)) for vs in GROUPS.values())
    named = "count_valid" if agg == "count" else agg
    if agg in ("count_rows", "count_missing"):
        assert not any("excluded" in note for note in chart["notes"])
    else:
        assert f"{dropped:,} rows with missing y excluded from the {named}." in chart["notes"]


def test_a_group_whose_values_are_all_missing_has_no_sum_mean_or_extreme_but_a_zero_count():
    chart = draw(open_frame(group_frame()), chart_type="bar", x="g", y="y", agg="sum")
    row = next(r for r in chart["table"]["rows"] if r["x"] == "c")
    assert row == {"x": "c", "value": None, "rows": 2, "valid": 0}
    trace = chart["figure"]["data"][0]
    assert dict(zip(trace["x"], trace["y"]))["c"] is None  # no bar...
    assert chart["figure"]["layout"]["xaxis"]["categoryarray"] == ["b", "a", "e", "d", "c"]  # ...and last: missing ranks below real values
    zero = next(r for r in draw(open_frame(group_frame()), chart_type="bar", x="g", y="y", agg="count")["table"]["rows"] if r["x"] == "c")
    assert zero["value"] == 0


def test_groups_split_by_a_second_column_aggregate_each_pair_separately():
    df = group_frame()
    sid = open_frame(df)
    for agg in ("sum", "mean"):
        chart = draw(sid, chart_type="bar", x="g", y="y", agg=agg, color="side")
        expected = {}
        for (g, side), part in df.groupby(["g", "side"]):
            expected[(g, side)] = aggregate_oracle(part["y"].tolist(), agg)
        same(table(chart), expected)


def test_percent_bars_refuse_negative_values_instead_of_drawing_nonsense():
    assert "not negative" in refuse(open_frame(group_frame()), chart_type="bar", x="g", y="y", agg="sum", color="side", barmode="percent")


def test_two_equal_sums_rank_alphabetically_and_ascending_reverses_only_by_value():
    df = pd.DataFrame({"id": range(8), "g": ["y", "y", "x", "x", "z", "w", "w", "w"], "y": [3, 3, 6, 0, 1, 2, 2, 2]})
    sid = open_frame(df)  # sums: y 6, x 6, z 1, w 6
    descending = draw(sid, chart_type="bar", x="g", y="y", agg="sum")
    assert [(r["x"], r["value"]) for r in descending["table"]["rows"]] == [("w", 6), ("x", 6), ("y", 6), ("z", 1)]
    ascending = draw(sid, chart_type="bar", x="g", y="y", agg="sum", sort="ascending")
    assert [(r["x"], r["value"]) for r in ascending["table"]["rows"]] == [("z", 1), ("w", 6), ("x", 6), ("y", 6)]


# ---- filtered populations -------------------------------------------------------------------------------------
def region_frame():
    rows = []
    for i in range(60):
        rows.append({"id": i, "region": ["North", "South", "East", "West"][i % 4], "kind": ["A", "B", "C"][i % 3],
                     "units": None if i % 11 == 0 else (i * 7) % 23 - 5})
    return pd.DataFrame(rows)


def test_a_global_filter_defines_the_population_of_every_chart():
    df = region_frame()
    sid = open_frame(df)
    unfiltered = draw(sid, chart_type="bar", x="kind")
    assert unfiltered["rows_total"] == 60 and "scope" not in unfiltered
    scope = filter_rows(sid, [{"column": "region", "op": "eq", "value": "North"}])
    assert scope["rows"] == 15 and scope["total_rows"] == 60
    north = df[df.region == "North"]
    chart = draw(sid, chart_type="bar", x="kind")
    assert table(chart) == north.kind.value_counts().to_dict() and chart["rows_total"] == chart["rows_used"] == 15
    assert chart["scope"] == {"description": "region = North", "rows": 15, "total_rows": 60}
    assert "Global filters: region = North (15 of 60 rows)." in chart["notes"]
    same(table(draw(sid, chart_type="bar", x="kind", y="units", agg="sum")),
         {k: float(v) for k, v in north.groupby("kind").units.sum(min_count=1).items()})
    assert draw(sid, chart_type="bar", x="region")["table"]["rows"][0]["x"] == "North"
    assert len(draw(sid, chart_type="bar", x="region")["table"]["rows"]) == 1


def test_a_chart_can_ignore_the_global_filter_and_add_its_own():
    df = region_frame()
    sid = open_frame(df)
    filter_rows(sid, [{"column": "region", "op": "eq", "value": "North"}])
    ignoring = draw(sid, chart_type="bar", x="kind", use_global_filters=False)
    assert table(ignoring) == df.kind.value_counts().to_dict() and ignoring["rows_total"] == 60 and "scope" not in ignoring
    own = draw(sid, chart_type="bar", x="kind", use_global_filters=False, filters=[{"column": "region", "op": "eq", "value": "South"}])
    assert table(own) == df[df.region == "South"].kind.value_counts().to_dict() and own["rows_total"] == 15
    both = draw(sid, chart_type="bar", x="kind", filters=[{"column": "kind", "op": "eq", "value": "A"}])  # global AND chart filter
    assert table(both) == {"A": int(((df.region == "North") & (df.kind == "A")).sum())}
    assert any(note.startswith("Chart filters:") for note in both["notes"])
    assert any(note.startswith("Global filters:") for note in both["notes"])
    assert both["spec"]["filters"][0]["column"] == "kind"


def test_numeric_and_alternative_filters_select_the_expected_rows():
    df = region_frame()
    sid = open_frame(df)
    filter_rows(sid, [{"column": "units", "op": "gte", "value": 10}, {"column": "region", "op": "in", "value": ["North", "East"]}])
    kept = df[(df.units >= 10) & df.region.isin(["North", "East"])]
    chart = draw(sid, chart_type="bar", x="kind")
    assert table(chart) == kept.kind.value_counts().to_dict() and chart["rows_total"] == len(kept)
    filter_rows(sid, [{"column": "region", "op": "eq", "value": "North"}, {"column": "kind", "op": "eq", "value": "B"}], mode="any")
    union = df[(df.region == "North") | (df.kind == "B")]
    assert draw(sid, chart_type="histogram", x="units", bin_edges=[-5, 0, 5, 10, 20])["rows_total"] == len(union)
    filter_rows(sid, [])  # clearing the filter restores the whole population
    assert draw(sid, chart_type="bar", x="kind")["rows_total"] == 60


def test_a_filtered_population_with_no_valid_values_is_stated_not_invented():
    df = pd.DataFrame({"id": range(6), "g": ["a", "a", "b", "b", "c", "c"], "y": [1, 2, None, None, 3, 4], "x": [1, 2, 3, 4, 5, 6.5]})
    sid = open_frame(df)
    filter_rows(sid, [{"column": "g", "op": "eq", "value": "b"}])
    assert refuse(sid, chart_type="histogram", x="y") == "The column has no values to divide into bands."
    assert refuse(sid, chart_type="ecdf", x="y") == "y has no values to plot."
    bar = draw(sid, chart_type="bar", x="g", y="y", agg="sum")
    assert bar["table"]["rows"] == [{"x": "b", "value": None, "rows": 2, "valid": 0}] and bar["rows_total"] == 2
    scatter = draw(sid, chart_type="scatter", x="x", y="y")
    assert scatter["rows_used"] == 0 and scatter["table"]["rows"][0]["rows_with_both"] == 0 and scatter["table"]["rows"][0]["pearson_r"] is None
    for kind in ("box", "violin"):
        empty = draw(sid, chart_type=kind, y="y")
        assert empty["rows_used"] == 0 and empty["table"]["rows"] == [] and empty["figure"]["data"] == []


# ---- missing values are excluded and disclosed -----------------------------------------------------------------
def test_scatter_uses_exactly_the_rows_with_both_values_and_says_so():
    n = 300
    rng = np.random.default_rng(11)
    x, y = rng.normal(size=n), rng.normal(size=n)
    df = pd.DataFrame({"id": range(n), "x": x, "y": y})
    df.loc[range(0, n, 10), "x"] = np.nan
    df.loc[range(5, n, 20), "y"] = np.nan
    both = df.dropna()
    chart = draw(open_frame(df), chart_type="scatter", x="x", y="y")
    row = chart["table"]["rows"][0]
    assert row["rows_with_both"] == chart["rows_used"] == len(both) and chart["rows_total"] == n
    assert row["pearson_r"] == pytest.approx(np.corrcoef(both.x, both.y)[0, 1])
    drawn = sorted(zip(chart["figure"]["data"][0]["x"], chart["figure"]["data"][0]["y"]))
    np.testing.assert_allclose(drawn, sorted(zip(both.x, both.y)), rtol=1e-12)
    assert f"Pearson r = {np.corrcoef(both.x, both.y)[0, 1]:.3f} over {len(both):,} rows with both values." in chart["notes"]


def test_a_line_chart_averages_each_x_and_discloses_the_missing_measure():
    df = pd.DataFrame({"id": range(10), "x": [1, 1, 2, 2, 2, 3, 4, 4, 5, 5], "y": [1, 3, 2, None, 4, None, 5, 7, -1, None]})
    chart = draw(open_frame(df), chart_type="line", x="x", y="y")
    expected = df.groupby("x").y.mean()
    same(table(chart), {float(k): None if pd.isna(v) else float(v) for k, v in expected.items()})
    assert chart["rows_used"] == 10 and "3 rows with missing y excluded from the mean." in chart["notes"]
    assert [r["x"] for r in chart["table"]["rows"]] == [1, 2, 3, 4, 5]  # ascending in x, whatever the row order


def test_dates_are_grouped_by_the_chosen_interval_and_an_undated_row_is_dropped_from_the_line():
    df = pd.DataFrame({"id": range(7), "date": ["2024-01-05", "2024-01-20", "2024-02-03", None, "2024-03-30", "2024-03-31", "2023-12-31"],
                       "y": [1, 2, 3, 4, 5, 6, 7]})
    chart = draw(open_frame(df), chart_type="line", x="date", y="y", agg="sum", interval="month")
    frame = df.dropna(subset=["date"]).assign(month=lambda d: pd.to_datetime(d.date).dt.to_period("M").dt.start_time)
    expected = frame.groupby("month").y.sum()
    assert [(r["x"][:10], r["value"]) for r in chart["table"]["rows"]] == [(k.strftime("%Y-%m-%d"), int(v)) for k, v in expected.items()]
    assert chart["rows_total"] == 7 and chart["rows_used"] == 6 and "Dates grouped by month." in chart["notes"]


@pytest.mark.filterwarnings("ignore:overflow encountered")  # numpy says so too; the point is what the chart says
def test_infinite_sums_are_not_silently_shown_as_missing():
    # Fixed in charts._grouped: two values of 1e308 add up to infinity, which the JSON output turns into null.
    df = pd.DataFrame({"id": range(3), "g": ["a", "a", "b"], "y": [1e308, 1e308, 5.0]})
    chart = draw(open_frame(df), chart_type="bar", x="g", y="y", agg="sum")
    assert table(chart) == {"a": None, "b": 5.0}
    assert "1 aggregated value(s) are too large to represent (infinite) and are shown as missing." in chart["notes"]


# ---- deterministic sampling ------------------------------------------------------------------------------------
N = 12_000


def big_frame():
    rng = np.random.default_rng(2026)
    df = pd.DataFrame({"id": range(N), "x": np.arange(N) * 1.0, "y": rng.normal(size=N).cumsum(), "g": ["p", "q", "r"] * (N // 3)})
    df.loc[[5, 6, 7, 11_999], "x"] = np.nan
    df.loc[[100, 101], "y"] = np.nan
    return df


def test_scatter_sampling_is_repeatable_disclosed_and_drawn_from_the_real_rows():
    df = big_frame()
    both = df.dropna(subset=["x", "y"])
    assert len(both) == N - 6
    sid = open_frame(df)
    first, second = draw(sid, chart_type="scatter", x="x", y="y"), draw(sid, chart_type="scatter", x="x", y="y")
    again = draw(open_frame(df), chart_type="scatter", x="x", y="y")  # a brand new session of the same file
    assert first["figure"]["data"] == second["figure"]["data"] == again["figure"]["data"]
    trace = first["figure"]["data"][0]
    assert len(trace["x"]) == len(trace["y"]) == 5000 and len(set(trace["x"])) == 5000  # no point drawn twice
    truth = dict(zip(both.x, both.y))
    np.testing.assert_allclose([truth[px] for px in trace["x"]], trace["y"], rtol=1e-12)  # every point is a real row, with its own y
    assert f"Showing a random sample of 5,000 of {len(both):,} points (seed 0); statistics use all {len(both):,}." in first["notes"]
    row = first["table"]["rows"][0]
    assert row["rows_with_both"] == first["rows_used"] == len(both) and first["rows_total"] == N
    drawn = pd.DataFrame({"x": trace["x"], "y": trace["y"]})
    full_r, sample_r = np.corrcoef(both.x, both.y)[0, 1], np.corrcoef(drawn.x, drawn.y)[0, 1]
    assert row["pearson_r"] == pytest.approx(full_r) and abs(full_r - sample_r) > 1e-6  # the statistic uses every row
    # The sample is pandas' seed-0 draw over the complete rows in file order.
    assert set(trace["x"]) == set(both.sample(5000, random_state=0).x)


def test_a_coloured_scatter_draws_one_shared_sample_split_by_group():
    df = big_frame()
    both = df.dropna(subset=["x", "y"])
    chart = draw(open_frame(df), chart_type="scatter", x="x", y="y", color="g")
    groups = dict(zip(df.x, df.g))
    drawn = 0
    for trace in chart["figure"]["data"]:
        assert all(groups[px] == trace["name"] for px in trace["x"])  # each point sits under its own group
        drawn += len(trace["x"])
    assert drawn == 5000
    assert {r["group"]: r["rows_with_both"] for r in chart["table"]["rows"]} == both.g.value_counts().to_dict()
    assert chart["figure"]["data"] == draw(open_frame(df), chart_type="scatter", x="x", y="y", color="g")["figure"]["data"]


@pytest.mark.parametrize("n, sampled", [(4999, False), (5000, False), (5001, True)])
def test_the_sample_starts_only_above_five_thousand_points(n, sampled):
    df = pd.DataFrame({"id": range(n), "x": np.arange(n) * 1.0, "y": np.arange(n) % 17 * 1.0})
    chart = draw(open_frame(df), chart_type="scatter", x="x", y="y")
    assert len(chart["figure"]["data"][0]["x"]) == min(n, 5000)
    assert any(note.startswith("Showing a random sample") for note in chart["notes"]) is sampled
    if sampled:
        assert f"of {n:,} points" in " ".join(chart["notes"])
    else:
        assert chart["figure"]["data"][0]["x"] == df.x.tolist()  # the whole population, in file order


def test_a_large_line_chart_is_aggregated_not_sampled():
    df = big_frame()
    chart = draw(open_frame(df), chart_type="line", x="x", y="y")
    expected = df.dropna(subset=["x"]).groupby("x").y.mean()
    assert len(chart["table"]["rows"]) == len(expected) == N - 4
    assert all("random sample" not in note for note in chart["notes"])
    assert [r["valid"] for r in chart["table"]["rows"] if r["x"] in (100.0, 101.0)] == [0, 0]


def test_long_violin_and_cumulative_curves_are_thinned_the_same_way_every_time():
    values = np.random.default_rng(5).normal(size=3000)
    sid = open_frame(pd.DataFrame({"id": range(3000), "v": values}))
    violin = [draw(sid, chart_type="violin", y="v") for _ in range(2)]
    assert violin[0]["figure"] == violin[1]["figure"] and len(violin[0]["figure"]["data"][0]["y"]) == 1000
    assert "Outlines use a random sample of 1,000 values per group (seed 0); the table uses every value." in violin[0]["notes"]
    assert violin[0]["table"]["rows"][0]["n"] == 3000 and violin[0]["table"]["rows"][0]["median"] == pytest.approx(np.median(values))
    ecdf = draw(sid, chart_type="ecdf", x="v")
    ordered = np.sort(values)
    keep = np.unique(np.linspace(0, 2999, 1000).round().astype(int))
    assert ecdf["figure"]["data"][0]["x"] == pytest.approx(ordered[keep].tolist())
    assert ecdf["figure"]["data"][0]["y"][-1] == 100 and ecdf["figure"]["data"][0]["x"][-1] == pytest.approx(ordered[-1])
    assert "Long curves are drawn through 1,000 evenly spaced points; the table uses every value." in ecdf["notes"]
    assert ecdf["table"]["rows"][0]["n"] == 3000


def test_the_static_svg_of_a_sampled_scatter_draws_an_evenly_spaced_subset_and_says_how_many():
    figure = draw(open_frame(big_frame()), chart_type="scatter", x="x", y="y")["figure"]
    markup = svg.render(figure)
    # 5,000 drawn points; the static chart keeps every ceil(5000 / 1500) = 4th, i.e. 1,250 of them.
    assert "static chart draws 1,250 of 5,000 plotted points" in markup
    assert markup.count("<circle") == 1250 and markup == svg.render(figure)  # and nothing random: the same drawing twice


# ---- numeric boundaries ------------------------------------------------------------------------------------
def test_integers_beyond_two_to_the_53_stay_distinct_text_and_are_never_summed_as_floats():
    ids = [9007199254740993, 9007199254740992, 9007199254740993, 9007199254740995]  # as floats the first two would merge
    raw = "id,big,w\n" + "\n".join(f"{i},{b},{i % 2}" for i, b in enumerate(ids)) + "\n"
    sid = open_csv(raw.encode())
    chart = draw(sid, chart_type="bar", x="big")
    assert table(chart) == {"9007199254740993": 2, "9007199254740992": 1, "9007199254740995": 1}
    assert "must be numeric" in refuse(sid, chart_type="bar", x="w", y="big", agg="sum")


def test_large_exact_integers_below_the_limit_sum_exactly():
    big = 2**53 - 1
    raw = f"g,y\na,{big}\na,{big - 1}\nb,5\nb,\nc,-{big}\nc,-{big - 1}\n".encode()
    sid = open_csv(raw)
    exact = {"sum": {"a": 2 * big - 1, "b": 5, "c": -(2 * big - 1)}, "min": {"a": big - 1, "b": 5, "c": -big},
             "max": {"a": big, "b": 5, "c": -(big - 1)}}
    for agg, expected in exact.items():
        assert table(draw(sid, chart_type="bar", x="g", y="y", agg=agg)) == expected  # int equality, not approx
    mean = table(draw(sid, chart_type="bar", x="g", y="y", agg="mean"))
    assert mean["a"] == pytest.approx(big - 0.5, rel=1e-15) and mean["b"] == 5


def test_negative_values_aggregate_and_rank_correctly_including_negative_zero():
    df = pd.DataFrame({"id": range(5), "g": ["a", "a", "b", "b", "c"], "y": [-1.5, -2.5, -10, 3, -0.0]})
    sid = open_frame(df)
    for agg, expected in {"sum": {"a": -4.0, "b": -7.0, "c": 0.0}, "mean": {"a": -2.0, "b": -3.5, "c": 0.0},
                          "min": {"a": -2.5, "b": -10.0, "c": 0.0}, "max": {"a": -1.5, "b": 3.0, "c": 0.0}}.items():
        chart = draw(sid, chart_type="bar", x="g", y="y", agg=agg)
        same(table(chart), expected)
        values = [r["value"] for r in chart["table"]["rows"]]
        assert values == sorted(values, reverse=True)  # descending, negatives after zero
    assert refuse(sid, chart_type="pie", x="g", y="y", agg="sum") == "A pie chart needs positive values to share out."


def test_a_column_with_one_value_has_one_band_a_flat_distribution_and_no_correlation():
    df = pd.DataFrame({"id": range(4), "k": [5, 5, 5, 5], "x": [1, 2, 3, 4], "g": ["a", "b", "a", "b"]})
    sid = open_frame(df)
    histogram = draw(sid, chart_type="histogram", x="k")
    assert [(r["bin_start"], r["bin_end"], r["count"]) for r in histogram["table"]["rows"]] == [(5, 6, 4)]
    assert [r["count"] for r in draw(sid, chart_type="histogram", x="k", bins=5)["table"]["rows"]] == [0, 0, 4, 0, 0]
    ecdf = draw(sid, chart_type="ecdf", x="k")["table"]["rows"][0]
    assert (ecdf["n"], ecdf["min"], ecdf["median"], ecdf["max"]) == (4, 5, 5, 5)
    box = draw(sid, chart_type="box", y="k")["table"]["rows"][0]
    assert (box["q1"], box["median"], box["q3"], box["outliers_1_5_iqr"]) == (5, 5, 5, 0)
    scatter = draw(sid, chart_type="scatter", x="k", y="x", trendline=True)
    assert scatter["table"]["rows"][0]["pearson_r"] is None and scatter["table"]["rows"][0]["rows_with_both"] == 4
    assert len(scatter["figure"]["data"]) == 1  # no trend line is invented through a vertical line of points


def test_an_entirely_empty_column_is_refused_as_a_chart_input_not_drawn_as_zeros():
    df = pd.DataFrame({"id": range(5), "g": list("aabbc"), "m": [None] * 5, "y": [1, 2, 3, 4, 5]})
    sid = open_frame(df)
    assert "must be numeric" in refuse(sid, chart_type="histogram", x="m")
    assert "must be numeric" in refuse(sid, chart_type="bar", x="g", y="m", agg="sum")
    missing = draw(sid, chart_type="missing")
    assert {r["column"]: r["missing"] for r in missing["table"]["rows"]}["m"] == 5
    assert next(r for r in missing["table"]["rows"] if r["column"] == "m")["missing_percent"] == 100


def test_integer_columns_beyond_the_range_of_a_float_are_summed_exactly_from_json_too():
    big = 2**53 - 1
    body = ('[{"g":"a","y":%d},{"g":"a","y":%d},{"g":"b","y":9007199254740993},{"g":"b","y":9007199254740993}]' % (big, big - 1)).encode()
    response = client.post("/api/sessions", files={"file": ("d.json", body, "application/json")})
    assert response.status_code == 200, response.text
    sid = response.json()["session_id"]
    kinds = {c["name"]: c["kind"] for c in response.json()["overview"]["column_info"]}
    # b's values are beyond 2**53 so the column is kept as exact text: it cannot be summed (and is not summed as floats).
    assert kinds["y"] != "numeric"
    assert "must be numeric" in refuse(sid, chart_type="bar", x="g", y="y", agg="sum")
    assert table(draw(sid, chart_type="bar", x="y"))["9007199254740993"] == 2


def test_the_figure_and_the_table_describe_the_same_numbers():
    df = group_frame()
    chart = draw(open_frame(df), chart_type="bar", x="g", y="y", agg="mean")
    trace = chart["figure"]["data"][0]
    assert dict(zip(trace["x"], trace["y"])) == table(chart)
    assert re.fullmatch(r"mean of y by g", chart["title"])
