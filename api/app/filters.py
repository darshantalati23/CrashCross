"""Validated row filters and entity search, shared by chat, charts, row search and reports.

Filters always scan the complete table, never a preview or a top-N result.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

from .entities import APPLY_CATEGORY, APPLY_NAME, match_entity, normalized as _text
from .util import clean

MAX_FILTERS = 10
_PERSON_COLUMN = re.compile(r"(?<![a-z])(name|student|employee|patient|person|member|author|player)s?(?![a-z])", re.I)


class OpError(ValueError):
    pass


class NeedsChoice(OpError):
    """A filter value could mean several labels. The user decides; nothing is guessed."""

    def __init__(self, key: str, index: int, column: str, value: str, candidates: list):
        super().__init__(f'Which value of "{column}" did you mean by "{value}"?')
        self.key, self.index, self.column, self.value, self.candidates = key, index, column, value, candidates


def _col(df: pd.DataFrame, name: Any) -> str:
    if not isinstance(name, str) or name not in df.columns:
        raise OpError(f'Column "{name}" does not exist in this dataset.')
    return name


def _info(ov: dict, column: str) -> dict:
    return next((c for c in ov.get("column_info", []) if c["name"] == column), {})


def _apply_at(ov: dict, column: str) -> float:
    """People's names need near-certainty before correction; a short category list needs less."""
    few = _info(ov, column).get("unique", 0) <= 30
    return APPLY_CATEGORY if few and not _PERSON_COLUMN.search(column) else APPLY_NAME


def _approximate(df: pd.DataFrame, ov: dict, column: str) -> bool:
    """Identifiers, numbers, dates and booleans are always matched exactly."""
    series = df[column]
    return not (column in ov.get("kinds", {}).get("identifier", []) or pd.api.types.is_numeric_dtype(series)
                or pd.api.types.is_datetime64_any_dtype(series) or pd.api.types.is_bool_dtype(series))


def search_entity(df: pd.DataFrame, ov: dict, column: str, value: str, mode: str = "smart") -> tuple[pd.DataFrame, dict]:
    column = _col(df, column)
    if not isinstance(value, str) or not value.strip() or len(value) > 500 or mode not in ("smart", "eq", "contains", "starts_with"):
        raise OpError("Search needs a non-empty value and a valid search mode.")
    if mode != "smart" or not _approximate(df, ov, column):
        applied = "eq" if mode == "smart" else mode
        rows = filter_rows(df, [{"column": column, "op": applied, "value": value}])
        return rows, clean({"status": "matched" if len(rows) else "unmatched", "method": applied,
                            "matched_rows": len(rows), "candidates": rows[column].drop_duplicates().head(4).tolist()})
    hits, resolution = match_entity(df[column], value, apply_at=_apply_at(ov, column))
    return df.loc[hits], resolution


def resolve_filters(df: pd.DataFrame, ov: dict, filters: Any, key: str = "filters") -> tuple[Any, list[str]]:
    """Replace equality values that match nothing with the label they evidently mean.

    Returns the filters to apply and notes disclosing every substitution. A filter carrying
    "exact": true is left alone. Several plausible labels raise NeedsChoice.
    """
    if not isinstance(filters, list):
        return filters, []
    resolved, notes = [], []
    for index, f in enumerate(filters):
        if (not isinstance(f, dict) or f.get("op") not in ("eq", "in") or f.get("exact")
                or f.get("column") not in df.columns or not _approximate(df, ov, f["column"])):
            resolved.append(f)
            continue
        column, values = f["column"], f.get("value") if f["op"] == "in" else [f.get("value")]
        if not isinstance(values, list) or len(values) > 100:
            resolved.append(f)
            continue
        known = set(_text(pd.Series(df[column].dropna().unique(), dtype=object)))
        replaced = []
        for value in values:
            if not isinstance(value, str) or not value.strip() or len(value) > 500 or _text(pd.Series([value])).iloc[0] in known:
                replaced.append(value)
                continue
            _, found = match_entity(df[column], value, apply_at=_apply_at(ov, column))
            if found["status"] in ("ambiguous", "suggestions"):
                raise NeedsChoice(key, index, column, value, found["candidates"])
            if found["status"] == "matched":
                replaced.append(found["candidates"][0])
                notes.append(f'Read "{value}" as the {column} value "{found["candidates"][0]}".')
            else:
                replaced.append(value)
        resolved.append({**f, "value": replaced if f["op"] == "in" else replaced[0]})
    return resolved, notes


