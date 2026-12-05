"""Data cleaning: a small catalogue of structured changes to a table.

Each operation takes a table and validated parameters and returns a new table together with what
it did. Nothing here runs text as code, and the table passed in is never modified: a new frame is
built that shares the columns it leaves alone. `cleaning.py` decides which table a session
analyses and keeps the history; this module only knows how one change is made.

Column roles travel in `df.attrs` and follow renames, removals and conversions. Row labels are
never renumbered, so a record keeps its source row number through every change.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import bins as banding
from .entities import label_tokens
from .filters import MAX_FILTERS, OpError, filter_rows
from .ingest import DATE_FORMATS, MAX_COLUMN_NAME, MAX_SAFE_INTEGER, parse_dates
from .profile import column_kind
from .scope import describe

MAX_STEPS = 4            # confirmed together, as one entry of the history
MAX_REPLACEMENTS = 100
MAX_RECORDS = 500
MAX_TEXT = 500
_TRUE, _FALSE = {"true", "yes", "y", "t", "1"}, {"false", "no", "n", "f", "0"}
_THOUSANDS = re.compile(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?")
_LEADING_ZERO = r"[+-]?0\d+(?:\.\d+)?"
_UNIT = re.compile(r"\d\s*[a-zA-Zµ]{1,3}\b")
_SEPARATED_DATE = r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}.*"


class TransformError(ValueError):
    """A user-facing reason why a change cannot be made."""


@dataclass
class Effect:
    """What one step did, for its preview and the history."""
    title: str
    columns: list[str] = field(default_factory=list)          # columns it reads or changes, by their new names
    removed: pd.Index = field(default_factory=lambda: pd.Index([]))   # rows taken out
    changed: pd.Index = field(default_factory=lambda: pd.Index([]))   # rows holding a new value
    values_changed: int = 0
    added: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    renamed: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)            # each must be acknowledged before applying
    labels: str | None = None                                 # a column whose label counts are worth showing


def _col(df: pd.DataFrame, name) -> str:
    if not isinstance(name, str) or name not in df.columns:
        raise TransformError(f'Column "{name}" does not exist in this dataset.')
    return name


def _cols(df: pd.DataFrame, names, *, low: int = 1, high: int = 300) -> list[str]:
    if not isinstance(names, list) or not low <= len(names) <= high:
        raise TransformError(f"Choose {low} to {high} columns." if low != high else f"Choose exactly {low} column(s).")
    found = [_col(df, name) for name in names]
    if len(set(found)) != len(found):
        raise TransformError("Each column can be chosen once.")
    return found


def _role(df: pd.DataFrame, column: str) -> str | None:
    return df.attrs.get("roles", {}).get(column)


def _is_text(s: pd.Series) -> bool:
    return s.dtype == object or isinstance(s.dtype, pd.StringDtype)


def _is_number(s: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)


def _numeric(df: pd.DataFrame, column: str) -> pd.Series:
    if not _is_number(df[column]):
        raise TransformError(f"{column} is not a numeric column. Convert it to a number first.")
    return df[column]


def _finite(value, name: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise TransformError(f"{name} must be a finite number.")
    return value


def _choice(value, name: str, allowed: tuple) -> str:
    if value not in allowed:
        raise TransformError(f"{name} must be one of {', '.join(map(str, allowed))}.")
    return value


def _count(n: int, noun: str) -> str:
    return f"{n:,} {noun}{'' if n == 1 else 's'}"


def _shown(value) -> str:
    return f"{value:,.6g}" if isinstance(value, float) else str(value)


def _with(df: pd.DataFrame, columns: dict[str, pd.Series]) -> pd.DataFrame:
    """A copy with some columns replaced or added; the others share their data with `df`."""
    new = df.copy(deep=False)
    for name, values in columns.items():
        if name in new.columns:
            new[name] = values
        else:  # appended by concat: inserting into a wide, many-block table makes pandas warn on every change
            new = pd.concat([new, values.rename(name)], axis=1, copy=False)
    new.attrs = {key: dict(value) if isinstance(value, dict) else value for key, value in df.attrs.items()}
    return new


def _retype(df: pd.DataFrame, column: str) -> None:
    """A converted or new column takes the role its values now suggest; earlier settings no longer apply."""
    for key in ("role_overrides", "documented_roles"):
        if column in df.attrs.get(key, {}):
            del df.attrs[key][column]
    df.attrs.setdefault("roles", {})[column] = column_kind(df[column], len(df))


def _without(df: pd.DataFrame, rows: pd.Index) -> pd.DataFrame:
    new = df.drop(index=rows)
    new.attrs = _with(df, {}).attrs
    if not len(new):
        raise TransformError("This would remove every row, so it was not applied.")
    return new


def _set(df: pd.DataFrame, column: str, values: pd.Series, effect: Effect) -> pd.DataFrame:
    """Replace one column and record which rows now read differently."""
    before = df[column]
    same = (before.astype("object") == values.astype("object")) | (before.isna() & values.isna())
    effect.changed = df.index[~same.fillna(False).to_numpy(dtype=bool)]
    effect.values_changed = len(effect.changed)
    return _with(df, {column: values})


# ---- missing values -------------------------------------------------------------------------------
def drop_missing(df, p, guard):
    columns = _cols(df, p.get("columns"))
    how = _choice(p.get("how", "any"), "how", ("any", "all"))
    gaps = df[columns].isna()
    rows = df.index[(gaps.any(axis=1) if how == "any" else gaps.all(axis=1)).to_numpy()]
    if not len(rows):
        raise TransformError(f"No row is missing {how} of those values, so nothing would change.")
    which = ", ".join(columns)
    effect = Effect(f"Remove {_count(len(rows), 'row')} missing {'a value in ' if how == 'any' else 'every value of '}{which}",
                    columns, removed=rows)
    effect.notes.append("; ".join(f"{c}: {int(gaps[c].sum()):,} missing" for c in columns) + ".")
    return _without(df, rows), effect


def _constant(series: pd.Series, column: str, value):
    """A replacement value in the column's own type, and the column ready to hold it."""
    if value is None or isinstance(value, str) and not value.strip():
        raise TransformError("Give the value to fill in.")
    if pd.api.types.is_bool_dtype(series):
        word = str(value).strip().casefold()
        if word not in ("true", "false"):
            raise TransformError(f"{column} holds true/false values.")
        return series, word == "true"
    if _is_number(series):
        try:
            number = float(str(value).strip()) if isinstance(value, str) else float(_finite(value, "The value"))
        except ValueError:
            raise TransformError(f'{column} is numeric; "{value}" is not a number.') from None
        if not math.isfinite(number) or abs(number) > MAX_SAFE_INTEGER:
            raise TransformError("The value is too large to store exactly.")
        return _holding(series, number)
    if pd.api.types.is_datetime64_any_dtype(series):
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T][\d:.]+)?", value.strip()):
            raise TransformError(f"{column} holds dates; write the value as YYYY-MM-DD.")
        try:
            return series, pd.Timestamp(value.strip())
        except ValueError:
            raise TransformError(f'"{value}" is not a real date.') from None
    if not isinstance(value, (str, int, float, bool)) or len(str(value)) > MAX_TEXT:
        raise TransformError(f"A text value has at most {MAX_TEXT} characters.")
    return series, str(value)


