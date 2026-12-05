"""Global filters: one choice of rows shared by Rows, Visualise, Chat and reports.

The uploaded table is never changed. A session keeps the filters, the index of the rows that pass
them and the column profile of those rows; every view asks `scoped` for the table it should use.
"""

from __future__ import annotations

import pandas as pd

from .filters import OpError, filter_rows, resolve_filters
from .ingest import analysis_view
from .profile import build_overview

_SYMBOLS = {"eq": "=", "ne": "≠", "gt": ">", "gte": "≥", "lt": "<", "lte": "≤", "in": "is one of",
            "contains": "contains", "starts_with": "starts with", "is_null": "is missing", "not_null": "is present"}


def describe(filters: list[dict], mode: str = "all") -> str:
    parts = []
    for f in filters:
        value = f.get("value")
        shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        parts.append(f"{f['column']} {_SYMBOLS.get(f['op'], f['op'])}" + ("" if f["op"] in ("is_null", "not_null") else f" {shown}"))
    return (" and " if mode == "all" else " or ").join(parts)


def narrow(view: pd.DataFrame, overview: dict, filters: list[dict] | None, mode: str = "all") -> tuple[pd.DataFrame, list, list[str]]:
    """The rows of an analysis view that pass the filters, the filters as applied, and any substitutions made."""
    if not filters:
        return view, [], []
    applied, notes = resolve_filters(view, overview, filters)
    return filter_rows(view, applied, mode), applied, notes


def _pinned(df: pd.DataFrame, overview: dict, extra: dict) -> pd.DataFrame:
    """Keep column roles as profiled on the whole file: a filtered subset must not retype columns."""
    df.attrs = {**df.attrs, **extra, "roles": {c["name"]: c["kind"] for c in overview["column_info"]}}
    return df


def build(df: pd.DataFrame, overview: dict, filters: list[dict], mode: str = "all") -> dict | None:
    if not filters:
        return None
    view = analysis_view(df)
    kept, applied, notes = narrow(view, overview, filters, mode)
    if not len(kept):
        raise OpError("No rows match these filters, so they were not applied.")
    rows = _pinned(df.loc[kept.index], overview, {})
    return {"filters": applied, "mode": mode, "description": describe(applied, mode), "rows": len(kept),
            "total_rows": len(view), "notes": notes, "index": kept.index, "overview": build_overview(analysis_view(rows))}


def public(scope: dict | None) -> dict | None:
    return None if scope is None else {k: scope[k] for k in ("filters", "mode", "description", "rows", "total_rows", "notes")}


def scoped(df: pd.DataFrame, overview: dict, scope: dict | None) -> tuple[pd.DataFrame, dict]:
    """The table and profile every view should use under the session's global filters.

    The profile also carries the whole table (never sent anywhere): typed names and values are read
    against it, so that filtering a label out cannot turn it into a different one.
    """
    if scope is None:
        return df, overview
    return _pinned(df.loc[scope["index"]], overview, {"scope": scope["description"]}), {**scope["overview"], "whole": df}


def stamp(result: dict, scope: dict | None) -> dict:
    """Record on a result which global filters it was computed under."""
    if scope is not None:
        result["scope"] = {k: scope[k] for k in ("description", "rows", "total_rows")}
        result.setdefault("notes", []).append(
            f"Global filters: {scope['description']} ({scope['rows']:,} of {scope['total_rows']:,} rows).")
    return result
