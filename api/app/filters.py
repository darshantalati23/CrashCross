"""Validated row filters and entity search, shared by chat, charts, row search and reports.

Filters always scan the complete table, never a preview or a top-N result.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

from .entities import APPLY_CATEGORY, APPLY_NAME, match_entity, normalized as _text, resolution, suggest

MAX_FILTERS = 10
SEARCH_MODES = ("smart", "eq", "contains", "starts_with")  # "smart" is the interface's "Matches"
_PERSON_COLUMN = re.compile(r"(?<![a-z])(name|student|employee|patient|person|member|author|player)s?(?![a-z])", re.I)


class OpError(ValueError):
    pass


class NeedsChoice(OpError):
    """A filter value could mean other labels. The user decides; nothing is guessed."""

    def __init__(self, key: str, index: int, column: str, value: str, candidates: list, op: str = "eq"):
        message = {
            "ne": f'No {column} value is “{value}”. Which value did you mean to exclude?',
            "contains": f'No {column} contains “{value}”. Did you mean one of these values?',
            "starts_with": f'No {column} starts with “{value}”. Did you mean one of these values?',
        }.get(op, f'Which {column} do you mean by “{value}”?')
        super().__init__(message)
        self.key, self.index, self.column, self.value, self.candidates, self.op = key, index, column, value, candidates, op

    def replace(self, filters: list[dict], label) -> list[dict]:
        """The filters with the chosen label in place. A partial-text condition becomes "is that label"."""
        changed = [dict(f) for f in filters]
        chosen = changed[self.index]
        if chosen["op"] == "in":  # other listed values may still need reading, so the list is not yet final
            chosen["value"] = [label if v == self.value else v for v in chosen["value"]]
        else:
            chosen.update(op=self.op if self.op in ("eq", "ne") else "eq", value=label, exact=True)
        return changed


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
    """Whether labels in this column may be read approximately. Identifiers, numbers, dates and
    booleans never are, nor text that is really a code: mostly without letters, or an address."""
    series = df[column]
    if (column in ov.get("kinds", {}).get("identifier", []) or pd.api.types.is_numeric_dtype(series)
            or pd.api.types.is_datetime64_any_dtype(series) or pd.api.types.is_bool_dtype(series)):
        return False
    sample = series.dropna().head(200).astype(str)
    return not len(sample) or bool((sample.str.contains(r"[^\W\d_]") & ~sample.str.contains("@", regex=False)).mean() >= 0.1)


def _whole(df: pd.DataFrame, ov: dict, column: str) -> pd.Series:
    """The column across the whole upload (scope.scoped provides it under global filters). A label the
    filters leave out is still itself, so it is never respelled into one that remains."""
    table = ov.get("whole")
    return df[column] if table is None else table[column]


def search_entity(df: pd.DataFrame, ov: dict, column: str, value: str, mode: str = "smart",
                  discovering: bool = False) -> tuple[pd.DataFrame, dict]:
    """Rows for a typed value, and how it was read.

    "smart" prefers equality and then resolves the value as an entity. The other modes are literal:
    when one finds nothing, likely labels are offered beside the empty result, never mixed into it.
    `discovering` is for a search that only lists rows (see entities.match_entity).
    """
    column = _col(df, column)
    if not isinstance(value, str) or not value.strip() or len(value) > 500 or mode not in SEARCH_MODES:
        raise OpError("Search needs a non-empty value and a valid search mode.")
    approximate = _approximate(df, ov, column)
    if mode == "smart" and approximate:
        hits, found = match_entity(df[column], value, apply_at=_apply_at(ov, column), discovering=discovering)
        if found["method"] != "exact" and "whole" in ov:
            everywhere = match_entity(ov["whole"][column], value, apply_at=_apply_at(ov, column), discovering=discovering)[1]
            # The typed words name something the global filters leave out: do not answer with another label.
            if everywhere["method"] == "exact" or found["method"] == "fuzzy_corrected" and everywhere.get("value") != found.get("value"):
                return df.iloc[0:0], resolution(value, "unmatched", "filtered_out", 0, [])
        return df.loc[hits], found
    applied = "eq" if mode == "smart" else mode
    rows = filter_rows(df, [{"column": column, "op": applied, "value": value}])
    offered = (suggest(df[column], value, prefix=applied == "starts_with")
               if not len(rows) and approximate and applied in ("contains", "starts_with") else [])
    status = "matched" if len(rows) else "suggestions" if offered else "unmatched"
    return rows, resolution(value, status, applied, len(rows), offered or rows[column].drop_duplicates().head(4).tolist())


def resolve_filters(df: pd.DataFrame, ov: dict, filters: Any, key: str = "filters") -> tuple[Any, list[str]]:
    """The filters to apply, with notes disclosing every substitution.

    Only "is" and "is one of" are ever substituted without asking, and only for one clear label. The
    substituted filter is then marked exact, so that computing it again (under other global filters,
    say) never reads the original spelling differently. "Is not", "contains" and "starts with" are
    never changed silently, since a wrong guess would quietly alter the population: a likely
    intended label raises NeedsChoice. A filter carrying "exact": true is left alone.
    """
    if not isinstance(filters, list):
        return filters, []
    resolved, notes = [], []
    for index, f in enumerate(filters):
        if (not isinstance(f, dict) or f.get("op") not in ("eq", "in", "ne", "contains", "starts_with") or f.get("exact")
                or not isinstance(f.get("column"), str) or f["column"] not in df.columns or not _approximate(df, ov, f["column"])):
            resolved.append(f)  # filter_rows reports anything malformed
            continue
        column, op = f["column"], f["op"]
        values = f.get("value") if op == "in" else [f.get("value")]
        if not isinstance(values, list) or len(values) > 100 or any(
                not isinstance(v, str) or not v.strip() or len(v) > 500 for v in values):
            resolved.append(f)  # filter_rows validates it
            continue
        whole = _whole(df, ov, column)
        if op in ("contains", "starts_with"):
            if not _condition(whole, column, op, values[0]).any() and (
                    offered := suggest(whole, values[0], prefix=op == "starts_with")):
                raise NeedsChoice(key, index, column, values[0], offered, op)
            resolved.append(f)
            continue
        known = set(_text(pd.Series(whole.dropna().unique(), dtype=object)))
        replaced, substituted = [], False
        for value in values:
            if _text(pd.Series([value])).iloc[0] in known:
                replaced.append(value)
                continue
            _, found = match_entity(whole, value, apply_at=_apply_at(ov, column))
            # Words found somewhere inside a long description are a search result, not a name for it.
            if found["status"] == "unmatched" or found["method"].startswith("text_"):
                if op == "ne":
                    notes.append(f'No {column} value equals “{value}”, so "is not" excludes nothing.')
                replaced.append(value)
            elif op == "ne" or found["status"] != "matched":
                raise NeedsChoice(key, index, column, value, found["candidates"], op)
            else:
                replaced.append(found["value"])
                substituted = True
                notes.append(f'Matched “{value}” to the {column} value “{found["value"]}”.')
                if found["matched_rows"] > 1 and (_PERSON_COLUMN.search(column) or _info(ov, column).get("role") == "entity"):
                    notes.append(f"{found['matched_rows']:,} rows carry that label; they may be different records.")
        changed = {**f, "value": replaced if op == "in" else replaced[0]}
        resolved.append({**changed, "exact": True} if substituted else changed)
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
            if zone := getattr(s.dtype, "tz", None):  # a date without a zone means the column's own
                target = [v.tz_localize(zone) if v.tzinfo is None else v for v in target]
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