def _holding(series: pd.Series, number: float):
    """A numeric column and value that fit together: whole-number columns turn decimal only when they must."""
    if pd.api.types.is_integer_dtype(series):
        if number.is_integer():
            return series, int(number)
        return series.astype("float64"), number
    return series, number


def fill_missing(df, p, guard):
    column = _col(df, p.get("column"))
    method = _choice(p.get("method"), "method", ("mean", "median", "mode", "constant", "ffill", "bfill"))
    series = df[column]
    gaps = series.isna()
    missing = int(gaps.sum())
    if not missing:
        raise TransformError(f"{column} has no missing values.")
    effect = Effect("", [column])
    if method in ("mean", "median"):
        if guard and _role(df, column) == "identifier":
            raise TransformError(f"{column} identifies records, so an average of it would invent identifiers.")
        _numeric(df, column)
        if missing == len(series):
            raise TransformError(f"Every value of {column} is missing, so there is no {method} to fill with.")
        value = float(getattr(series.dropna().astype("float64"), method)())
        target, value = _holding(series, value)
        filled = target.fillna(value)
        words = f"the {method} ({_shown(value)})"
    elif method == "mode":
        counts = series.value_counts(dropna=True)
        if counts.empty:
            raise TransformError(f"Every value of {column} is missing, so there is no most frequent value.")
        tied = counts[counts == counts.iloc[0]]
        if len(tied) > 1:
            listed = ", ".join(f"“{_shown(v)}”" for v in tied.index[:5])
            raise TransformError(f"{len(tied):,} values of {column} are equally frequent ({listed}"
                                 f"{', …' if len(tied) > 5 else ''}; {int(tied.iloc[0]):,} rows each). Fill with a chosen value instead.")
        value = tied.index[0]
        filled = series.fillna(value)
        words = f"the most frequent value (“{_shown(value)}”, {int(counts.iloc[0]):,} rows)"
    elif method == "constant":
        target, value = _constant(series, column, p.get("value"))
        if _is_text(series) and not (series == value).any():
            effect.notes.append(f"“{value}” is a new label in {column}.")
        filled = target.fillna(value)
        words = f"“{_shown(value)}”"
    else:
        order_by = p.get("order_by")
        order = df[_col(df, order_by)] if order_by else None
        if order is None or order_by == column or not (_is_number(order) or pd.api.types.is_datetime64_any_dtype(order)):
            raise TransformError("Forward and backward filling need a different date or numeric column that gives the row order.")
        ranked = order.dropna().sort_values(kind="stable").index
        carried = series.loc[ranked]
        carried = carried.ffill() if method == "ffill" else carried.bfill()
        filled = series.copy()
        filled.loc[ranked] = carried
        words = f"the {'previous' if method == 'ffill' else 'next'} value in {order_by} order"
        if order.duplicated().any():
            effect.notes.append(f"Rows sharing a {order_by} value keep their file order.")
        if order.isna().any():
            effect.notes.append(f"Rows without {order_by} are left unfilled.")
    left = int(filled.isna().sum())
    if left == missing:
        raise TransformError(f"No missing value of {column} has anything to be filled from.")
    if left:
        effect.notes.append(f"{_count(left, 'value')} stay{'s' if left == 1 else ''} missing.")
    if _is_number(series) and pd.api.types.is_integer_dtype(series) and not pd.api.types.is_integer_dtype(filled):
        effect.notes.append(f"{column} becomes a decimal column to hold the fill value.")
    effect.title = f"Fill {_count(missing - left, 'missing value')} of {column} with {words}"
    if method in ("mean", "median", "mode"):
        effect.notes.append("Filled values are estimates, not observations; they narrow the spread of the column.")
    return _set(df, column, filled, effect), effect