def filter_rows(df: pd.DataFrame, filters: Any, mode: str = "all") -> pd.DataFrame:
    if not isinstance(filters, list) or len(filters) > MAX_FILTERS or mode not in ("all", "any"):
        raise OpError(f"Use up to {MAX_FILTERS} filters with filter_mode 'all' or 'any'.")
    if not filters:
        return df
    mask = pd.Series(mode == "all", index=df.index)
    for f in filters:
        if not isinstance(f, dict) or set(f) - {"column", "op", "value", "exact"}:
            raise OpError("Each filter needs column, op and value (except is_null/not_null).")
        hit = _condition(df[_col(df, f.get("column"))], f.get("column"), f.get("op"), f.get("value")).fillna(False)
        mask = mask & hit if mode == "all" else mask | hit
    return df.loc[mask]


def _condition(s: pd.Series, column: str, op: Any, value: Any) -> pd.Series:
    """Boolean mask for one filter, comparing in the column's own type."""
    if op in ("is_null", "not_null"):
        return s.isna() if op == "is_null" else s.notna()
    values = value if op == "in" else [value]
    if not isinstance(values, list) or not 1 <= len(values) <= 100 or any(
        not isinstance(v, (str, int, float, bool)) or isinstance(v, str) and len(v) > 500
        or isinstance(v, float) and not math.isfinite(v) for v in values
    ):
        raise OpError("Filter values must be text, numbers or booleans; use is_null for missing values.")
    if op in ("contains", "starts_with"):
        if not isinstance(value, str) or not value.strip():
            raise OpError("Text search needs a non-empty value.")
        target, text = _text(pd.Series([value])).iloc[0], _text(s)
        return text.str.contains(target, regex=False, na=False) if op == "contains" else text.str.startswith(target, na=False)
    if op not in ("eq", "ne", "in", "gt", "gte", "lt", "lte"):
        raise OpError(f"Unknown filter operator '{op}'.")
    if pd.api.types.is_bool_dtype(s):
        values = [v.strip().casefold() == "true" if isinstance(v, str) and v.strip().casefold() in ("true", "false") else v for v in values]
        if any(not isinstance(v, bool) for v in values) or op not in ("eq", "ne", "in"):
            raise OpError("Boolean columns need true/false equality filters.")
        target, source = values, s
    elif pd.api.types.is_numeric_dtype(s):
        target, source = _numbers(values), s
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
        hit = source.isin(target) if op == "in" else getattr(source, {"gte": "ge", "lte": "le"}.get(op, op))(target[0])
    except (TypeError, ValueError):
        raise OpError(f'The filter value cannot be compared with "{column}".') from None
    return hit & s.notna()  # missing values never silently satisfy ne or a comparison


def _numbers(values: list) -> list:
    """Finite numbers, keeping integers exact: float coercion can match a neighbouring identifier."""
    try:
        if any(isinstance(v, bool) for v in values):
            raise ValueError
        parsed = [Decimal(str(v)) for v in values]
        if not all(v.is_finite() and (v.is_zero() or -323 <= v.adjusted() <= 308) for v in parsed):
            raise ValueError
        numbers = [int(v) if v == v.to_integral_value() else float(v) for v in parsed]
        if not all(not isinstance(v, float) or math.isfinite(v) for v in numbers):
            raise ValueError
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise OpError("Numeric filters need finite numbers.") from None
    return numbers
