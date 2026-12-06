"""Bounded recipes for the work that actually ran. Records never own a DataFrame."""

import json
from .plans import steps_of
from .util import clean

MAX_RECORDS = 100
MAX_BYTES = 256_000
_COLUMN_SETTINGS = ("roles", "role_overrides", "documented_roles", "date_formats")


def version(s) -> str:
    return f"{s.data_version}.{s.schema_version}"


def snapshot(s) -> dict:
    source = s.cleaning.source if s.cleaning else s.df
    return clean({
        "source_settings": {key: source.attrs[key] for key in _COLUMN_SETTINGS if key in source.attrs},
        "working_settings": {key: s.df.attrs[key] for key in _COLUMN_SETTINGS if key in s.df.attrs},
        "batches": [item["steps"] for item in s.cleaning.history] if s.cleaning else [],
    })


def record(s, entry: dict, *, scope: dict | None) -> None:
    """Keep descriptions and shared versions together, dropping the oldest entries to fit."""
    key = version(s)
    if key not in s.workflow_versions:
        state = snapshot(s)
        s.workflow_versions[key] = (state, len(json.dumps(state).encode()))
    item = clean({**entry, "version": key, "scope": scope_of(scope)})
    size = len(json.dumps(item).encode())
    s.workflow.append((item, size))
    while s.workflow:
        referenced = {item["version"] for item, _ in s.workflow}
        for old in set(s.workflow_versions) - referenced:
            del s.workflow_versions[old]
        total = sum(n for _, n in s.workflow) + sum(n for _, n in s.workflow_versions.values())
        if len(s.workflow) <= MAX_RECORDS and total <= MAX_BYTES:
            s.workflow_bytes = total
            break
        s.workflow.pop(0)
        s.workflow_omitted += 1
    if not s.workflow:
        s.workflow_versions.clear()
        s.workflow_bytes = 0


def scope_of(scope: dict | None) -> dict | None:
    return {k: scope[k] for k in ("filters", "mode", "rows", "total_rows")} if scope else None


def analysis(s, result: dict) -> None:
    if result["kind"] == "chat":
        steps = steps_of(result["plan"])
        evidence = [item.get("evidence") for item in [result["result"], *result.get("more_results", [])]]
        record(s, {"kind": "chat", "steps": steps, "populations": evidence}, scope=s.scope)
    else:
        record(s, {"kind": "chart", "spec": result["spec"], "rows_total": result["rows_total"], "rows_used": result["rows_used"]},
               scope=s.scope if result.get("global_filters") else None)