# ---- duplicates ------------------------------------------------------------------------------------
def drop_duplicates(df, p, guard):
    columns = _cols(df, p["columns"]) if p.get("columns") else list(df.columns)
    keep = _choice(p.get("keep", "first"), "keep", ("first", "last", "none"))
    marked = df.duplicated(subset=columns, keep=False if keep == "none" else keep)
    rows = df.index[marked.to_numpy()]
    if not len(rows):
        raise TransformError("No duplicate rows were found, so nothing would change.")
    members = df.duplicated(subset=columns, keep=False)
    groups = int(members.sum()) - int(df.duplicated(subset=columns).sum())
    every = len(columns) == len(df.columns)
    basis = "exact duplicate" if every else f"duplicate (by {', '.join(columns)})"
    kept = {"first": "keeping the first of each group", "last": "keeping the last of each group", "none": "removing whole groups"}[keep]
    effect = Effect(f"Remove {_count(len(rows), basis + ' row')}, {kept}", [] if every else columns, removed=rows)
    effect.notes.append(f"{_count(groups, 'group')} of repeated rows, {int(members.sum()):,} rows in all.")
    if not every and not any(_role(df, c) == "identifier" for c in columns):
        effect.risks.append(f"Rows that share {', '.join(columns)} are not necessarily the same record: people and items "
                            "can share a name.")
    return _without(df, rows), effect


# ---- text and categories ---------------------------------------------------------------------------
def standardise_text(df, p, guard):
    column = _col(df, p.get("column"))
    series = df[column]
    if not _is_text(series):
        raise TransformError(f"{column} is not a text column.")
    trim, collapse, case = p.get("trim", False), p.get("collapse_spaces", False), p.get("case")
    if type(trim) is not bool or type(collapse) is not bool:
        raise TransformError("trim and collapse_spaces are true or false.")
    if case is not None:
        _choice(case, "case", ("lower", "upper", "title"))
    if not (trim or collapse or case):
        raise TransformError("Choose at least one change: trimming, repeated spaces or letter case.")
    if guard and case and _role(df, column) == "identifier":
        raise TransformError(f"{column} identifies records, so its letter case is left as imported.")

    def tidy(value):
        if not isinstance(value, str):
            return value
        if collapse:
            value = re.sub(r"[^\S\r\n]{2,}", " ", value)
        if trim:
            value = value.strip()
        return getattr(value, case)() if case else value

    values = series.map(tidy, na_action="ignore")
    if trim:
        values = values.mask(values == "")  # a cell of spaces holds nothing
    words = [w for w, on in (("trim spaces", trim), ("collapse repeated spaces", collapse), (f"{case} case", case)) if on]
    effect = Effect("", [column], labels=column)
    new = _set(df, column, values, effect)
    if not effect.values_changed:
        raise TransformError(f"No value of {column} would change.")
    effect.title = f"Standardise {_count(effect.values_changed, 'value')} of {column}: {', '.join(words)}"
    before, after = series.nunique(), values.nunique()
    if after < before:
        effect.notes.append(f"{before:,} distinct values become {after:,}.")
    if case and series.dropna().astype(str).head(2000).str.contains(_UNIT).any():
        effect.risks.append(f"{column} appears to hold units; changing letter case can change their meaning (mg is not Mg).")
    return new, effect


