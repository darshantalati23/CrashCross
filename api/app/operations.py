"""Approved, deterministic analysis operations the chat planner may request.

The language model only chooses an operation and its column arguments; every number comes
from these functions. No model-generated code is executed.
"""

from __future__ import annotations

import math
import operator
from typing import Any, Callable

import pandas as pd

from . import bins as banding
from .charts import INTERVALS, ChartError, build_chart
from .eda import op_associations, op_insights
from .entities import normalized as _text
from .filters import OpError, _col, filter_rows, resolve_filters, search_entity
from .inference import kruskal
from .ingest import analysis_view
from .profile import build_overview, column_kind, correlation, numeric_summary, strongest_pairs
from .statistics import AGGREGATIONS, NUMERIC_AGGREGATIONS, aggregate
from .util import clean, safe_figure


def _integer(value: Any, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise OpError(f"{name} must be an integer between {low} and {high}.")
    return value


def op_lookup_rows(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    resolution = None
    if "entity_column" in p or "entity" in p:
        df, resolution = search_entity(df, ov, p.get("entity_column"), p.get("entity"), p.get("match", "smart"))
    columns = p.get("columns", list(df.columns)[:20])
    if not isinstance(columns, list) or not 1 <= len(columns) <= 20:
        raise OpError("Select between 1 and 20 output columns.")
    columns = list(dict.fromkeys(_col(df, c) for c in columns))
    # Keep search fields and likely identifiers visible so duplicate names are not merged.
    identity = [f["column"] for f in p.get("filters", [])] + [c["name"] for c in ov["column_info"] if c["kind"] == "identifier"][:3]
    if resolution:
        identity.insert(0, p["entity_column"])
    limit = _integer(p.get("limit", 50), "limit", 1, 100)
    offset = _integer(p.get("offset", 0), "offset", 0, 200_000)
    if "sort_desc" in p and type(p["sort_desc"]) is not bool:
        raise OpError("sort_desc must be true or false.")
    if p.get("sort_by") is not None:
        c = _col(df, p["sort_by"])
        df = df.sort_values(c, ascending=not p.get("sort_desc", False), kind="stable", na_position="last")
        columns.append(c)
    columns = list(dict.fromkeys(identity + columns))
    part = df.iloc[offset:offset + limit][columns]
    return {"title": "Matching records", "total_results": len(df),
            **({"resolution": resolution} if resolution else {}),
            "facts": {"matches": len(df), "returned": len(part), "offset": offset},
            "table": {"columns": columns, "rows": clean(part.to_dict(orient="records"))}}


def _tell_apart(rows: pd.DataFrame, ov: dict) -> list[dict]:
    """Up to four filters that each select one of several records sharing a label."""
    for column in ov["kinds"]["identifier"]:
        values = rows[column].head(4)
        if values.notna().all() and rows[column].nunique() == len(rows):
            # Up to two categories in which every record differs help the reader pick one.
            shown = rows.head(4)
            traits = [c["name"] for c in ov["column_info"] if c["kind"] in ("categorical", "boolean")
                      and shown[c["name"]].notna().all() and shown[c["name"]].nunique() == len(shown)][:2]
            return [{"column": column, "value": clean(v), "detail": ", ".join(f"{c} {shown[c].iloc[i]}" for c in traits)}
                    for i, v in enumerate(values)]
    return []


def op_compare_entity(df: pd.DataFrame, ov: dict, p: dict, *, target_df: pd.DataFrame | None = None) -> dict:
    entity_column = _col(df, p.get("entity_column"))
    metrics = p.get("columns", ov["kinds"]["numeric"])
    if not 1 <= len(metrics) <= 20 or len(set(metrics)) != len(metrics) or set(metrics) - set(ov["kinds"]["numeric"]):
        raise OpError("Select 1 to 20 distinct quantitative measurements for the comparison.")
    complete = p.get("complete_cases", [])
    if not isinstance(complete, list) or len(complete) > 20 or any(not isinstance(c, str) or c not in df for c in complete):
        raise OpError("Complete cases require a list of up to 20 column names.")
    target_filters = p.get("target_filters", [])
    target_pool = filter_rows(df if target_df is None else target_df, target_filters)
    found, resolution = search_entity(target_pool, ov, entity_column, p.get("entity"), p.get("match", "smart"))
    if len(found) != 1:
        if len(found) > 1:
            resolution = {**resolution, "records": _tell_apart(found, ov)}
        return {"title": "Entity comparison", "resolution": resolution, "notes": [
            "Multiple records match. Choose an exact label or use a record identifier." if len(found) > 1
            else "No record was resolved. Check the label or choose a suggested match."]}
    # Cohort filters are applied by run_operation. Target filters only narrow entity resolution.
    reference = df.loc[_text(df[entity_column]).fillna("").ne("")]
    missing_identity = len(df) - len(reference)
    if complete:
        reference = reference.dropna(subset=complete)
    if p.get("include_target") is False:
        reference = reference.drop(index=found.index, errors="ignore")
    top = p.get("top_quartile_of")
    if top is not None:
        if not isinstance(top, str) or top not in ov["kinds"]["numeric"]:
            raise OpError("A top-quartile cohort needs a quantitative measurement.")
        reference = reference.loc[reference[top] >= reference[top].quantile(.75)]
    rows = []
    for metric in metrics:
        values = reference[metric].dropna()
        score = found[metric].iloc[0]
        n = len(values)
        summary = numeric_summary(values) if n else {}
        row = {"metric": metric, "target": score, "reference_n": n, "metric_missing": len(reference) - n,
               **{f"reference_{k}": summary.get(k) for k in ("mean", "median", "std", "min", "q1", "q3", "max")}}
        measures = dict.fromkeys(("difference_from_mean", "percent_difference_from_mean", "z_score",
                                  "below", "equal", "above", "rank", "rank_population", "percentile", "target_in_reference"))
        if n and pd.notna(score):
            mean, std = summary["mean"], summary["std"]
            below, equal, above = int((values < score).sum()), int((values == score).sum()), int((values > score).sum())
            included = found.index[0] in values.index
            gap = score - mean if mean is not None else None
            measures.update(difference_from_mean=gap, percent_difference_from_mean=100 * gap / mean if mean and mean > 0 else None,
                            z_score=gap / std if gap is not None and std else None, below=below, equal=equal, above=above,
                            rank=above + 1 if included else None, rank_population=n if included else None,
                            percentile=100 * (below + equal / 2) / n, target_in_reference=included)
        rows.append({**row, **measures})
    title = f"Comparison for {found[entity_column].iloc[0]}"
    figure = {}
    if p.get("visualize") is True:
        figure = {"figure": {
            "data": [{"type": "bar", "orientation": "h", "x": [r["percentile"] for r in rows],
                      "y": metrics, "name": "Percentile"}],
            "layout": {"title": {"text": "Position in the reference distribution"},
                       "xaxis": {"title": {"text": "Midrank percentile"}, "range": [0, 100]}, "yaxis": {"automargin": True}},
        }}
    notes = [
        "Reference observations are rows with a nonblank entity, after the requested cohort filters. Repeated observations count separately.",
        "Valid observations are selected per metric. Standard deviation uses n − 1 and quartiles use linear interpolation.",
        "Ranks share 1 + the number of higher scores. Percentiles count lower values plus half the ties, divided by the valid reference count.",
        "The target was excluded from the reference distribution." if p.get("include_target") is False
        else "The target contributes to reference statistics if eligible. A rank is available only when it contributes.",
    ]
    return clean({"title": title, "resolution": resolution, **safe_figure(figure), "facts": {"entity": found[entity_column].iloc[0],
                  "cohort_rows": len(reference), "rows_without_entity": missing_identity,
                  "cohort_exclusions": len(df) - len(reference)},
                  "notes": notes, "table": {"columns": list(rows[0]), "rows": rows}})


def op_overview(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    cols = [{"column": c["name"], "kind": c["kind"], "missing_percent": round(c["missing_percent"], 2), "unique": c["unique"]}
            for c in ov["column_info"]]
    return {"title": "Dataset overview", "facts": {"rows": ov["rows"], "columns": ov["columns"], "duplicate_rows": ov["duplicate_rows"],
            "complete_rows": ov["complete_rows"], "missing_cells": ov["missing_cells"]},
            "table": {"columns": ["column", "kind", "missing_percent", "unique"], "rows": cols}}


def op_describe(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    c = _col(df, p.get("column"))
    kind = df.attrs.get("roles", {}).get(c) or column_kind(df[c], len(df))
    s = df[c]
    facts = {"column": c, "kind": kind, "rows": len(df), "missing": int(s.isna().sum()), "unique": int(s.nunique())}
    if kind == "numeric":
        facts.update(numeric_summary(s))
        return {"title": f"Summary of {c}", "facts": clean(facts)}
    vc = s.value_counts(dropna=False).head(15)
    return {"title": f"Summary of {c}", "facts": clean(facts), "total_results": int(s.nunique(dropna=False)),
            "table": {"columns": ["value", "count", "percent"],
                      "rows": clean([{"value": k, "count": int(v), "percent": 100 * v / len(df)} for k, v in vc.items()])}}


def op_value_counts(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    c = _col(df, p.get("column"))
    top = int(p.get("top_n") or 15)
    top = max(1, min(top, 50))
    vc = df[c].value_counts(dropna=False)
    rows = [{"value": k, "count": int(v), "percent": 100 * v / len(df)} for k, v in vc.head(top).items()]
    return {"title": f"Most frequent values of {c}", "total_results": len(vc), "facts": {"column": c, "distinct_values": int(df[c].nunique()), "rows": len(df),
            "shown": len(rows)}, "table": {"columns": ["value", "count", "percent"], "rows": clean(rows)}}


def _metric(df: pd.DataFrame, ov: dict, spec: dict) -> tuple[str, str | None, float]:
    if not isinstance(spec, dict) or set(spec) - {"agg", "target", "quantile"}:
        raise OpError("A metric accepts agg, target and quantile.")
    method = spec.get("agg") or "mean"
    if method == "count":  # Legacy grouped count has always meant rows.
        method = "count_rows"
    if method not in AGGREGATIONS:
        raise OpError(f"Aggregation must be one of {', '.join(AGGREGATIONS)}.")
    target = None if method == "count_rows" else _col(df, spec.get("target"))
    if method in NUMERIC_AGGREGATIONS and target not in ov["kinds"]["numeric"]:
        raise OpError(f'"{target}" is not a quantitative measurement.')
    q = spec.get("quantile", .5)
    if ("quantile" in spec and method != "quantile") or type(q) not in (float, int) or not 0 <= q <= 1:
        raise OpError("Use quantile only with the quantile aggregation, between 0 and 1.")
    return method, target, q


def op_aggregate(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    return _aggregate(df, ov, p, [])


def op_group_aggregate(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    keys = p.get("group_by")
    keys = [keys] if isinstance(keys, str) else keys
    if not isinstance(keys, list) or not 1 <= len(keys) <= 3:
        raise OpError("Group by 1 to 3 columns.")
    keys = [_col(df, c) for c in keys]
    if len(set(keys)) != len(keys):
        raise OpError("Grouping columns must be distinct.")
    interval = p.get("interval")
    if interval is None:
        return _aggregate(df, ov, p, keys)
    if interval not in INTERVALS or len(keys) != 1 or keys[0] not in ov["kinds"]["datetime"]:
        raise OpError("interval groups one date column by day, week, month, quarter or year.")
    dated = df[df[keys[0]].notna()]
    periods = dated[keys[0]].dt.to_period(INTERVALS[interval])
    # Days and weeks are labelled by their first date; longer periods read as "2025-12", "2025Q4" or "2025".
    labels = periods.dt.start_time.dt.strftime("%Y-%m-%d") if interval in ("day", "week") else periods.astype(str)
    out = _aggregate(dated, ov, p, keys, groupers=[labels])
    out["title"] = f"Aggregates by {interval} of {keys[0]}"
    out["notes"].append(f"Dates grouped by {interval}; {len(df) - len(dated):,} rows without a date are left out.")
    return out


_HAVING = {"gt": (operator.gt, "above"), "gte": (operator.ge, "at least"), "lt": (operator.lt, "below"),
           "lte": (operator.le, "at most"), "eq": (operator.eq, "exactly"), "ne": (operator.ne, "other than")}


def _having(result: pd.DataFrame, column: str, rule: Any, metric: str) -> tuple[pd.DataFrame, dict, str]:
    """Keep the groups whose own figure passes the threshold. Groups without a figure never do."""
    if (not isinstance(rule, dict) or set(rule) != {"op", "value"} or rule["op"] not in _HAVING
            or type(rule["value"]) not in (int, float) or not math.isfinite(rule["value"])):
        raise OpError("A group threshold is {op, value}, with a comparison operator and a number.")
    compare, words = _HAVING[rule["op"]]
    kept = result[compare(result[column], rule["value"]).fillna(False) & result[column].notna()]
    facts = {"groups_total": len(result), "groups_meeting": len(kept)}
    return kept, facts, f"Kept {len(kept):,} of {len(result):,} groups whose {metric} is {words} {rule['value']:,}."


def _aggregate(df: pd.DataFrame, ov: dict, p: dict, keys: list[str], *, groupers: list | None = None) -> dict:
    specs = p.get("metrics", [{k: v for k, v in p.items() if k in ("target", "agg", "quantile")}])
    if not isinstance(specs, list) or not 1 <= len(specs) <= 12:
        raise OpError("Supply 1 to 12 aggregation metrics.")
    if "metrics" in p and {"target", "agg", "quantile"} & p.keys():
        raise OpError("Use metrics or a single target and aggregation.")
    metrics = [_metric(df, ov, item) for item in specs]
    notes = ["Valid, missing and distinct counts refer to the metric column. Row count includes all rows in the group."]
    if not keys:
        rows = []
        for method, target, q in metrics:
            s = df[target] if target is not None else df.index.to_series()
            rows.append({"metric": method, "column": target, "value": aggregate(s, method, q),
                         "rows": len(s), "valid": int(s.count()), "missing": int(s.isna().sum())})
        return {"title": "Dataset aggregates", "notes": notes,
                "table": {"columns": list(rows[0]), "rows": clean(rows)}}
    groupers = groupers or [df[col] for col in keys]
    parts = []
    for i, (method, target, q) in enumerate(metrics, 1):
        source = df[target] if target is not None else df.index.to_series()
        grouped = source.groupby(groupers, dropna=False, sort=False)
        value, count = ("value", "n") if len(metrics) == 1 else (f"value_{i}", f"valid_{i}")
        parts.extend([aggregate(grouped, method, q).rename(value), grouped.count().rename(count)])
    result = pd.concat(parts, axis=1)
    first = parts[0].name
    order = p.get("order", "desc")
    if order not in ("asc", "desc", "group"):
        raise OpError("Order groups asc, desc or group.")
    # "group" lists the groups by their own labels (quality 3, 4, 5 …) instead of ranking them by the figure.
    result = result.sort_index() if order == "group" else result.sort_values(first, ascending=order == "asc", kind="stable")
    if p.get("percent_contribution") is True:
        method = metrics[0][0]
        if len(metrics) != 1 or method not in ("sum", "count_rows", "count_valid", "count_missing") or (result[first] < 0).any():
            raise OpError("Percentage contributions need one additive metric with nonnegative group totals.")
        denominator = result[first].sum(min_count=1)
        result["percent_of_total"] = 100 * result[first] / denominator if pd.notna(denominator) and denominator else None
        notes.append(f"Percentage denominator is the {clean(denominator)} total across all groups before display limits.")
    facts = {"group_by": ", ".join(keys), "metrics": ", ".join(f"{m} {t or ''}".strip() for m, t, _ in metrics)}
    if p.get("having") is not None:
        result, counted, note = _having(result, first, p["having"], facts["metrics"].split(", ")[0].replace("_", " "))
        facts.update(counted)
        notes.append(note)
    result.index.names = ["group"] if len(keys) == 1 else [f"group_{i}" for i in range(1, len(keys) + 1)]
    table = result.head(p.get("top_n", 20)).reset_index()
    return {"title": f"Aggregates by {', '.join(keys)}", "total_results": len(result), "notes": notes, "facts": facts,
            "table": {"columns": list(table.columns), "rows": clean(table.to_dict("records"))}}


def op_share(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    """What share of the analysed rows, or of a nonnegative total, also meets a second set of conditions."""
    part, method = p.get("part"), p.get("agg") or "count_rows"
    if not isinstance(part, list) or not part:
        raise OpError("A share needs the conditions that define the part.")
    if method not in ("count_rows", "sum"):
        raise OpError("A share counts rows or adds up a measurement.")
    inside = df.index.isin(filter_rows(df, part, p.get("part_mode", "all")).index)
    target, values = None, pd.Series(1, index=df.index)
    if method == "sum":
        target = _col(df, p.get("target"))
        if target not in ov["kinds"]["numeric"] or (df[target] < 0).any():
            raise OpError("A share of a total needs a measurement without negative values.")
        values = df[target]
    frame = pd.DataFrame({"whole": values, "part": values.where(inside, 0)}).dropna(subset=["whole"])
    group = p.get("group_by")
    if group is not None:
        group = _col(df, group)
        if df[group].nunique() > 50:
            raise OpError("Split a share by a column with at most 50 values.")
        frame = frame.groupby(df.loc[frame.index, group], dropna=False, sort=False).sum()
    else:
        frame = frame.sum().to_frame().T
    frame["percent"] = 100 * frame["part"] / frame["whole"].where(frame["whole"] != 0)
    if method == "count_rows":
        frame[["part", "whole"]] = frame[["part", "whole"]].astype(int)
    if group is not None:
        frame = frame.sort_values("percent", ascending=False, kind="stable").rename_axis("group").reset_index()
    notes = [f"The share is the part divided by the whole, {'in rows' if target is None else f'adding up {target}'}."]
    for column in dict.fromkeys(f["column"] for f in part if f.get("op") not in ("is_null", "not_null")):
        if missing := int(df[column].isna().sum()):
            notes.append(f"{missing:,} rows have no {column}: they count in the whole but not in the part.")
    if target and (missing := int(df[target].isna().sum())):
        notes.append(f"{missing:,} rows have no {target} and are left out of both.")
    total = frame[["part", "whole"]].sum()
    facts = {"measure": f"total {target}" if target else "rows", "group_by": group,
             **({"part": total["part"], "whole": total["whole"], "percent": 100 * total["part"] / total["whole"] if total["whole"] else None}
                if group is None else {"groups": len(frame)})}
    return clean({"title": f"Share of {facts['measure']}", "facts": facts, "notes": notes,
                  "table": {"columns": list(frame.columns), "rows": frame.to_dict("records")}})


def op_rank(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    metric = _col(df, p.get("column"))
    if metric not in ov["kinds"]["numeric"]:
        raise OpError("Ranking needs a quantitative measurement.")
    cols = [_col(df, c) for c in p.get("columns", [])]
    if len(cols) > 10:
        raise OpError("Choose up to 10 identifying columns.")
    order = p.get("order", "top")
    if order not in ("top", "bottom"):
        raise OpError("Order must be top or bottom.")
    valid = df[metric].dropna()
    rank = valid.rank(method="min", ascending=order == "bottom").astype(int)
    selected = rank.loc[rank <= p.get("top_n", 10)].sort_values(kind="stable")
    output = list(dict.fromkeys(cols + [metric]))
    rows = df.loc[selected.index[:100], output].to_dict("records")
    rank_label = "rank" if "rank" not in output else "competition rank"
    for row, r in zip(rows, selected):
        row[rank_label] = r
    return {"title": f"{order.title()} ranks by {metric}", "total_results": len(selected),
            "facts": {"valid": len(valid), "missing": len(df) - len(valid)},
            "notes": ["Ties share the same rank. The table shows at most 100 records, including ties at the requested cutoff when space allows."],
            "table": {"columns": [rank_label, *output], "rows": clean(rows)}}


def op_correlation(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    cols = p.get("columns") or ov["kinds"]["numeric"]
    cols = [_col(df, c) for c in cols]
    if set(cols) - set(ov["kinds"]["numeric"]):
        raise OpError("Correlation needs quantitative measurements. Identifiers and categories are excluded.")
    method = p.get("method") or "pearson"
    try:
        corr = correlation(df, cols, method)
    except ValueError as e:
        raise OpError(str(e)) from None
    pairs = strongest_pairs(corr, 10)
    total = sum(corr["matrix"][i][j] is not None for i in range(len(corr["columns"])) for j in range(i + 1, len(corr["columns"])))
    return {"title": f"Strongest {method} correlations", "total_results": total,
            "facts": {"method": method, "columns_considered": len(cols), "undefined_pairs": len(cols) * (len(cols) - 1) // 2 - total},
            "notes": [f"Analysed {', '.join(cols)}. Each pair needs at least 3 valid observations and variation in both columns. Correlation describes association."],
            "table": {"columns": ["a", "b", "r", "n"], "rows": pairs}}


def op_missingness(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    rows = sorted(({"column": c["name"], "missing": c["missing"], "missing_percent": c["missing_percent"]} for c in ov["column_info"]),
                  key=lambda r: -r["missing"])
    top = max(1, min(int(p.get("top_n") or 15), 50))
    return {"title": "Missing values by column", "total_results": len(rows), "facts": {"rows": ov["rows"], "missing_cells": ov["missing_cells"], "complete_rows": ov["complete_rows"]},
            "table": {"columns": ["column", "missing", "missing_percent"], "rows": clean(rows[:top])}}


def op_outliers(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    metric = _col(df, p.get("column"))
    if metric not in ov["kinds"]["numeric"]:
        raise OpError("Outlier screening needs a quantitative measurement.")
    valid = df[metric].dropna()
    lower = upper = None
    outside = valid.iloc[:0]
    if len(valid) >= 4:
        q1, q3 = valid.quantile([.25, .75])
        iqr = q3 - q1
        lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        outside = valid[(valid < lower) | (valid > upper)].sort_values(kind="stable")
    rows = [{"record_number": int(i) + 1, "value": v, "side": "low" if v < lower else "high"}
            for i, v in outside.head(p.get("top_n", 20)).items()]
    notes = ["Tukey fences flag unusually low or high values. A flag alone gives no evidence that a record is erroneous."]
    if len(valid) < 4:
        notes.append("Screening unavailable below four valid values.")
    elif lower == upper:
        notes.append("The middle half of values is constant. Any value outside that shared value crosses the fences.")
    return clean({"title": f"Outlier screening for {metric}", "total_results": len(outside), "notes": notes,
                  "facts": {"valid": len(valid), "missing": len(df) - len(valid), "lower_fence": lower, "upper_fence": upper,
                            "flagged": len(outside) if lower is not None else None},
                  "table": {"columns": ["record_number", "value", "side"], "rows": rows}})


def op_crosstab(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    r, c = _col(df, p.get("row")), _col(df, p.get("col"))
    if df[r].nunique() > 20 or df[c].nunique() > 20:
        raise OpError("Cross-tabulations are limited to columns with at most 20 categories each.")
    ct = pd.crosstab(df[r], df[c])
    if r == c:
        raise OpError("Choose two different cross-tab columns.")
    n = int(ct.values.sum())
    v = None
    if n and min(ct.shape) > 1:
        expected = ct.sum(axis=1).to_numpy()[:, None] * ct.sum(axis=0).to_numpy()[None, :] / n
        v = float((((ct.to_numpy() - expected) ** 2 / expected).sum() / n / (min(ct.shape) - 1)) ** .5)
    rows = [{"row_value": a, "column_value": b, "count": int(v), "row_n": int(row.sum()),
             "percent_of_row": 100 * v / row.sum(), "percent_of_table": 100 * v / n}
            for a, row in ct.iterrows() for b, v in row.items()]
    return {"title": f"Counts of {r} × {c}", "facts": {"row": r, "col": c, "rows_counted": n, "rows_excluded": len(df) - n, "cramers_v": v},
            "notes": ["Cramér’s V is a descriptive association measure. Small samples and sparse cells can inflate it."],
            "table": {"columns": ["row_value", "column_value", "count", "row_n", "percent_of_row", "percent_of_table"], "rows": clean(rows)}}


def op_bin_counts(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    """How many rows fall in each value band, optionally split by group or summarising another column."""
    column = _col(df, p.get("column"))
    if column not in ov["kinds"]["numeric"]:
        raise OpError("Bands need a quantitative measurement.")
    spec = {k: p[k] for k in banding.KEYS if k in p}
    try:
        bands = banding.make(df[column], spec if banding.requested(spec) else {**spec, "bins": 10})
    except banding.BinError as exc:
        raise OpError(str(exc)) from None
    rows, left = bands.table(df[column])
    notes = [bands.note, *bands.exclusions(df[column])]
    columns = ["band", "count", "percent"]
    labelled = bands.column(df[column])
    if p.get("group_by") is not None:
        group = _col(df, p["group_by"])
        if df[group].nunique() > 12:
            raise OpError("Split bands by a column with at most 12 values.")
        counts = pd.crosstab(labelled, df[group]).reindex(bands.labels, fill_value=0)
        for row in rows:
            row.update({f"{group}: {level}": int(n) for level, n in counts.loc[row["band"]].items()})
        columns += [f"{group}: {level}" for level in counts.columns]
    if p.get("target") is not None:
        method, target, q = _metric(df, ov, {"agg": p.get("agg") or "mean", "target": p["target"]})
        values = aggregate((df[target] if target else df.index.to_series()).groupby(labelled), method, q)
        name = f"{method} of {target}" if target else "rows"
        for row in rows:
            row[name] = values.get(row["band"])
        columns.append(name)
    return {"title": f"{column} by value band", "notes": notes,
            "facts": {"column": column, "bands": len(rows), "values_in_bands": left["in_bands"], "missing": left["missing"],
                      "outside_range": left["below_range"] + left["above_range"]},
            "table": {"columns": columns, "rows": clean([{c: row.get(c) for c in columns} for row in rows])}}


def op_group_compare(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    """Do groups differ in a measurement? Summaries per group, with a rank-based test and effect size."""
    group, target = _col(df, p.get("group_by")), _col(df, p.get("target"))
    if target not in ov["kinds"]["numeric"] or group == target:
        raise OpError("Compare a quantitative measurement between the groups of another column.")
    pairs = df[[group, target]].dropna()
    if not 2 <= pairs[group].nunique() <= 20:
        raise OpError(f"Group comparison needs 2 to 20 groups; {group} has {pairs[group].nunique():,}.")
    rows, parts, small = [], [], []
    for level, part in pairs.groupby(group, observed=True):
        values = part[target].astype(float)
        summary = numeric_summary(values)
        rows.append({"group": level, "n": len(values), **{k: summary.get(k) for k in ("mean", "median", "std", "q1", "q3")}})
        if len(values) >= 5:
            parts.append(values.to_numpy())
        else:
            small.append(str(level))
    rows.sort(key=lambda row: -row["median"])
    test = kruskal(parts)
    notes = ["The test compares rank positions, so it does not assume normally distributed values. "
             "A difference between groups does not show that the grouping causes it."]
    if small:
        notes.append(f"Groups with fewer than 5 values are summarised but left out of the test: {', '.join(small)}.")
    if not test:
        notes.append("No test was run: at least two groups need 5 or more differing values.")
    return {"title": f"{target} compared between {group} groups", "notes": notes,
            "facts": clean({"group_by": group, "target": target, "groups": len(rows), "tested_values": test and test["n"],
                            "test": ("Mann-Whitney" if len(parts) == 2 else "Kruskal-Wallis") if test else None,
                            "p_value": test and test["p"], "epsilon_squared": test and test["epsilon_squared"]}),
            "table": {"columns": list(rows[0]), "rows": clean(rows)}}


CHART_KEYS = ("chart_type", "x", "y", "color", "agg", "top_n", "interval", "columns", "method", "sort", "barmode",
              "trendline", "colour", "title", "x_label", "y_label", "include_missing", *banding.KEYS)


def op_chart(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    try:
        res = build_chart(df, {k: p[k] for k in CHART_KEYS if k in p})
    except ChartError as e:
        raise OpError(str(e)) from None
    res["facts"] = {"rows_used": res["rows_used"], "rows_total": res["rows_total"]}
    return res


OPERATIONS: dict[str, tuple[Callable[[pd.DataFrame, dict, dict], dict], str]] = {
    "lookup_rows": (op_lookup_rows, "Retrieve records. For descriptive entity labels use entity_column and entity. params: {entity_column?, entity?, match?: smart|eq, filters?, columns?, sort_by?, sort_desc?, limit?, offset?}."),
    "compare_entity": (op_compare_entity, "Compare a named entity against peers. params: {entity_column, entity, columns?: [numeric measures], filters?: [cohort filters], target_filters?: [record disambiguation filters], complete_cases?: [column names], top_quartile_of?: numeric column, include_target?: boolean, visualize?: boolean}. Omit columns to use quantitative measures when the user delegates."),
    "overview": (op_overview, "Shape, duplicate rows, and each column's kind, missing % and distinct count. params: {}"),
    "describe_column": (op_describe, "Summary statistics (numeric) or category frequencies of one column. params: {column}"),
    "value_counts": (op_value_counts, "Most frequent values of a column. params: {column, top_n?}"),
    "group_aggregate": (op_group_aggregate, "Compare groups; group_by may be any column, including numeric codes, ratings or years. Average X by Y is this operation with group_by Y and target X, never two separate averages. params: {group_by: column or list of up to 3, target?, agg?, quantile?, metrics?: [{target?, agg, quantile?}], interval?: day|week|month|quarter|year (when group_by is one date column), top_n?, order?: asc|desc|group (by the grouping labels, for numbers such as ratings or years), percent_contribution?: boolean, having?: {op: gt|gte|lt|lte|eq|ne, value: number} to keep groups by their first metric}."),
    "share": (op_share, "Percentage of rows, or of a nonnegative sum, that also meets a second condition. filters define the whole and part the subset. params: {part: [filters], part_mode?: all|any, agg?: count_rows|sum, target?, group_by?}."),
    "aggregate": (op_aggregate, "Ungrouped metrics. params: {metrics: [{target?, agg: count_rows|count_valid|count_missing|count_distinct|sum|mean|median|min|max|std|quantile, quantile?: 0..1}]}"),
    "rank": (op_rank, "Rank records by a numeric metric with ties. params: {column, columns?: [identifying columns], order?: top|bottom, top_n?}"),
    "outliers": (op_outliers, "Screen quantitative values with Tukey fences. params: {column, top_n?}"),
    "correlation": (op_correlation, "Strongest pairwise correlations among numeric columns. params: {columns?, method: pearson|spearman}"),
    "missingness": (op_missingness, "Columns with the most missing values. params: {top_n?}"),
    "crosstab": (op_crosstab, "Count table of two categorical columns (≤ 20 categories each). params: {row, col}"),
    "insights": (op_insights, "Automatic exploratory analysis: ranked findings on quality, distributions, relationships, groups and trends. params: {depth?: quick|detailed, objective?: text}"),
    "associations": (op_associations, "Which other columns are associated with one target column, each with a measure suited to its type. params: {target, top_n?}"),
    "bin_counts": (op_bin_counts, "Rows per value band of a numeric column. A width is not a count. params: {column, bin_width? | bins? | bin_edges?, bin_start?, bin_end?, closed?: left|right, bin_labels?, group_by?, target?, agg?}"),
    "group_compare": (op_group_compare, "Whether groups differ in a measurement, with a rank-based test and effect size. params: {group_by, target}"),
    "chart": (op_chart, "Draw or redraw a chart. params: {chart_type: histogram|bar|pie|donut|line|scatter|box|violin|ecdf|missing|heatmap, x?, y?, color?, agg?, bins? | bin_width? | bin_edges?, bin_start?, bin_end?, closed?, bin_labels?, barmode?: group|stack|percent, trendline?: boolean, sort?: descending|ascending|label, colour?, title?, top_n?, interval?, columns?, method?}"),
}

_PARAMS = {
    "lookup_rows": {"columns", "sort_by", "sort_desc", "limit", "offset", "entity_column", "entity", "match"}, "overview": set(),
    "compare_entity": {"columns", "entity_column", "entity", "match", "target_filters", "complete_cases", "top_quartile_of", "visualize", "include_target"},
    "describe_column": {"column"}, "value_counts": {"column", "top_n"},
    "group_aggregate": {"group_by", "target", "agg", "top_n", "metrics", "quantile", "percent_contribution", "order", "interval", "having"},
    "share": {"part", "part_mode", "agg", "target", "group_by"},
    "aggregate": {"target", "agg", "metrics", "quantile"}, "rank": {"column", "columns", "order", "top_n"},
    "outliers": {"column", "top_n"},
    "correlation": {"columns", "method"},
    "missingness": {"top_n"}, "crosstab": {"row", "col"}, "insights": {"depth", "objective"}, "associations": {"target", "top_n"},
    "bin_counts": {"column", "group_by", "target", "agg", *banding.KEYS}, "group_compare": {"group_by", "target"},
    "chart": set(CHART_KEYS),
}


def run_operation(name: str, df: pd.DataFrame, overview: dict, params: dict) -> dict:
    if not isinstance(name, str) or name not in OPERATIONS:
        raise OpError(f'"{name}" is not an approved operation.')
    if not isinstance(params, dict) or set(params) - (_PARAMS[name] | {"filters", "filter_mode", "include_structural"}):
        raise OpError("The query contains unsupported parameters; use the documented operation and filters.")
    for k in ("top_n", "bins"):
        if k in params:
            _integer(params[k], k, 1, 100 if k == "bins" else 50)
    if "columns" in params and (not isinstance(params["columns"], list) or any(not isinstance(c, str) for c in params["columns"])):
        raise OpError("columns must be a list of column names.")
    total_rows = len(df)
    for key in ("include_structural", "visualize", "percent_contribution", "include_target", "trendline", "include_missing"):
        if key in params and type(params[key]) is not bool:
            raise OpError(f"{key} must be true or false.")
    include_structural = params.get("include_structural", name == "lookup_rows")
    source = df if name == "lookup_rows" and include_structural else analysis_view(df, include_structural=include_structural)
    corrections: list[str] = []
    for key in ("filters", "target_filters", "part"):
        if params.get(key):
            resolved, notes = resolve_filters(source, overview, params[key], key)
            params = {**params, key: resolved}
            corrections += notes
    selected = filter_rows(source, params.get("filters", []), params.get("filter_mode", "all"))
    # Operations that report column profiles need them recomputed for the rows actually analysed.
    profiled = name in ("overview", "missingness", "insights", "associations")
    ov = build_overview(selected) if profiled and (len(selected) != total_rows or params.get("filters")) else overview
    out = (op_compare_entity(selected, ov, params, target_df=source) if name == "compare_entity"
           else OPERATIONS[name][0](selected, ov, params))
    returned = len(out.get("table", {}).get("rows", []))
    total_results = out.get("total_results", returned)
    truncated = returned < total_results
    matched = out.get("resolution", {}).get("matched_rows", len(selected))
    scope = df.attrs.get("scope")
    rows_are = "rows of the cleaned data" if df.attrs.get("cleaned") else "uploaded rows"
    out["evidence"] = {"rows_searched": total_rows, "rows_matched": matched, "search_complete": True,
                       "results_total": total_results, "results_returned": returned, "output_truncated": truncated,
                       **({"global_filters": scope} if scope else {}), **({"cleaned": True} if df.attrs.get("cleaned") else {})}
    notes = out.setdefault("notes", [])
    notes[:0] = corrections
    if len(source) != total_rows:
        out["evidence"]["structural_rows_excluded"] = total_rows - len(source)
        notes.append(f"Excluded {total_rows - len(source):,} structural rows flagged during import. Review their original values in Rows.")
    if source.attrs.get("structure_applied") and source.attrs.get("derived_missing_cells"):
        notes.append("Cached row sums with missing inputs are treated as unavailable.")
    searched = f"{total_rows:,} rows left by the global filters" if scope else f"{total_rows:,} {rows_are}"
    notes.append(f"Searched all {searched}. {len(selected):,} rows pass the supplied filters.")
    if truncated:
        notes.append(f"Showing {returned:,} of {total_results:,} results. Absence from this partial table does not mean absence from the dataset.")
    if name == "lookup_rows" and matched > 1 and out.get("resolution"):
        notes.append("Multiple records match. They are kept separate; use an identifier or additional filters to select a person uniquely.")
    if name == "lookup_rows" and not matched:
        notes.append("No records match these filters. Text equality ignores case and repeated spaces; try contains for a partial name or check spelling.")
    out.setdefault("kind", "analysis")
    out["operation"] = name
    out["params"] = clean(params or {})
    return out
