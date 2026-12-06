"""Configurable charts: validate a spec against column roles, aggregate on the server, and return
a Plotly figure together with the table behind it.

Chart types and their requirements:
  histogram   x numeric                        [color ≤ 8 levels]  bins 5–100, bin_width or bin_edges
  bar         x category or banded numeric     [y + agg] [color ≤ 8, barmode group|stack|percent] top_n, sort
  pie, donut  x category or banded numeric     [y summed]  small slices are pooled as "Other"
  line        x datetime or numeric            [y + agg] [color ≤ 8] interval for dates
  scatter     x and y numeric                  [color ≤ 8] [trendline]  (sampled to 5,000 points)
  box, violin y numeric                        [x category ≤ 20 levels or banded numeric]
  ecdf        x numeric                        [color ≤ 8]
  missing     [columns]                        share of empty values per column
  heatmap     columns: 2–15 numeric, method pearson|spearman

Filters are applied by the caller; the table always describes the rows that were passed in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from . import bins as banding
from .profile import column_kind, correlation
from .statistics import AGGREGATIONS, aggregate
from .util import clean, safe_figure, safe_text

CHART_TYPES = ("histogram", "bar", "pie", "donut", "line", "scatter", "box", "violin", "ecdf", "missing", "heatmap")
BANDABLE = ("bar", "pie", "donut", "box", "violin")  # a numeric X may be cut into bands for these
AGGS = ("count", *[method for method in AGGREGATIONS if method != "quantile"])
ADDITIVE_AGGS = ("count_rows", "count_valid", "count_missing", "sum")
INTERVALS = {"day": "D", "week": "W", "month": "M", "quarter": "Q", "year": "Y"}
PALETTE = ["#1f5f8b", "#c0692b", "#5a8f5a", "#8172b3", "#c44e52", "#937860", "#da8bc3", "#8c8c8c"]
COLOURS = {"red": "#c44e52", "blue": "#1f5f8b", "green": "#5a8f5a", "orange": "#c0692b", "purple": "#8172b3", "teal": "#0f766e",
           "grey": "#8c8c8c", "gray": "#8c8c8c", "black": "#222222", "pink": "#da8bc3", "brown": "#937860", "yellow": "#d4a72c",
           "navy": "#1f3a5f"}
MAX_COLOR_LEVELS = 8
SCATTER_MAX = 5000
CURVE_MAX = 1000          # points per violin group or ECDF curve
MISSING_LABEL = "(missing)"


class ChartError(ValueError):
    pass


def _kind(df: pd.DataFrame, col: str) -> str:
    if col not in df.columns:
        raise ChartError(f'Column "{col}" does not exist in this dataset.')
    return df.attrs.get("roles", {}).get(col) or column_kind(df[col], len(df))


def _need(df: pd.DataFrame, col: str | None, allowed: set[str], role: str, chart: str) -> str:
    if not col:
        raise ChartError(f"A {chart} chart needs a {role} column.")
    k = _kind(df, col)
    if k not in allowed:
        raise ChartError(f'"{col}" is {k}; the {role} of a {chart} chart must be {" or ".join(sorted(allowed))}.')
    return k


@dataclass
class _Chart:
    """The validated request and what building it produced."""
    df: pd.DataFrame
    spec: dict
    kind: str
    notes: list[str] = field(default_factory=list)
    bands: banding.Bins | None = None

    def __post_init__(self):
        self.x, self.y, self.color = (self.spec.get(k) or None for k in ("x", "y", "color"))

    def column_levels(self) -> list | None:
        """The levels of the colour grouping column, sorted."""
        if not self.color:
            return None
        k = _kind(self.df, self.color)
        few = k == "numeric" and self.df[self.color].nunique() <= MAX_COLOR_LEVELS  # ratings and codes
        if k not in ("categorical", "boolean") and not few:
            raise ChartError(f'Colour grouping needs a categorical column; "{self.color}" is {k}.')
        levels = self.df[self.color].dropna().unique().tolist()
        if len(levels) > MAX_COLOR_LEVELS:
            raise ChartError(f'"{self.color}" has {len(levels)} categories; colour grouping supports at most '
                             f"{MAX_COLOR_LEVELS}. Filter or choose another column.")
        try:
            return sorted(levels)
        except TypeError:
            return levels

    def groups(self, df: pd.DataFrame, levels: list | None) -> list[tuple[Any, pd.DataFrame]]:
        return [(None, df)] if not levels else [(level, df[df[self.color] == level]) for level in levels]

    def paint(self, index: int) -> str:
        chosen = self.spec.get("colour")
        if not chosen or self.color:
            return PALETTE[index % len(PALETTE)]
        value = COLOURS.get(str(chosen).casefold(), str(chosen))
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ChartError(f"Colours are {', '.join(sorted(set(COLOURS) - {'gray'}))} or a code such as #1f5f8b.")
        return value

    def aggregation(self, default: str) -> str:
        agg = self.spec.get("agg") or (default if self.y else "count")
        if agg == "count":
            agg = "count_valid" if self.y else "count_rows"
        if agg not in AGGS:
            raise ChartError(f"Unknown aggregation. Choose one of: {', '.join(AGGS)}.")
        if agg != "count_rows" and not self.y:
            raise ChartError(f'Aggregation "{agg}" needs a numeric Y column; use "count" to count rows.')
        if self.y:
            _need(self.df, self.y, {"numeric"}, "Y", self.kind)
        return agg

    def category(self) -> None:
        """Check X works as a category, cutting a numeric X into bands when bins were asked for."""
        if not self.x:
            raise ChartError(f"A {self.kind} chart needs an X (category) column.")
        kind = _kind(self.df, self.x)
        if banding.requested(self.spec):
            if kind != "numeric":
                raise ChartError(f'Bands need a numeric column; "{self.x}" is {kind}.')
            self.band()
        elif kind == "numeric" and self.df[self.x].nunique() > 30:
            raise ChartError(f'"{self.x}" is numeric with {self.df[self.x].nunique():,} distinct values; '
                             "use a histogram, give a bin width, or choose a categorical X.")
        elif kind in ("text", "datetime"):
            raise ChartError(f'"{self.x}" is {kind}; this chart needs a categorical X. Use a line chart for dates.')

    def band(self) -> None:
        values = self.df[self.x]
        self.bands = banding.make(values, self.spec)
        self.notes += [self.bands.note, *self.bands.exclusions(values)]
        self.df = self.df.assign(**{self.x: self.bands.column(values)})
        self.df.attrs = {**self.df.attrs, "roles": {**self.df.attrs.get("roles", {}), self.x: "categorical"}}


def _layout(title: str, xt: str, yt: str, **extra) -> dict:
    layout = {"title": {"text": title}, "xaxis": {"title": {"text": xt}}, "yaxis": {"title": {"text": yt}},
              "margin": {"l": 60, "r": 20, "t": 50, "b": 60}, "legend": {"orientation": "h", "y": -0.2}}
    return {**layout, **extra}


def _labels(values, missing: str = MISSING_LABEL) -> list[str]:
    return [missing if pd.isna(v) else str(v) for v in values]


def _histogram(c: _Chart):
    _need(c.df, c.x, {"numeric"}, "X", "histogram")
    spec = dict(c.spec)
    if not banding.requested(spec):
        spec.update(banding.suggested(c.df[c.x]))
    if spec.get("bins") is not None and not (spec.get("bin_width") or spec.get("bin_edges")) and not 5 <= int(spec["bins"]) <= 100:
        raise ChartError("Bins must be between 5 and 100.")
    bands = banding.make(c.df[c.x], spec)
    levels = c.column_levels()
    sub = c.df[[c.x] + ([c.color] if c.color else [])]
    if banding.requested(c.spec):
        c.notes += [bands.note, *bands.exclusions(sub[c.x])]
    edges = np.array(bands.edges)
    widths, labelled = np.diff(edges), bool(c.spec.get("bin_labels"))
    if not np.allclose(widths, widths[0]):
        c.notes.append("Bands have unequal widths: bar heights are row counts, not densities.")
    traces, rows, used = [], [], 0
    for i, (level, part) in enumerate(c.groups(sub, levels)):
        table, left = bands.table(part[c.x])
        used += left["in_bands"]
        counts = [row["count"] for row in table]
        trace = {"type": "bar", "y": counts, "name": str(level) if level is not None else c.x, "marker": {"color": c.paint(i)},
                 "opacity": 0.75 if levels else 1, "customdata": list(bands.labels),
                 "hovertemplate": "%{customdata}: %{y:,} rows<extra>%{fullData.name}</extra>"}
        position = {"x": list(bands.labels)} if labelled else {"x": clean((edges[:-1] + edges[1:]) / 2), "width": clean(widths)}
        traces.append({**trace, **position})
        rows += [{**({"group": level} if levels else {}), "bin_start": row["from"], "bin_end": row["to"],
                  **({"band": row["band"]} if labelled else {}), "count": row["count"]} for row in table]
    figure = {"data": traces, "layout": _layout(f"Distribution of {c.x}", c.x, "Rows",
                                                barmode="overlay" if levels else "group", bargap=0.02 if labelled else 0)}
    columns = (["group"] if levels else []) + ["bin_start", "bin_end"] + (["band"] if labelled else []) + ["count"]
    return figure, rows, columns, used


def _grouped(c: _Chart, sub: pd.DataFrame, xkey: str, levels: list | None, agg: str) -> pd.DataFrame:
    """One value per x (and colour level), with the rows and valid values behind it."""
    if c.y:
        dropped = int(sub[c.y].isna().sum())
        if dropped and agg not in ("count_rows", "count_missing"):
            c.notes.append(f"{dropped:,} rows with missing {c.y} excluded from the {agg}.")
    keys = [xkey] + ([c.color] if levels else [])
    target = sub[c.y] if c.y else sub[xkey]
    grouped = target.groupby([sub[k] for k in keys], dropna=False)
    result = pd.concat([aggregate(grouped, agg).rename("value"), grouped.size().rename("rows"),
                        grouped.count().rename("valid")], axis=1).reset_index()
    result.columns = ["x"] + (["group"] if levels else []) + ["value", "rows", "valid"]
    # An overflowing sum is infinite, and the JSON output turns infinity into "missing": say so rather than show a
    # blank value for a group that has valid rows.
    if (overflowed := int(np.isinf(pd.to_numeric(result["value"], errors="coerce").to_numpy(dtype=float, na_value=np.nan)).sum())):
        c.notes.append(f"{overflowed:,} aggregated value(s) are too large to represent (infinite) and are shown as missing.")
    return result


def _ordered_categories(c: _Chart, sub: pd.DataFrame, agg: str) -> list:
    """Category values in display order: band order, or ranked by the pooled value of all colours."""
    # Numbers used as categories (ratings, semesters) read in their own order unless a ranking was asked for.
    numbers = not c.bands and pd.api.types.is_numeric_dtype(sub[c.x]) and c.spec.get("top_n") is None
    sort = c.spec.get("sort") or ("bands" if c.bands else "number" if numbers else "descending")
    if sort == "bands" and c.bands:
        present = set(sub[c.x].dropna())
        extra = [None] if sub[c.x].isna().any() else []
        return [label for label in c.bands.labels if label in present or agg.startswith("count")] + extra
    if sort == "number" and numbers:
        return sorted(sub[c.x].dropna().unique()) + ([None] if sub[c.x].isna().any() else [])
    if sort not in ("descending", "ascending", "label"):
        raise ChartError("Sort is descending, ascending or label.")
    target = sub[c.y] if c.y else sub[c.x]
    pooled = aggregate(target.groupby(sub[c.x], dropna=False), agg)
    if sort == "label":
        # Missing is last, as in every other order. Sorting its text "nan" would have put it among the labels.
        return sorted(pooled.index, key=lambda label: (pd.isna(label), str(label)))
    return list(pooled.sort_values(ascending=sort == "ascending", kind="stable").index)


def _bar(c: _Chart):
    c.category()
    if c.y and c.y == c.x:
        raise ChartError("X and Y must be different columns.")
    agg = c.aggregation("mean")
    levels = c.column_levels()
    mode = c.spec.get("barmode") or "group"
    if mode not in ("group", "stack", "percent"):
        raise ChartError("Bar mode is group, stack or percent.")
    if mode != "group" and agg not in ADDITIVE_AGGS:
        raise ChartError("Stacked and percentage bars add parts together, so they need counts or a sum, not an average.")
    sub = c.df[list(dict.fromkeys(k for k in (c.x, c.y, c.color) if k))]
    if c.spec.get("include_missing", True) is False or c.bands:
        sub = sub.dropna(subset=[c.x])
    if levels:
        sub = sub.dropna(subset=[c.color])
    result = _grouped(c, sub, c.x, levels, agg)
    order = _ordered_categories(c, sub, agg)
    top = 20 if c.spec.get("top_n") is None else int(c.spec["top_n"])
    if not 1 <= top <= 100:
        raise ChartError("Top N must be between 1 and 100.")
    if not c.bands and len(order) > top:
        c.notes.append(f"Showing {top} of {len(order):,} categories; the rest are not drawn (not pooled).")
        order = order[:top]
    result = result[result["x"].isin(order)]
    if c.bands and agg.startswith("count"):  # empty bands are real zeros, not absent rows
        empty = [label for label in c.bands.labels if label not in set(result["x"])]
        zeros = [{"x": label, **({"group": level} if levels else {}), "value": 0, "rows": 0, "valid": 0}
                 for label in empty for level in (levels or [None])]
        if zeros:
            result = pd.concat([result, pd.DataFrame(zeros)], ignore_index=True)
    missing = MISSING_LABEL
    while missing in set(sub[c.x].dropna().astype(str)):
        missing += " (null)"
    shown = _labels(order, missing)
    measure = "Rows" if agg == "count_rows" else f"{agg.replace('_', ' ')} of {c.y}"
    column = "value"
    if mode == "percent":
        if (result["value"] < 0).any():
            raise ChartError("Percentages need values that are not negative.")
        denominator = result.groupby("x", dropna=False)["value"].transform("sum") if levels else result["value"].sum()
        result["percent"], column = 100 * result["value"] / denominator, "percent"
        c.notes.append(f"Percentages are of each {c.x} category." if levels else "Percentages are of all rows drawn.")
        measure = f"Percent ({measure.lower()})"
    traces = []
    for i, (level, part) in enumerate([(None, result)] if not levels else [(lv, result[result["group"] == lv]) for lv in levels]):
        traces.append({"type": "bar", "x": _labels(part["x"], missing), "y": clean(part[column].tolist()),
                       "name": str(level) if level is not None else measure, "marker": {"color": c.paint(i)},
                       "hovertemplate": f"%{{x}}<br>{safe_text(measure)}: %{{y:,.4~g}}<extra>%{{fullData.name}}</extra>"})
    layout = _layout(f"{measure} by {c.x}" + (f" and {c.color}" if levels else ""), c.x, measure,
                     barmode="group" if mode == "group" else "stack")
    layout["xaxis"] = {"title": {"text": c.x}, "categoryorder": "array", "categoryarray": shown, "type": "category"}
    position = {label: i for i, label in enumerate(shown)}
    result = result.sort_values("x", key=lambda s: pd.Series(_labels(s, missing), index=s.index).map(position), kind="stable")
    columns = ["x"] + (["group"] if levels else []) + ["value"] + (["percent"] if mode == "percent" else []) + ["rows", "valid"]
    return {"data": traces, "layout": layout}, result[columns].to_dict("records"), columns, len(sub)


def _pie(c: _Chart):
    c.category()
    if c.color:
        raise ChartError("A pie chart shows one grouping. Use a stacked bar chart to split it by a second column.")
    agg = c.aggregation("sum")
    if agg not in ADDITIVE_AGGS:
        raise ChartError("A pie chart shows parts of a whole, so it needs counts or a sum. Use a bar chart for averages.")
    sub = c.df[[k for k in (c.x, c.y) if k]]
    if c.bands:
        sub = sub.dropna(subset=[c.x])
    result = _grouped(c, sub, c.x, None, agg)
    result["x"] = _labels(result["x"])
    if c.bands:
        position = {label: i for i, label in enumerate(c.bands.labels)}
        result = result.sort_values("x", key=lambda s: s.map(position), kind="stable")
    else:
        result = result.sort_values("value", ascending=False, kind="stable")
    result = result[result["value"].fillna(0) != 0]
    if (result["value"] < 0).any() or not len(result):
        raise ChartError("A pie chart needs positive values to share out.")
    top = 10 if c.spec.get("top_n") is None else int(c.spec["top_n"])
    if not 2 <= top <= 20:
        raise ChartError("A pie chart can show 2 to 20 slices.")
    if len(result) > top and not c.bands:
        rest = result.iloc[top - 1:]
        label = f"Other ({len(rest):,} categories)"
        result = pd.concat([result.iloc[:top - 1],
                            pd.DataFrame([{"x": label, **rest[["value", "rows", "valid"]].sum().to_dict()}])], ignore_index=True)
        c.notes.append(f"The smallest {len(rest):,} categories are pooled as “{label}”.")
    result["percent"] = 100 * result["value"] / result["value"].sum()
    measure = "Rows" if agg == "count_rows" else f"{agg.replace('_', ' ')} of {c.y}"
    trace = {"type": "pie", "labels": result["x"].tolist(), "values": clean(result["value"].tolist()), "sort": False,
             "direction": "clockwise", "marker": {"colors": PALETTE * 3}, "textinfo": "percent", "hole": 0.55 if c.kind == "donut" else 0,
             "hovertemplate": "%{label}<br>%{value:,.4~g} (%{percent})<extra></extra>"}
    if c.spec.get("colour"):
        c.notes.append("Pie slices use a palette so they can be told apart; a single colour does not apply.")
    layout = {"title": {"text": f"{measure} by {c.x}"}, "margin": {"l": 20, "r": 20, "t": 50, "b": 20}, "showlegend": True}
    columns = ["x", "value", "percent", "rows", "valid"]
    return {"data": [trace], "layout": layout}, result[columns].to_dict("records"), columns, len(sub)


def _line(c: _Chart):
    kind = _need(c.df, c.x, {"datetime", "numeric"}, "X", "line")
    if c.y and c.y == c.x:
        raise ChartError("X and Y must be different columns.")
    agg = c.aggregation("mean")
    levels = c.column_levels()
    sub = c.df[list(dict.fromkeys(k for k in (c.x, c.y, c.color) if k))].copy()
    xkey = c.x
    if kind == "datetime":
        interval = c.spec.get("interval") or "auto"
        if interval == "auto":
            span = (sub[c.x].max() - sub[c.x].min()).days if sub[c.x].notna().any() else 0
            interval = "day" if span <= 120 else "week" if span <= 730 else "month" if span <= 3650 else "year"
        if interval not in INTERVALS:
            raise ChartError("Interval must be day, week, month, quarter or year.")
        sub = sub.dropna(subset=[c.x])
        xkey = "__date_bucket"
        while xkey in sub:
            xkey += "_"
        sub[xkey] = sub[c.x].dt.to_period(INTERVALS[interval]).dt.start_time
        c.notes.append(f"Dates grouped by {interval}.")
    sub = sub.dropna(subset=[xkey] + ([c.color] if levels else []))
    result = _grouped(c, sub, xkey, levels, agg).sort_values("x")
    measure = "Rows" if agg == "count_rows" else f"{agg.replace('_', ' ')} of {c.y}"
    traces = []
    for i, (level, part) in enumerate([(None, result)] if not levels else [(lv, result[result["group"] == lv]) for lv in levels]):
        traces.append({"type": "scatter", "mode": "lines+markers", "x": clean(part["x"].tolist()), "y": clean(part["value"].tolist()),
                       "name": str(level) if level is not None else measure, "marker": {"color": c.paint(i)}, "line": {"color": c.paint(i)},
                       "hovertemplate": f"%{{x}}<br>{safe_text(measure)}: %{{y:,.4~g}}<extra>%{{fullData.name}}</extra>"})
    columns = ["x"] + (["group"] if levels else []) + ["value", "rows", "valid"]
    figure = {"data": traces, "layout": _layout(f"{measure} by {c.x}" + (f" and {c.color}" if levels else ""), c.x, measure)}
    return figure, result[columns].to_dict("records"), columns, len(sub)


def _scatter(c: _Chart):
    _need(c.df, c.x, {"numeric"}, "X", "scatter")
    _need(c.df, c.y, {"numeric"}, "Y", "scatter")
    if c.x == c.y:
        raise ChartError("X and Y must be different columns.")
    levels = c.column_levels()
    sub = c.df[list(dict.fromkeys(k for k in (c.x, c.y, c.color) if k))].dropna(subset=[c.x, c.y] + ([c.color] if levels else []))
    used = len(sub)
    drawn = sub
    if used > SCATTER_MAX:
        drawn = sub.sample(SCATTER_MAX, random_state=0)
        c.notes.append(f"Showing a random sample of {SCATTER_MAX:,} of {used:,} points (seed 0); statistics use all {used:,}.")
    traces, rows = [], []
    for i, (level, part) in enumerate(c.groups(sub, levels)):
        x, y = part[c.x].astype(float).to_numpy(), part[c.y].astype(float).to_numpy()
        fitted = len(part) >= 3 and np.ptp(x) > 0 and np.ptp(y) > 0
        r = float(np.corrcoef(x, y)[0, 1]) if fitted else None
        row = {**({"group": level} if levels else {}), "rows_with_both": len(part), "pearson_r": r}
        name = str(level) if level is not None else f"{c.y} vs {c.x}"
        shown = drawn if level is None else drawn[drawn[c.color] == level]
        traces.append({"type": "scatter", "mode": "markers", "x": clean(shown[c.x].tolist()), "y": clean(shown[c.y].tolist()),
                       "name": name, "marker": {"color": c.paint(i), "size": 5, "opacity": 0.6},
                       "hovertemplate": f"{safe_text(c.x)}: %{{x}}<br>{safe_text(c.y)}: %{{y}}<extra>%{{fullData.name}}</extra>"})
        if c.spec.get("trendline"):
            slope, intercept = (float(v) for v in np.polyfit(x, y, 1)) if fitted else (None, None)
            row.update(slope=slope, intercept=intercept, r_squared=None if r is None else r * r)
            if fitted:
                ends = [float(x.min()), float(x.max())]
                traces.append({"type": "scatter", "mode": "lines", "x": ends, "y": [slope * v + intercept for v in ends],
                               "name": f"Trend: {name}", "line": {"color": PALETTE[(i if levels else 4) % 8], "dash": "dash"}})
        rows.append(row)
    if not levels and rows[0]["pearson_r"] is not None:
        c.notes.append(f"Pearson r = {rows[0]['pearson_r']:.3f} over {used:,} rows with both values.")
    if c.spec.get("trendline"):
        c.notes.append("Trend lines are least-squares straight lines through these rows. They describe; they do not predict or explain.")
    figure = {"data": traces, "layout": _layout(f"{c.y} vs {c.x}", c.x, c.y)}
    return figure, rows, list(rows[0]), used


def _five_numbers(name, values: pd.Series) -> dict:
    q1, median, q3 = values.quantile([0.25, 0.5, 0.75])
    iqr = q3 - q1
    return {"group": name, "n": len(values), "min": values.min(), "q1": q1, "median": median, "q3": q3, "max": values.max(),
            "mean": values.mean(), "outliers_1_5_iqr": int(((values < q1 - 1.5 * iqr) | (values > q3 + 1.5 * iqr)).sum())}


def _spread(c: _Chart):
    """Box and violin plots: one distribution per group."""
    _need(c.df, c.y, {"numeric"}, "Y", c.kind)
    if c.x:
        if banding.requested(c.spec):
            _need(c.df, c.x, {"numeric"}, "X", c.kind)
            c.band()
        elif _kind(c.df, c.x) not in ("categorical", "boolean") and not (_kind(c.df, c.x) == "numeric" and c.df[c.x].nunique() <= 20):
            # Ratings and codes with few values group naturally; a wide measurement needs bands.
            raise ChartError(f'Groups need a categorical X, a numeric one with at most 20 values, or bands; "{c.x}" is {_kind(c.df, c.x)}.')
        if c.df[c.x].nunique() > 20:
            raise ChartError(f'"{c.x}" has {c.df[c.x].nunique()} categories; {c.kind} plots support at most 20 groups.')
    sub = c.df[[k for k in (c.x, c.y) if k]].dropna()
    groups = [(c.y, sub[c.y])] if not c.x else [(str(k), v[c.y]) for k, v in sub.groupby(c.x, sort=not c.bands)]
    if c.bands:
        groups.sort(key=lambda item: c.bands.labels.index(item[0]))
    traces, rows, sampled = [], [], False
    for i, (name, values) in enumerate(groups):
        values = pd.to_numeric(values, errors="coerce").dropna().astype(float)
        if values.empty:
            continue
        stats = _five_numbers(name, values)
        rows.append(stats)
        if c.kind == "box":
            inside = values[(values >= stats["q1"] - 1.5 * (stats["q3"] - stats["q1"]))
                            & (values <= stats["q3"] + 1.5 * (stats["q3"] - stats["q1"]))]
            traces.append({"type": "box", "name": name, "x": [name], "q1": [clean(stats["q1"])], "median": [clean(stats["median"])],
                           "q3": [clean(stats["q3"])], "lowerfence": [clean(inside.min())], "upperfence": [clean(inside.max())],
                           "mean": [clean(stats["mean"])], "marker": {"color": c.paint(i)}, "boxpoints": False})
        else:
            if len(values) > CURVE_MAX:
                values, sampled = values.sample(CURVE_MAX, random_state=0), True
            traces.append({"type": "violin", "name": name, "x": [name] * len(values), "y": clean(values.tolist()),
                           "box": {"visible": True}, "meanline": {"visible": True}, "points": False, "spanmode": "hard",
                           "line": {"color": c.paint(i)}})
    if c.kind == "box":
        c.notes.append("Whiskers at the most extreme values within 1.5×IQR; outlier counts are in the table (points not drawn).")
    else:
        c.notes.append("The outline is a smoothed estimate of the distribution; the table gives the exact summary values.")
    if sampled:
        c.notes.append(f"Outlines use a random sample of {CURVE_MAX:,} values per group (seed 0); the table uses every value.")
    figure = {"data": traces, "layout": _layout(c.y + (f" by {c.x}" if c.x else ""), c.x or "", c.y, showlegend=False)}
    return figure, rows, ["group", "n", "min", "q1", "median", "q3", "max", "mean", "outliers_1_5_iqr"], len(sub)


def _ecdf(c: _Chart):
    _need(c.df, c.x, {"numeric"}, "X", "ecdf")
    levels = c.column_levels()
    sub = c.df[[k for k in (c.x, c.color) if k]].dropna()
    traces, rows, thinned = [], [], False
    for i, (level, part) in enumerate(c.groups(sub, levels)):
        values = np.sort(part[c.x].astype(float).to_numpy())
        if not len(values):
            continue
        share = 100 * np.arange(1, len(values) + 1) / len(values)
        keep = np.arange(len(values))
        if len(values) > CURVE_MAX:
            keep, thinned = np.unique(np.linspace(0, len(values) - 1, CURVE_MAX).round().astype(int)), True
        traces.append({"type": "scatter", "mode": "lines", "line": {"shape": "hv", "color": c.paint(i)},
                       "name": str(level) if level is not None else c.x, "x": clean(values[keep]), "y": clean(share[keep]),
                       "hovertemplate": f"{safe_text(c.x)} ≤ %{{x}}: %{{y:.1f}}%<extra>%{{fullData.name}}</extra>"})
        p10, median, p90 = np.quantile(values, [.1, .5, .9])
        rows.append({**({"group": level} if levels else {}), "n": len(values), "min": values[0], "percentile_10": p10,
                     "median": median, "percentile_90": p90, "max": values[-1]})
    if not rows:
        raise ChartError(f"{c.x} has no values to plot.")
    c.notes.append("Each point shows the percentage of values at or below that position.")
    if thinned:
        c.notes.append(f"Long curves are drawn through {CURVE_MAX:,} evenly spaced points; the table uses every value.")
    figure = {"data": traces, "layout": _layout(f"Cumulative distribution of {c.x}", c.x, "Percent at or below")}
    return figure, rows, list(rows[0]), len(sub)


def _missing(c: _Chart):
    columns = c.spec.get("columns") or list(c.df.columns)
    if any(column not in c.df.columns for column in columns):
        raise ChartError("Choose columns of this dataset.")
    share = c.df[columns].isna().sum().sort_values(ascending=False, kind="stable")
    rows = [{"column": name, "missing": int(n), "missing_percent": 100 * n / len(c.df) if len(c.df) else 0, "rows": len(c.df)}
            for name, n in share.head(40).items()]
    if not share.sum():
        c.notes.append("None of these columns has missing values.")
    if len(share) > 40:
        c.notes.append(f"Showing the 40 columns with the most missing values of {len(share):,}.")
    plotted = rows[::-1]
    trace = {"type": "bar", "orientation": "h", "y": [r["column"] for r in plotted], "x": [r["missing_percent"] for r in plotted],
             "marker": {"color": c.paint(0)}, "hovertemplate": "%{y}: %{x:.1f}% missing<extra></extra>"}
    layout = _layout("Missing values by column", "Percent missing", "", yaxis={"automargin": True, "type": "category"})
    layout["xaxis"]["range"] = [0, 100]
    return {"data": [trace], "layout": layout}, rows, ["column", "missing", "missing_percent", "rows"], len(c.df)


def _heatmap(c: _Chart):
    columns = c.spec.get("columns") or [name for name in c.df.columns if _kind(c.df, name) == "numeric"][:15]
    if not c.spec.get("columns"):
        c.notes.append("No columns were chosen, so all numeric columns (up to 15) are used.")
    bad = [name for name in columns if _kind(c.df, name) != "numeric"]
    if bad:
        raise ChartError(f"Correlation heatmaps need numeric columns; not numeric: {', '.join(bad)}.")
    if not 2 <= len(columns) <= 15:
        raise ChartError("Choose between 2 and 15 numeric columns.")
    try:
        result = correlation(c.df, columns, c.spec.get("method") or "pearson")
    except ValueError as exc:
        raise ChartError(str(exc)) from None
    figure = {"data": [{"type": "heatmap", "x": columns, "y": columns, "z": result["matrix"], "zmin": -1, "zmax": 1,
                        "colorscale": "RdBu", "customdata": result["pairwise_n"], "texttemplate": "%{z:.2f}",
                        "hovertemplate": "%{y} × %{x}<br>r = %{z:.3f}<br>n = %{customdata:,}<extra></extra>"}],
              "layout": _layout(f"{result['method'].title()} correlation", "", "", yaxis={"autorange": "reversed"})}
    rows = [{"row": a, **{b: result["matrix"][i][j] for j, b in enumerate(columns)}} for i, a in enumerate(columns)]
    c.notes.append("Each coefficient uses the rows that have both values. Correlation is not causation.")
    return figure, rows, ["row"] + columns, len(c.df)


_BUILD = {"histogram": _histogram, "bar": _bar, "pie": _pie, "donut": _pie, "line": _line, "scatter": _scatter, "box": _spread,
          "violin": _spread, "ecdf": _ecdf, "missing": _missing, "heatmap": _heatmap}
# Whether the table lists the plotted values, or summarises raw points that the figure draws.
_SUMMARY_TABLES = ("scatter", "box", "violin", "ecdf")


def build_chart(df: pd.DataFrame, spec: dict[str, Any]) -> dict:
    kind = spec.get("chart_type")
    if kind not in _BUILD:
        raise ChartError(f"Unknown chart type. Choose one of: {', '.join(CHART_TYPES)}.")
    if spec.get("color") and spec.get("color") in (spec.get("x"), spec.get("y")):
        raise ChartError("Choose a different colour grouping column.")
    if banding.requested(spec) and kind not in BANDABLE + ("histogram",):
        raise ChartError(f"Bins apply to histograms and to {', '.join(BANDABLE)} charts.")
    titles = {key: spec.get(key) for key in ("title", "x_label", "y_label")}
    if any(text is not None and (not isinstance(text, str) or len(text) > 120) for text in titles.values()):
        raise ChartError("Titles and axis labels are text of up to 120 characters.")
    chart = _Chart(df, spec, kind)
    try:
        figure, rows, columns, used = _BUILD[kind](chart)
    except banding.BinError as exc:
        raise ChartError(str(exc)) from None
    if titles["title"]:
        figure["layout"]["title"] = {"text": titles["title"]}
    for key, axis in (("x_label", "xaxis"), ("y_label", "yaxis")):
        if titles[key] and axis in figure["layout"]:
            figure["layout"][axis]["title"] = {"text": titles[key]}
    return {
        "kind": "chart",
        "title": figure["layout"]["title"]["text"],
        "spec": {k: v for k, v in spec.items() if v not in (None, "", [])},
        "figure": safe_figure(figure),
        "table": {"columns": columns, "rows": clean(rows)},
        "table_role": "summary" if kind in _SUMMARY_TABLES else "plotted",
        "rows_total": len(df),
        "rows_used": int(used),
        "notes": chart.notes,
    }


def draw_chart(df: pd.DataFrame, overview: dict, spec: dict, scope: dict | None) -> dict:
    """Apply chart populations identically in the workspace and in exported workflows."""
    from .ingest import analysis_view
    from .scope import describe, narrow, scoped, stamp

    df, overview = scoped(df, overview, scope)
    view = analysis_view(df, include_structural=spec.get("include_structural", False))
    structural = len(df) - len(view)
    mode = spec.get("filter_mode", "all")
    view, applied, notes = narrow(view, overview, spec.get("filters"), mode)
    if applied:
        spec = {**spec, "filters": applied}
        notes.append(f"Chart filters: {describe(applied, mode)} ({len(view):,} rows).")
    if structural:
        notes.append(f"{structural} structural row(s) excluded from the chart.")
    result = build_chart(view, spec)
    result["notes"][:0] = notes
    return stamp(result, scope)