def replace_values(df, p, guard):
    column = _col(df, p.get("column"))
    series = df[column]
    pairs = p.get("replacements")
    if (not isinstance(pairs, list) or not 1 <= len(pairs) <= MAX_REPLACEMENTS
            or any(not isinstance(item, dict) or set(item) != {"from", "to"} for item in pairs)):
        raise TransformError(f"Give 1 to {MAX_REPLACEMENTS} replacements, each with from and to.")
    if pd.api.types.is_datetime64_any_dtype(series) or pd.api.types.is_bool_dtype(series):
        raise TransformError(f"Values of {column} are changed by converting its type, not by replacing labels.")
    values, risks, listed = series.copy(), [], []
    matched_before = pd.Series(False, index=series.index)
    for item in pairs:
        old, new = item["from"], item["to"]
        if not isinstance(old, (str, int, float)) or isinstance(old, bool) or len(str(old)) > MAX_TEXT:
            raise TransformError("Each value to replace is text or a number.")
        if _is_number(series):
            try:
                old = float(old)
            except ValueError:
                raise TransformError(f'{column} is numeric; "{old}" is not a number.') from None
            hit = series.astype("float64") == old
        else:
            old = str(old)
            hit = series.astype("string") == old  # exact: matching is decided before a step is stored
        hit = hit.fillna(False).astype(bool) & ~matched_before
        if not hit.any():
            raise TransformError(f'{column} has no value “{item["from"]}” (it is matched exactly), so nothing was replaced.')
        if new is None:
            if pd.api.types.is_integer_dtype(values):  # a plain integer column would turn decimal to hold a gap
                values = values.astype("Int64")
            replacement = pd.NA if pd.api.types.is_integer_dtype(values) else np.nan
        elif _is_number(series):
            values, replacement = _constant(values, column, new)
        else:
            replacement = str(new)
            if not replacement.strip() or len(replacement) > MAX_TEXT:
                raise TransformError(f"A replacement is text of 1 to {MAX_TEXT} characters, or empty to mean missing.")
            if [w for w in label_tokens(old) if any(ch.isdigit() for ch in w)] != \
                    [w for w in label_tokens(replacement) if any(ch.isdigit() for ch in w)]:
                risks.append(f"“{old}” and “{replacement}” differ in a number or code.")
        values = values.mask(hit, replacement)
        matched_before |= hit
        listed.append(f"“{item['from']}” → {'missing' if new is None else f'“{new}”'}")
    effect = Effect("", [column], labels=column, risks=risks)
    new_df = _set(df, column, values, effect)
    if not effect.values_changed:
        raise TransformError("These replacements would change nothing.")
    effect.title = (f"Replace {_count(effect.values_changed, 'value')} of {column}: {'; '.join(listed[:4])}"
                    f"{f' and {len(listed) - 4} more' if len(listed) > 4 else ''}")
    return new_df, effect


# ---- types -------------------------------------------------------------------------------------------
def _as_number(series: pd.Series, effect: Effect) -> tuple[pd.Series, pd.Series]:
    """(numbers, which present values did not convert)"""
    if pd.api.types.is_bool_dtype(series):
        return series.astype("Int64"), pd.Series(False, index=series.index)
    if not _is_text(series):
        raise TransformError("Only text and true/false columns can be converted to numbers.")
    text = series.astype("string").str.strip()
    grouped = text.str.fullmatch(_THOUSANDS.pattern).fillna(False)
    plain = text.where(~grouped, text.str.replace(",", "", regex=False))
    numbers = pd.to_numeric(plain, errors="coerce")
    finite = pd.Series(np.isfinite(numbers.astype("float64").to_numpy(dtype=float, na_value=np.nan)), index=series.index)
    invalid = series.notna() & ~finite
    whole = plain.where(finite).dropna()
    digits = whole.str.replace(r"[eE].*|[^\d]", "", regex=True).str.lstrip("0").str.len()
    if len(whole) and (digits > 15).any():
        raise TransformError("Some values have more than 15 significant digits and would lose precision as numbers. "
                             "Keep this column as text.")
    if zeros := int(whole.str.fullmatch(_LEADING_ZERO).sum()):
        effect.risks.append(f"{_count(zeros, 'value')} start with a zero that a number cannot keep (for example postal or roll codes).")
    if grouped.any():
        effect.notes.append("Thousands separators are removed.")
    numbers = pd.to_numeric(whole.astype("object"))  # plain int64 or float64, not the text type's own numbers
    if pd.api.types.is_integer_dtype(numbers):
        numbers = numbers.astype("Int64" if len(numbers) < len(series) else "int64")
    return numbers.reindex(series.index), invalid


