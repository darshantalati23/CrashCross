"""A session's working dataset: the imported table, the confirmed changes, and the way back.

The import is never modified. The working data is the import's analysis view with the confirmed
batches of steps applied in order, so Undo replays all but the last batch from the import. Only
the import and the current working data are ever held, never a copy for each step.

`prepare` computes a change and describes it without touching the session. `commit` swaps in a
finished table together with everything that depends on it; it does not await, so a request can
never see half a change.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

from .entities import normalized
from .filters import NeedsChoice, OpError, _approximate, resolve_filters
from .ingest import analysis_view
from .memory import Memory
from .profile import build_overview, column_kind
from .reading import Schema
from .scope import build as build_scope
from .transforms import Effect, TransformError, check_steps, run
from .util import clean

MAX_HISTORY = 25      # confirmed batches that can be undone
MAX_PREVIEWS = 5      # previews waiting to be applied or cancelled
EXAMPLES = 6
MAX_REMOVED_SHARE = 0.5  # removing more of the rows than this must be acknowledged
# Keys of a saved plan, chart or filter whose text values are column names.
_COLUMN_KEYS = {"column", "columns", "group_by", "target", "x", "y", "color", "entity_column", "row", "col", "sort_by",
                "complete_cases", "top_quartile_of", "order_by"}


class Stale(RuntimeError):
    """The data or its settings changed after the preview the request refers to."""


@dataclass
class Cleaning:
    source: pd.DataFrame        # the imported table, exactly as the session was created with
    original: dict              # its summary, for comparison with the working data
    history: list[dict] = field(default_factory=list)  # confirmed batches, oldest first
    undone: list[dict] = field(default_factory=list)   # batches that Redo would apply again, next one last


def base_frame(df: pd.DataFrame) -> pd.DataFrame:
    """The table cleaning starts from: structural rows left out and chosen date formats read."""
    view = analysis_view(df).copy(deep=False)
    view.attrs = {"roles": dict(df.attrs.get("roles", {})), "role_overrides": dict(df.attrs.get("role_overrides", {})),
                  "documented_roles": dict(df.attrs.get("documented_roles", {})), "source_is_table": df.attrs.get("source_is_table", False),
                  "excluded_rows": [], "derived_missing_cells": [], "date_formats": {}}
    return view


def working(s) -> pd.DataFrame:
    """The whole working table as cleaning sees it. Global filters never limit a change."""
    return base_frame(s.df) if s.cleaning is None or not s.cleaning.history else analysis_view(s.df)


def summary(df: pd.DataFrame) -> dict:
    return {"rows": len(df), "columns": len(df.columns), "missing_cells": int(df.isna().sum().sum()),
            "duplicate_rows": int(df.duplicated().sum())}


# ---- previews --------------------------------------------------------------------------------------
def settle_filters(view: pd.DataFrame, overview: dict, steps: list[dict]) -> list[dict]:
    """Make the conditions of row-removing steps literal.

    A change to the data is never built on a label that had to be interpreted: anything but the
    same label (ignoring case and spacing) is put to the user as a choice. Stored steps carry
    `exact`, so replaying them can never read a value differently.
    """
    settled = []
    for number, item in enumerate(check_steps(steps)):
        if item["operation"] != "filter_rows" or not isinstance(item["params"].get("filters"), list):
            settled.append(item)
            continue
        try:
            filters = _literal(view, overview, item["params"]["filters"])
        except NeedsChoice as asked:
            asked.step = number  # which step of the batch the choice belongs to
            raise
        except OpError as e:
            raise TransformError(str(e)) from None
        settled.append({"operation": item["operation"], "params": {**item["params"], "filters": filters}})
    return settled


def _literal(view: pd.DataFrame, overview: dict, filters: list[dict]) -> list[dict]:
    resolved, _ = resolve_filters(view, overview, filters)
    literal = []
    for index, (asked, found) in enumerate(zip(filters, resolved)):
        if (not isinstance(asked, dict) or asked.get("op") not in ("eq", "ne", "in") or not isinstance(asked.get("column"), str)
                or asked["column"] not in view or not _approximate(view, overview, asked["column"])):
            literal.append(found)
            continue
        listed = asked["op"] == "in"
        typed_values = asked.get("value") if listed else [asked.get("value")]
        read_values = found.get("value") if listed else [found.get("value")]
        if not isinstance(typed_values, list):
            literal.append(found)  # filter_rows reports the malformed condition
            continue
        known = set(normalized(pd.Series(view[asked["column"]].dropna().unique(), dtype=object)))
        for typed, read in zip(typed_values, read_values):
            if normalized(pd.Series([typed], dtype=object)).iloc[0] in known:
                continue
            if str(typed) != str(read):
                raise NeedsChoice("filters", index, asked["column"], typed, [read], asked["op"])
            raise TransformError(f"No {asked['column']} value is “{typed}”, so no change was prepared.")
        literal.append({**found, "exact": True})
    return literal


def _context_columns(df: pd.DataFrame, overview: dict, affected: list[str]) -> list[str]:
    """The affected columns, with a name or identifier beside them so that a row can be recognised."""
    schema = Schema(df, overview)
    named = [c for c in [*schema.identifiers[:1], *schema.names[:1]] if c in df and c not in affected]
    chosen = [*named[:2], *[c for c in affected if c in df]]
    return (chosen or list(df.columns))[:8]


def _records(df: pd.DataFrame, rows: pd.Index, columns: list[str]) -> list[dict]:
    part = df.loc[rows, [c for c in columns if c in df]]
    return clean([{"record": int(i) + 2 if df.attrs.get("source_is_table") else int(i) + 1, **row}
                  for i, row in zip(part.index, part.to_dict("records"))])


def _label_counts(before: pd.Series, after: pd.Series, changed: pd.Index) -> list[dict]:
    """How often each affected label occurs, before and after."""
    old = before.loc[changed].astype("string").unique()[:12]
    new = after.loc[changed].astype("string").unique()[:12]
    names = list(dict.fromkeys([*(v for v in old if not pd.isna(v)), *(v for v in new if not pd.isna(v))]))
    first, second = before.astype("string").value_counts(), after.astype("string").value_counts()
    return [{"label": str(v), "before": int(first.get(v, 0)), "after": int(second.get(v, 0))} for v in names]


def _examples(before: pd.DataFrame, after: pd.DataFrame, overview: dict, effect: Effect) -> dict:
    """A few rows showing what the step does: the ones it removes, or old and new values side by side."""
    out: dict = {}
    if len(effect.removed):
        columns = _context_columns(before, overview, effect.columns) if effect.columns else list(before.columns)[:8]
        rows = effect.removed[:EXAMPLES]
        out["removed"] = {"columns": ["record", *columns], "rows": _records(before, rows, columns), "total": len(effect.removed)}
    elif len(effect.changed) or effect.added:
        rows = effect.changed[:EXAMPLES]
        old = _context_columns(before, overview, [c for c in effect.columns if c not in effect.added])
        new = _context_columns(after, overview, effect.columns)
        out["changed"] = {"total": len(effect.changed),
                          "before": {"columns": ["record", *old], "rows": _records(before, rows, old)},
                          "after": {"columns": ["record", *new], "rows": _records(after, rows, new)}}
    if effect.labels and len(effect.changed):
        out["labels"] = {"column": effect.labels, "counts": _label_counts(before[effect.labels], after[effect.labels], effect.changed)}
    return out


def prepare(view: pd.DataFrame, overview: dict, steps: list[dict]) -> dict:
    """What a batch of steps would do. Nothing is changed and the new table is discarded."""
    steps = settle_filters(view, overview, steps)
    current, described, risks = view, [], []
    for number, item in enumerate(steps, 1):
        try:
            changed, (effect,) = run(current, [item])
        except TransformError as e:
            raise TransformError(f"Step {number}: {e}" if len(steps) > 1 else str(e)) from None
        described.append({**item, "title": effect.title, "columns": effect.columns, "rows_removed": len(effect.removed),
                          "values_changed": effect.values_changed, "columns_added": effect.added, "columns_removed": effect.dropped,
                          "renamed": effect.renamed, "notes": effect.notes, **_examples(current, changed, overview, effect)})
        risks += effect.risks
        current = changed
    removed = len(view) - len(current)
    if removed > MAX_REMOVED_SHARE * len(view):
        risks.append(f"This removes {removed:,} of {len(view):,} rows, more than half the data.")
    return {"steps": described, "settled": steps, "before": summary(view), "after": summary(current), "risks": list(dict.fromkeys(risks))}


def remember_preview(s, prepared: dict) -> dict:
    """Keep what a preview would apply, tied to the data and settings it was computed on."""
    token = secrets.token_urlsafe(12)
    s.previews[token] = {"data_version": s.data_version, "schema_version": s.schema_version,
                         "steps": prepared.pop("settled"), "risks": prepared["risks"]}
    while len(s.previews) > MAX_PREVIEWS:
        del s.previews[next(iter(s.previews))]
    return clean({"preview_id": token, "data_version": s.data_version, **prepared})


def pending(s, token: str) -> dict:
    found = s.previews.get(token)
    if not found or (found["data_version"], found["schema_version"]) != (s.data_version, s.schema_version):
        raise Stale("The data or its settings changed after this preview, so it was not applied. Preview the change again.")
    return found


# ---- applying, undoing and redoing -------------------------------------------------------------------
def _renames(effects: list[Effect]) -> dict[str, str]:
    """{name before the batch: name after it}"""
    mapping: dict[str, str] = {}
    for effect in effects:
        for old, new in effect.renamed.items():
            first = next((k for k, v in mapping.items() if v == old), old)
            mapping[first] = new
    return mapping


def batch(effects: list[Effect], steps: list[dict], before: pd.DataFrame, after: pd.DataFrame) -> dict:
    """One entry of the history. The parameters kept are all that replaying the change needs; the role
    settings it removed (by converting or dropping their column) are kept so that Undo can bring them back."""
    renamed, kept = _renames(effects), after.attrs.get("role_overrides", {})
    lost = {c: r for c, r in before.attrs.get("role_overrides", {}).items() if renamed.get(c, c) not in kept}
    return {"id": secrets.token_hex(6), "at": datetime.now(timezone.utc).isoformat(), "steps": steps,
            "titles": [e.title for e in effects], "renamed": renamed, "lost_roles": lost,
            "rows_removed": sum(len(e.removed) for e in effects), "values_changed": sum(e.values_changed for e in effects),
            "touched": [c for e in effects if e.values_changed and not e.added for c in e.columns],
            "effects": [{"renamed": e.renamed, "touched": e.columns if e.values_changed and not e.added else []} for e in effects]}


def replay(source: pd.DataFrame, history: list[dict]) -> pd.DataFrame:
    """The working table after the given batches, rebuilt from the import."""
    table = base_frame(source)
    for item in history:
        table, _ = run(table, item["steps"], guard=False)
    return table


def overlay(table: pd.DataFrame, overrides: dict[str, str]) -> tuple[pd.DataFrame, list[str]]:
    """Apply the roles the user chose to a rebuilt table. Settings that no longer fit are dropped and named."""
    values = analysis_view(table)  # an import may still hold structural rows that make a column look like text
    fitting, lost = {}, []
    for column, role in overrides.items():
        if column not in table:
            continue
        s = values[column]
        valid = {"numeric": pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s),
                 "datetime": pd.api.types.is_datetime64_any_dtype(s), "boolean": pd.api.types.is_bool_dtype(s)}.get(role, True)
        if valid:
            fitting[column] = role
        else:
            lost.append(column)
    attrs = {key: dict(value) if isinstance(value, dict) else value for key, value in table.attrs.items()}
    roles, before = attrs.get("roles", {}), attrs.get("role_overrides", {})
    for column in set(before) - set(fitting):  # a setting that was withdrawn goes back to what the values suggest
        if column in table:
            roles[column] = attrs.get("documented_roles", {}).get(column) or column_kind(values[column], len(values))
    roles.update({c: "categorical" if r == "entity" else r for c, r in fitting.items()})
    result = table.copy(deep=False)
    result.attrs = {**attrs, "roles": roles, "role_overrides": fitting}
    return result, lost


def rebuild(source: pd.DataFrame, history: list[dict], overrides: dict[str, str]) -> tuple[pd.DataFrame, dict, list[str]]:
    """(table, profile, role settings that were lost) for a history, with the user's current roles."""
    if history:
        table, lost = overlay(replay(source, history), overrides)
        return table, build_overview(table), lost
    if overrides == source.attrs.get("role_overrides", {}):
        return source, build_overview(analysis_view(source)), []
    table, lost = overlay(source, overrides)
    return table, build_overview(analysis_view(table)), lost


