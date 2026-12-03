"""Approved, deterministic analysis operations the chat planner may request.

The language model only chooses an operation and its column arguments; every number comes
from these functions. No model-generated code is executed.
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

import pandas as pd

from .charts import ChartError, build_chart
from .entities import match_entity, normalized as _text
from .ingest import analysis_view
from .profile import build_overview, column_kind, correlation, numeric_summary, strongest_pairs
from .statistics import AGGREGATIONS, NUMERIC_AGGREGATIONS, aggregate
from .util import clean


class OpError(ValueError):
    pass


def _col(df: pd.DataFrame, name: Any) -> str:
    if not isinstance(name, str) or name not in df.columns:
        raise OpError(f'Column "{name}" does not exist in this dataset.')
    return name


def search_entity(df: pd.DataFrame, ov: dict, column: str, value: str, mode: str = "smart") -> tuple[pd.DataFrame, dict]:
    column = _col(df, column)
    if not isinstance(value, str) or not value.strip() or len(value) > 500 or mode not in ("smart", "eq", "contains", "starts_with"):
        raise OpError("Search needs a non-empty value and a valid search mode.")
    if mode != "smart" or column in ov["kinds"]["identifier"] or pd.api.types.is_numeric_dtype(df[column]):
        applied = "eq" if mode == "smart" else mode
        rows = filter_rows(df, [{"column": column, "op": applied, "value": value}])
        return rows, clean({"status": "matched" if len(rows) else "unmatched", "method": applied,
                            "matched_rows": len(rows), "candidates": rows[column].drop_duplicates().head(4).tolist()})
    hits, resolution = match_entity(df[column], value)
    return df.loc[hits], resolution


def filter_rows(df: pd.DataFrame, filters: Any, mode: str = "all") -> pd.DataFrame:
    """Validated filters scan the complete table, never a preview or a top-N result."""
    if not isinstance(filters, list) or len(filters) > 10 or mode not in ("all", "any"):
        raise OpError("Use up to 10 filters with filter_mode 'all' or 'any'.")
    if not filters:
        return df
    mask = pd.Series(mode == "all", index=df.index)
    for f in filters:
        if not isinstance(f, dict) or set(f) - {"column", "op", "value"}:
            raise OpError("Each filter needs column, op and value (except is_null/not_null).")
        c = _col(df, f.get("column"))
        op, value, s = f.get("op"), f.get("value"), df[c]
        if op in ("is_null", "not_null"):
            hit = s.isna() if op == "is_null" else s.notna()
        else:
            values = value if op == "in" else [value]
            if not isinstance(values, list) or not 1 <= len(values) <= 100 or any(
                not isinstance(v, (str, int, float, bool)) or isinstance(v, str) and len(v) > 500
                or isinstance(v, float) and not math.isfinite(v) for v in values
            ):
                raise OpError("Filter values must be text, numbers or booleans; use is_null for missing values.")
            if op in ("contains", "starts_with"):
                if not isinstance(value, str) or not value.strip():
                    raise OpError("Text search needs a non-empty value.")
                target = _text(pd.Series([value])).iloc[0]
                text = _text(s)
                hit = text.str.contains(target, regex=False, na=False) if op == "contains" else text.str.startswith(target, na=False)
            elif op in ("eq", "ne", "in", "gt", "gte", "lt", "lte"):
                if pd.api.types.is_bool_dtype(s):
                    values = [v.strip().casefold() == "true" if isinstance(v, str) and v.strip().casefold() in ("true", "false") else v for v in values]
                    if any(not isinstance(v, bool) for v in values) or op not in ("eq", "ne", "in"):
                        raise OpError("Boolean columns need true/false equality filters.")
                    target, source = values, s
                elif pd.api.types.is_numeric_dtype(s):
                    if any(isinstance(v, bool) for v in values):
                        raise OpError("Numeric filters need finite numbers.")
                    try:
                        numbers = [Decimal(str(v)) for v in values]
                        if not all(v.is_finite() and (v.is_zero() or -323 <= v.adjusted() <= 308) for v in numbers):
                            raise ValueError
                        # Keep integer identifiers exact above 2**53; float coercion can match a neighbour.
                        target = [int(v) if v == v.to_integral_value() else float(v) for v in numbers]
                    except (InvalidOperation, ValueError, TypeError, OverflowError):
                        raise OpError("Numeric filters need finite numbers.") from None
                    if not all(not isinstance(v, float) or math.isfinite(v) for v in target):
                        raise OpError("Numeric filters need finite numbers.")
                    source = s
                elif pd.api.types.is_datetime64_any_dtype(s):
                    try:
                        target = [pd.Timestamp(v) for v in values if isinstance(v, str)]
                        if len(target) != len(values) or any(pd.isna(v) for v in target):
                            raise ValueError
                    except (ValueError, TypeError):
                        raise OpError("Date filters need valid date strings.") from None
                    source = s
                else:
                    if op not in ("eq", "ne", "in"):
                        raise OpError("Use equality or text search for text columns; ordered comparisons need numbers or dates.")
                    target, source = _text(pd.Series(values)).tolist(), _text(s)
                try:
                    if op == "in":
                        hit = source.isin(target)
                    else:
                        hit = getattr(source, {"gte": "ge", "lte": "le"}.get(op, op))(target[0])
                except (TypeError, ValueError):
                    raise OpError(f'The filter value cannot be compared with "{c}".') from None
                hit = hit & s.notna()  # missing values never silently satisfy ne/comparisons
            else:
                raise OpError(f"Unknown filter operator '{op}'.")
        hit = hit.fillna(False)
        mask = mask & hit if mode == "all" else mask | hit
    return df.loc[mask]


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
    columns = list(dict.fromkeys(identity + columns))
    limit = _integer(p.get("limit", 50), "limit", 1, 100)
    offset = _integer(p.get("offset", 0), "offset", 0, 200_000)
    if "sort_desc" in p and type(p["sort_desc"]) is not bool:
        raise OpError("sort_desc must be true or false.")
    if p.get("sort_by") is not None:
        c = _col(df, p["sort_by"])
        df = df.sort_values(c, ascending=not p.get("sort_desc", False), kind="stable", na_position="last")
    part = df.iloc[offset:offset + limit][columns]
    return {"title": "Matching records", "total_results": len(df),
            **({"resolution": resolution} if resolution else {}),
            "facts": {"matches": len(df), "returned": len(part), "offset": offset},
            "table": {"columns": columns, "rows": clean(part.to_dict(orient="records"))}}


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
    return clean({"title": title, "resolution": resolution, **figure, "facts": {"entity": found[entity_column].iloc[0],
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
    return _aggregate(df, ov, p, keys)


def _aggregate(df: pd.DataFrame, ov: dict, p: dict, keys: list[str]) -> dict:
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
    groupers = [df[col] for col in keys]
    parts = []
    for i, (method, target, q) in enumerate(metrics, 1):
        source = df[target] if target is not None else df.index.to_series()
        grouped = source.groupby(groupers, dropna=False, sort=False)
        value, count = ("value", "n") if len(metrics) == 1 else (f"value_{i}", f"valid_{i}")
        parts.extend([aggregate(grouped, method, q).rename(value), grouped.count().rename(count)])
    result = pd.concat(parts, axis=1)
    first = parts[0].name
    result = result.sort_values(first, ascending=False, kind="stable")
    if p.get("percent_contribution") is True:
        method = metrics[0][0]
        if len(metrics) != 1 or method not in ("sum", "count_rows", "count_valid", "count_missing") or (result[first] < 0).any():
            raise OpError("Percentage contributions need one additive metric with nonnegative group totals.")
        denominator = result[first].sum(min_count=1)
        result["percent_of_total"] = 100 * result[first] / denominator if pd.notna(denominator) and denominator else None
        notes.append(f"Percentage denominator is the {clean(denominator)} total across all groups before display limits.")
    result.index.names = ["group"] if len(keys) == 1 else [f"group_{i}" for i in range(1, len(keys) + 1)]
    table = result.head(p.get("top_n", 20)).reset_index()
    return {"title": f"Aggregates by {', '.join(keys)}", "total_results": len(result), "notes": notes,
            "facts": {"group_by": ", ".join(keys), "metrics": ", ".join(f"{m} {t or ''}".strip() for m, t, _ in metrics)},
            "table": {"columns": list(table.columns), "rows": clean(table.to_dict("records"))}}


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


def op_chart(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    spec = {k: p.get(k) for k in ("chart_type", "x", "y", "color", "agg", "bins", "top_n", "interval", "columns", "method")}
    try:
        res = build_chart(df, spec)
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
    "group_aggregate": (op_group_aggregate, "Compare groups. params: {group_by: column or list of up to 3, target?, agg?, quantile?, metrics?: [{target?, agg, quantile?}], top_n?, percent_contribution?: boolean}."),
    "aggregate": (op_aggregate, "Ungrouped metrics. params: {metrics: [{target?, agg: count_rows|count_valid|count_missing|count_distinct|sum|mean|median|min|max|std|quantile, quantile?: 0..1}]}"),
    "rank": (op_rank, "Rank records by a numeric metric with ties. params: {column, columns?: [identifying columns], order?: top|bottom, top_n?}"),
    "outliers": (op_outliers, "Screen quantitative values with Tukey fences. params: {column, top_n?}"),
    "correlation": (op_correlation, "Strongest pairwise correlations among numeric columns. params: {columns?, method: pearson|spearman}"),
    "missingness": (op_missingness, "Columns with the most missing values. params: {top_n?}"),
    "crosstab": (op_crosstab, "Count table of two categorical columns (≤ 20 categories each). params: {row, col}"),
    "chart": (op_chart, "Draw a chart. params: {chart_type: histogram|bar|line|scatter|box|heatmap, x?, y?, color?, agg?, bins?, top_n?, interval?, columns?, method?}"),
}

_PARAMS = {
    "lookup_rows": {"columns", "sort_by", "sort_desc", "limit", "offset", "entity_column", "entity", "match"}, "overview": set(),
    "compare_entity": {"columns", "entity_column", "entity", "match", "target_filters", "complete_cases", "top_quartile_of", "visualize", "include_target"},
    "describe_column": {"column"}, "value_counts": {"column", "top_n"},
    "group_aggregate": {"group_by", "target", "agg", "top_n", "metrics", "quantile", "percent_contribution"},
    "aggregate": {"target", "agg", "metrics", "quantile"}, "rank": {"column", "columns", "order", "top_n"},
    "outliers": {"column", "top_n"},
    "correlation": {"columns", "method"},
    "missingness": {"top_n"}, "crosstab": {"row", "col"},
    "chart": {"chart_type", "x", "y", "color", "agg", "bins", "top_n", "interval", "columns", "method"},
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
    for key in ("include_structural", "visualize", "percent_contribution", "include_target"):
        if key in params and type(params[key]) is not bool:
            raise OpError(f"{key} must be true or false.")
    source = df if name == "lookup_rows" else analysis_view(df, include_structural=params.get("include_structural", False))
    selected = filter_rows(source, params.get("filters", []), params.get("filter_mode", "all"))
    ov = build_overview(selected) if (len(selected) != total_rows or params.get("filters")) and name in ("overview", "missingness") else overview
    out = (op_compare_entity(selected, ov, params, target_df=source) if name == "compare_entity"
           else OPERATIONS[name][0](selected, ov, params))
    returned = len(out.get("table", {}).get("rows", []))
    total_results = out.get("total_results", returned)
    truncated = returned < total_results
    matched = out.get("resolution", {}).get("matched_rows", len(selected))
    out["evidence"] = {"rows_searched": total_rows, "rows_matched": matched, "search_complete": True,
                       "results_total": total_results, "results_returned": returned, "output_truncated": truncated}
    notes = out.setdefault("notes", [])
    if len(source) != total_rows:
        out["evidence"]["structural_rows_excluded"] = total_rows - len(source)
        notes.append(f"Excluded {total_rows - len(source):,} structural rows flagged during import. Review their original values in Rows.")
    if source.attrs.get("structure_applied") and source.attrs.get("derived_missing_cells"):
        notes.append("Cached row sums with missing inputs are treated as unavailable.")
    notes.append(f"Searched all {total_rows:,} uploaded rows. {len(selected):,} rows pass the supplied filters.")
    if truncated:
        notes.append(f"Showing {returned:,} of {total_results:,} results. Absence from this partial table does not mean absence from the dataset.")
    if name == "lookup_rows" and matched > 1:
        notes.append("Multiple records match. They are kept separate; use an identifier or additional filters to select a person uniquely.")
    if name == "lookup_rows" and not matched:
        notes.append("No records match these filters. Text equality ignores case and repeated spaces; try contains for a partial name or check spelling.")
    out.setdefault("kind", "analysis")
    out["operation"] = name
    out["params"] = clean(params or {})
    return out