def date_text(series: pd.Series) -> pd.Series:
    """Dates as text without losing anything: a plain day when every value is one, else the full time of day
    with any fraction and time zone."""
    dates = series.dropna()
    if series.dt.tz is None and (dates == dates.dt.normalize()).all():
        return series.dt.strftime("%Y-%m-%d")
    return series.map(lambda v: v.isoformat(sep=" "), na_action="ignore")


def _as_text(series: pd.Series) -> pd.Series:
    if _is_text(series):
        raise TransformError("The column already holds text.")
    if pd.api.types.is_datetime64_any_dtype(series):
        words = date_text(series)
    elif pd.api.types.is_bool_dtype(series):
        words = series.map(lambda v: "true" if v else "false", na_action="ignore")
    else:
        words = series.map(lambda v: str(int(v)) if float(v).is_integer() else repr(float(v)), na_action="ignore") \
            if pd.api.types.is_float_dtype(series) else series.astype("string")
    return words.astype("object").where(series.notna(), np.nan)


def _as_boolean(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    if pd.api.types.is_bool_dtype(series):
        raise TransformError("The column already holds true/false values.")
    if pd.api.types.is_datetime64_any_dtype(series):
        raise TransformError("Dates cannot be read as true/false.")
    words = _as_text(series) if _is_number(series) else series
    words = words.astype("string").str.strip().str.casefold()
    values = pd.Series(pd.NA, index=series.index, dtype="boolean")
    values[words.isin(_TRUE).fillna(False).astype(bool)] = True
    values[words.isin(_FALSE).fillna(False).astype(bool)] = False
    return values, series.notna() & values.isna()


def _as_dates(series: pd.Series, order, effect: Effect) -> tuple[pd.Series, pd.Series]:
    if not _is_text(series):
        raise TransformError("Only text columns can be converted to dates.")
    text = series.astype("string").str.strip()
    if order is not None:
        _choice(order, "date_order", tuple(DATE_FORMATS))
        values = parse_dates(series, order)
        effect.notes.append(f"Dates are read as {DATE_FORMATS[order]}.")
    else:
        parts = text.str.extract(r"^(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}").astype(float)
        if (parts[0].between(1, 12) & parts[1].between(1, 12) & parts[0].ne(parts[1])).any():
            raise TransformError("These dates could be read two ways. Choose day-month-year or month-day-year.")
        dated = text.str.fullmatch(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}.*|" + _SEPARATED_DATE).fillna(False)
        values = pd.to_datetime(text.where(dated), errors="coerce", format="mixed", utc=False)
        if not pd.api.types.is_datetime64_any_dtype(values):
            raise TransformError("The dates mix time zones, so they cannot be stored in one column.")
    return values, series.notna() & values.isna()


def convert_type(df, p, guard):
    column = _col(df, p.get("column"))
    target = _choice(p.get("to"), "to", ("number", "text", "boolean", "datetime"))
    policy = _choice(p.get("invalid", "refuse"), "invalid", ("refuse", "missing"))
    series = df[column]
    effect = Effect("", [column])
    invalid = pd.Series(False, index=series.index)
    if target == "number":
        if guard and _role(df, column) == "identifier":
            effect.risks.append(f"{column} identifies records; as a number it may be summed or averaged by mistake.")
        values, invalid = _as_number(series, effect)
    elif target == "text":
        values = _as_text(series)
    elif target == "boolean":
        values, invalid = _as_boolean(series)
    else:
        values, invalid = _as_dates(series, p.get("date_order"), effect)
    failed = int(invalid.sum())
    if failed:
        examples = ", ".join(f"“{v}”" for v in series[invalid].astype(str).unique()[:5])
        if failed == int(series.notna().sum()):
            raise TransformError(f"No value of {column} can be read as {target} (for example {examples}).")
        if policy == "refuse":
            raise TransformError(f"{_count(failed, 'value')} of {column} cannot be read as {target}, for example {examples}. "
                                 "Fix them first, or choose to leave them missing.")
        effect.risks.append(f"{_count(failed, 'value')} that cannot be read as {target} become missing, for example {examples}.")
    new = _with(df, {column: values})
    _retype(new, column)
    effect.changed = series.index[invalid.to_numpy(dtype=bool)] if failed else series.index[series.notna().to_numpy()]
    effect.values_changed = int(series.notna().sum())
    effect.title = f"Convert {column} to {'a date' if target == 'datetime' else target}"
    return new, effect


# ---- structure -------------------------------------------------------------------------------------
def _new_name(df: pd.DataFrame, name, replacing: str | None = None) -> str:
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_COLUMN_NAME:
        raise TransformError(f"A column name has 1 to {MAX_COLUMN_NAME} characters.")
    name = name.strip()
    taken = {c.casefold() for c in df.columns if c != replacing}
    if name.casefold() in taken:
        raise TransformError(f'A column called "{name}" already exists.')
    return name


def rename_column(df, p, guard):
    column = _col(df, p.get("column"))
    name = _new_name(df, p.get("to"), column)
    if name == column:
        raise TransformError("The new name is the same as the old one.")
    new = df.rename(columns={column: name}, copy=False)
    new.attrs = _with(df, {}).attrs
    for key in ("roles", "role_overrides", "documented_roles"):
        if column in new.attrs.get(key, {}):
            new.attrs[key][name] = new.attrs[key].pop(column)
    return new, Effect(f"Rename {column} to {name}", [name], renamed={column: name})


def select_columns(df, p, guard):
    columns = _cols(df, p.get("columns"))
    mode = _choice(p.get("mode"), "mode", ("keep", "remove"))
    kept = columns if mode == "keep" else [c for c in df.columns if c not in columns]
    if not kept:
        raise TransformError("At least one column must remain.")
    dropped = [c for c in df.columns if c not in kept]
    if not dropped and kept == list(df.columns):
        raise TransformError("Those are already the columns, in that order.")
    new = df[kept]
    new.attrs = _with(df, {}).attrs
    for key in ("roles", "role_overrides", "documented_roles"):
        for column in dropped:
            new.attrs.get(key, {}).pop(column, None)
    listed = ", ".join(dropped[:6]) + (f" and {len(dropped) - 6} more" if len(dropped) > 6 else "")
    title = f"Remove {_count(len(dropped), 'column')}: {listed}" if dropped else "Reorder the columns"
    return new, Effect(title, kept if not dropped else [], dropped=dropped)


def filter_rows_step(df, p, guard):
    filters = p.get("filters")
    if not isinstance(filters, list) or not 1 <= len(filters) <= MAX_FILTERS:
        raise TransformError(f"Give 1 to {MAX_FILTERS} conditions.")
    action = _choice(p.get("action"), "action", ("keep", "remove"))
    mode = _choice(p.get("mode", "all"), "mode", ("all", "any"))
    try:
        matched = filter_rows(df, filters, mode).index
    except OpError as e:
        raise TransformError(str(e)) from None
    rows = df.index.difference(matched) if action == "keep" else matched
    if not len(rows):
        raise TransformError("No row would be removed by these conditions." if action == "remove"
                             else "Every row already meets these conditions.")
    columns = list(dict.fromkeys(f["column"] for f in filters))
    effect = Effect(f"{'Remove' if action == 'remove' else 'Keep only'} rows where {describe(filters, mode)} "
                    f"({_count(len(rows), 'row')} removed)", columns, removed=rows)
    for column in columns:
        used = [f for f in filters if f["column"] == column]
        if (gaps := int(df[column].isna().sum())) and not any(f["op"] in ("is_null", "not_null") for f in used):
            fate = "kept: a missing value meets no condition" if action == "remove" else "removed: a missing value meets no condition"
            effect.notes.append(f"Rows missing {column} ({gaps:,}) are " + (fate if mode == "all" else "judged by the other conditions") + ".")
    return _without(df, rows), effect


# ---- derived columns --------------------------------------------------------------------------------
_ARITHMETIC = {"sum": (2, 20), "mean": (2, 20), "product": (2, 20), "difference": (2, 2), "ratio": (2, 2), "percent": (2, 2),
               "scale": (1, 1), "round": (1, 1), "bands": (1, 1)}
_SIGNS = {"sum": " + ", "product": " × ", "difference": " − ", "ratio": " ÷ ", "percent": " ÷ "}


def derive_column(df, p, guard):
    operation = _choice(p.get("operation"), "operation", tuple(_ARITHMETIC))
    columns = _cols(df, p.get("columns"), low=_ARITHMETIC[operation][0], high=_ARITHMETIC[operation][1])
    name = _new_name(df, p.get("name"))
    for column in columns:
        if guard and _role(df, column) == "identifier":
            raise TransformError(f"{column} identifies records, so arithmetic on it has no meaning.")
        _numeric(df, column)
    effect = Effect("", [*columns, name], added=[name])
    data = df[columns].astype("float64")
    if data.abs().max().max() > MAX_SAFE_INTEGER:
        raise TransformError("These numbers are too large for exact arithmetic.")
    whole = all(pd.api.types.is_integer_dtype(df[c]) for c in columns)
    first = data[columns[0]]
    if operation == "bands":
        try:
            bands = banding.make(df[columns[0]], {k: p[k] for k in banding.KEYS if k in p} or {"bins": 5})
        except banding.BinError as e:
            raise TransformError(str(e)) from None
        values = bands.column(df[columns[0]]).astype("object")
        effect.notes += [bands.note, *bands.exclusions(df[columns[0]])]
        title = f"Create {name}: bands of {columns[0]}"
    else:
        if operation in ("sum", "mean", "product"):
            values = getattr(data, {"product": "prod"}.get(operation, operation))(axis=1)
            values = values.where(data.notna().all(axis=1))  # a partial total would pass for a whole one
        elif operation == "difference":
            values = first - data[columns[1]]
        elif operation in ("ratio", "percent"):
            divisor = data[columns[1]]
            if zero := int(((divisor == 0) & first.notna()).sum()):
                effect.notes.append(f"{_count(zero, 'row')} would divide by zero, so {name} is missing there.")
            values = first / divisor.where(divisor != 0) * (100 if operation == "percent" else 1)
        elif operation == "scale":
            factor, offset = _finite(p.get("factor"), "factor"), _finite(p.get("offset", 0), "offset")
            values = first * factor + offset
            whole = whole and float(factor).is_integer() and float(offset).is_integer()
        else:
            places = p.get("decimals", 0)
            if type(places) is not int or not 0 <= places <= 10:
                raise TransformError("decimals is a whole number from 0 to 10.")
            values = first.round(places)
        if np.isinf(values.to_numpy()).any():
            raise TransformError("The calculation overflows, so it was not applied.")
        if whole and operation in ("sum", "product", "difference", "scale"):
            if values.abs().max() > MAX_SAFE_INTEGER:
                raise TransformError("The results are too large to store exactly.")
            values = values.astype("Int64" if values.isna().any() else "int64")
        if gaps := int(data.isna().any(axis=1).sum()):
            effect.notes.append(f"{_count(gaps, 'row')} with a missing input leave{'s' if gaps == 1 else ''} {name} missing.")
        if operation == "scale":
            title = f"Create {name} = {columns[0]} × {_shown(p['factor'])}" + (f" + {_shown(p['offset'])}" if p.get("offset") else "")
        elif operation == "round":
            title = f"Create {name} = {columns[0]} rounded to {p.get('decimals', 0)} decimals"
        elif operation == "mean":
            title = f"Create {name} = average of {', '.join(columns)}"
        else:
            title = f"Create {name} = {_SIGNS[operation].join(columns)}" + (" × 100" if operation == "percent" else "")
    new = _with(df, {name: values})
    _retype(new, name)
    effect.title, effect.changed = title, df.index
    effect.values_changed = int(new[name].notna().sum())
    return new, effect


# ---- unusual values --------------------------------------------------------------------------------
def handle_outliers(df, p, guard):
    column = _col(df, p.get("column"))
    series = _numeric(df, column)
    if guard and _role(df, column) == "identifier":
        raise TransformError(f"{column} identifies records; it has no unusual amounts.")
    action = _choice(p.get("action"), "action", ("cap", "remove"))
    records = p.get("records")
    lower, upper = (None if p.get(k) is None else _finite(p[k], k) for k in ("lower", "upper"))
    if records is not None:
        if (action != "remove" or lower is not None or upper is not None or not isinstance(records, list)
                or not 1 <= len(records) <= MAX_RECORDS or any(type(r) is not int for r in records)):
            raise TransformError(f"Choose 1 to {MAX_RECORDS} records to remove, or give bounds instead.")
        rows = pd.Index([r - 2 for r in records])  # the record numbers shown to the user are source row numbers
        if missing := rows.difference(df.index).tolist():
            raise TransformError(f"Record {missing[0] + 2} is not in the working data.")
        effect = Effect(f"Remove {_count(len(rows), 'selected record')} with unusual {column}", [column], removed=rows)
        return _without(df, rows), effect
    if lower is None and upper is None or lower is not None and upper is not None and lower > upper:
        raise TransformError("Give a lower bound, an upper bound or both, with the lower one first.")
    numbers = series.astype("float64")
    low = (numbers < lower) if lower is not None else pd.Series(False, index=df.index)
    high = (numbers > upper) if upper is not None else pd.Series(False, index=df.index)
    outside = low | high
    if not outside.any():
        raise TransformError(f"No value of {column} lies outside those bounds.")
    bounds = " and ".join(f"{word} {_shown(v)}" for word, v in (("below", lower), ("above", upper)) if v is not None)
    counted = f"{int(low.sum()):,} low, {int(high.sum()):,} high"
    if action == "remove":
        rows = df.index[outside.to_numpy()]
        effect = Effect(f"Remove {_count(len(rows), 'row')} with {column} {bounds.replace(' and ', ' or ')}", [column], removed=rows)
        effect.notes.append(f"{counted}. An unusual value is not necessarily an error.")
        return _without(df, rows), effect
    target = series
    for bound, hit in ((lower, low), (upper, high)):
        if bound is not None and hit.any():
            target, fitted = _holding(target, float(bound))
            target = target.mask(hit, fitted)
    limits = " and ".join(f"{word} {_shown(v)}" for word, v in (("at least", lower), ("at most", upper)) if v is not None)
    effect = Effect(f"Cap {_count(int(outside.sum()), 'value')} of {column} to {limits}", [column])
    effect.notes.append(f"{counted}. Capped values are no longer the recorded observations.")
    return _set(df, column, target, effect), effect


OPERATIONS = {
    "drop_missing": (drop_missing, {"columns", "how"}),
    "fill_missing": (fill_missing, {"column", "method", "value", "order_by"}),
    "drop_duplicates": (drop_duplicates, {"columns", "keep"}),
    "standardise_text": (standardise_text, {"column", "trim", "collapse_spaces", "case"}),
    "replace_values": (replace_values, {"column", "replacements"}),
    "convert_type": (convert_type, {"column", "to", "date_order", "invalid"}),
    "rename_column": (rename_column, {"column", "to"}),
    "select_columns": (select_columns, {"columns", "mode"}),
    "filter_rows": (filter_rows_step, {"filters", "mode", "action"}),
    "derive_column": (derive_column, {"name", "operation", "columns", "factor", "offset", "decimals", *banding.KEYS}),
    "handle_outliers": (handle_outliers, {"column", "action", "lower", "upper", "records"}),
}


def check_steps(steps) -> list[dict]:
    """The shape of a batch of steps: approved operations with their documented parameters only."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise TransformError(f"Confirm between 1 and {MAX_STEPS} changes at a time.")
    for item in steps:
        if (not isinstance(item, dict) or set(item) != {"operation", "params"} or not isinstance(item["params"], dict)
                or not isinstance(item["operation"], str) or item["operation"] not in OPERATIONS):
            raise TransformError("Each change names an approved cleaning operation and its parameters.")
        if unknown := set(item["params"]) - OPERATIONS[item["operation"]][1]:
            raise TransformError(f"{item['operation']} does not take {', '.join(sorted(map(str, unknown)))}.")
    try:  # a lone surrogate is valid in JSON but can never be sent back, so it must not enter the data or history
        json.dumps(steps, ensure_ascii=False, default=str).encode("utf-8")
    except (UnicodeError, ValueError, RecursionError):
        raise TransformError("The change holds text or values that cannot be stored.") from None
    return steps


def run(df: pd.DataFrame, steps: list[dict], *, guard: bool = True) -> tuple[pd.DataFrame, list[Effect]]:
    """Apply the steps in order. Either all of them succeed or an error leaves nothing changed.

    `guard` adds the protections that depend on column roles. It is off when replaying steps that
    were already confirmed, so that a later change of role can never alter what they did.
    """
    effects = []
    for number, item in enumerate(check_steps(steps), 1):
        try:
            df, effect = OPERATIONS[item["operation"]][0](df, item["params"], guard)
        except TransformError as e:
            raise TransformError(f"Step {number}: {e}" if len(steps) > 1 else str(e)) from None
        except (ValueError, TypeError, OverflowError, KeyError) as e:
            raise TransformError(f"That change could not be computed: {str(e)[:200]}") from None
        effects.append(effect)
    return df, effects