def renamed_columns(value, mapping: dict[str, str], key: str = ""):
    """A saved plan, chart specification or filter list with renamed columns brought up to date."""
    if isinstance(value, dict):
        return {k: renamed_columns(v, mapping, k) for k, v in value.items()}
    if isinstance(value, list):
        return [renamed_columns(v, mapping, key) for v in value]
    return mapping.get(value, value) if isinstance(value, str) and key in _COLUMN_KEYS else value


def commit(s, table: pd.DataFrame, overview: dict, mapping: dict[str, str]) -> list[str]:
    """Make `table` the session's working data and bring everything that depended on the old data into line.

    Returns what the user should be told. Conversation context, the cached report and the cached
    search are dropped: they speak of rows and values that may no longer exist. Saved results stay,
    marked outdated, with renamed columns carried over so that they can be recomputed.
    """
    warnings = []
    if s.cleaning:
        table.attrs["cleaned"] = bool(s.cleaning.history)  # answers then speak of working rows, not uploaded ones
    s.df, s.overview = table, overview
    s.data_version += 1
    s.previews.clear()
    s.memory, s.report, s.last_search = Memory(), None, None
    for record in s.results:
        for name in ("plan", "template", "spec"):
            if record.get(name) and mapping:
                record[name] = renamed_columns(record[name], mapping)
    if scope := s.scope:
        filters = [{**f, **({"exact": True} if isinstance(f.get("value"), (str, list)) else {})}
                   for f in renamed_columns(scope["filters"], mapping)]
        try:
            s.scope = build_scope(table, overview, filters, scope["mode"])
        except OpError as e:
            s.scope = None
            warnings.append(f"The global filters ({scope['description']}) were cleared: {e}")
    return warnings


# ---- what the interface and exports show -------------------------------------------------------------
def public(s) -> dict | None:
    """The state of cleaning: history, what Redo would do and how the data differ from the import."""
    c = s.cleaning
    if c is None:
        return None
    original = list(c.source.columns)
    names = {name: name for name in original}  # original name -> current name
    touched: set[str] = set()
    for item in c.history:
        for effect in item["effects"]:
            for old, new in effect["renamed"].items():
                names = {k: new if v == old else v for k, v in names.items()}
                touched = {new if t == old else t for t in touched}
            touched.update(effect["touched"])
    current = list(s.df.columns)
    kept = {v for v in names.values() if v in current}
    return {"history": [{key: item[key] for key in ("id", "at", "titles", "rows_removed", "values_changed")} for item in c.history],
            "redo": c.undone[-1]["titles"] if c.undone else [], "limit": MAX_HISTORY,
            "batches": [item["steps"] for item in c.history],  # saved copies replay these on the same file
            "original": c.original,
            "current": {"rows": s.overview["rows"], "columns": s.overview["columns"], "missing_cells": s.overview["missing_cells"],
                        "duplicate_rows": s.overview["duplicate_rows"]},
            "columns_added": [v for v in current if v not in kept],
            "columns_removed": [k for k, v in names.items() if v not in current],
            "columns_renamed": {k: v for k, v in names.items() if k != v and v in current},
            "columns_changed": [v for v in current if v in touched and v in kept]}


def preparation(s) -> list[str]:
    """The confirmed changes in order, for reports and exports."""
    return [title for item in s.cleaning.history for title in item["titles"]] if s.cleaning else []
