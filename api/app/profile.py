"""Dataset overview and quality checks computed from the uploaded DataFrame."""

from __future__ import annotations

import re
from itertools import combinations

import numpy as np
import pandas as pd

from .util import clean

MAX_CORR_COLUMNS = 40
MAX_CORR_WORK = 100_000_000


_ID_NAME = re.compile(
    r"(^|[_\s-])(id|uid|uuid|guid|key|crn|zip|zipcode|postcode|phone|ssn|account|serial)$"
    r"|^(id|uid|uuid)[_\s-]|^(sr|s[.]?no[.]?)$|(_no|_num)$"
    r"|(^|[_\s-])(roll|record|account|invoice|reference|postal)[ _-]+(no|number|code)$", re.I,
)
_CODE_NAME = re.compile(r"(^|[_\s-])(code|cd|type|class|category|status|group)$", re.I)
_ENTITY_NAME = re.compile(r"(^|[_\s-])(name|student|customer|product|organisation|organization|company|city|place|region)$", re.I)
# Totals of these are usually meaningful; other measurements default to the mean.
ADDITIVE_NAMES = re.compile(r"revenue|sales|amount|units|quantity|count|cost|price total|spend|profit|volume|footfall", re.I)
_ROW_NAME = re.compile(r"(^|[_\s-])(sr|s[.]?no|serial|index|idx|row|no|number|seq|sequence|entry)$|^unnamed", re.I)
_MEASURE_NAME = re.compile(r"score|mark|grade|total|amount|price|cost|revenue|sales|unit|quantity|count|age|height|weight|salary|income|"
                           r"rating|point|percent|pct|rate|value|temp|humidity|distance|duration|hour|attendance|quiz|exam|test|gpa", re.I)


def classify(s: pd.Series, n_rows: int, *, first: bool = False) -> tuple[str, str]:
    """The analytical role of a column and the reason for it. The storage type is reported separately.

    Distinct integers are only read as record numbers when something besides their values says so:
    an identifier-like name, or an ordered run in the first or a row-number column. Unique test
    scores or prices therefore stay measurements.
    """
    if pd.api.types.is_bool_dtype(s) or str(s.dtype) == "boolean":
        return "boolean", "true/false values"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime", "dates or times"
    nn = s.dropna()
    n = len(nn)
    nunique = int(nn.nunique())
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(s.name or ""))
    is_int = pd.api.types.is_integer_dtype(nn) or (pd.api.types.is_float_dtype(nn) and n and bool((nn == nn.round()).all()))
    if pd.api.types.is_numeric_dtype(s):
        if _ID_NAME.search(name):
            return "identifier", "the name marks an identifier"
        if (n >= 20 and pd.api.types.is_integer_dtype(nn) and nunique == n and (first or _ROW_NAME.search(name))
                and not _MEASURE_NAME.search(name) and nn.is_monotonic_increasing and nn.max() - nn.min() + 1 <= 2 * n):
            return "identifier", "unique, increasing row numbers"
        if is_int and _CODE_NAME.search(name) and nunique <= 20:
            return "categorical", "a few integer codes"
        return "numeric", "numeric measurements"
    if _ID_NAME.search(name):
        # An "Account" column holding only a few repeated words is a type of account, not a record number.
        if not (n >= 20 and nunique <= min(12, n // 10) and not nn.astype(str).str.contains(r"\d").any()):
            return "identifier", "the name marks an identifier"
    if _ENTITY_NAME.search(name):
        return "categorical", "labels naming people, places or items"
    if n >= 20 and nunique == n:
        text = nn.astype(str)
        if text.str.fullmatch(r"[A-Za-z]*[-_]?\d+(?:[-_]\d+)*").all():
            return "identifier", "every value is a distinct code"
        return ("text", "long free text") if text.str.len().mean() > 30 else ("categorical", "distinct short labels")
    if n and nunique > 0.5 * n and nn.astype(str).str.len().mean() > 30:
        return "text", "long free text"
    return "categorical", "repeated labels"


def column_kind(s: pd.Series, n_rows: int, *, first: bool = False) -> str:
    return classify(s, n_rows, first=first)[0]


def derived_columns(df: pd.DataFrame, numeric: list[str]) -> dict[str, dict]:
    """Columns that are exactly the sum of others, or the product of two. Such pairs correlate by
    construction, so analyses should not report them as discoveries."""
    names = numeric[:20]
    if len(names) < 3:
        return {}
    data = df[names].apply(pd.to_numeric, errors="coerce").dropna().head(2000)
    if len(data) < 10:
        return {}
    x = data.to_numpy(dtype=float)
    found: dict[str, dict] = {}
    for i, name in enumerate(names):
        target, others = x[:, i], [j for j in range(len(names)) if j != i]
        if np.ptp(target) == 0:
            continue
        tolerance = 1e-6 * max(1.0, float(np.abs(target).max()))
        weights = np.linalg.lstsq(x[:, others], target, rcond=None)[0]
        parts = [j for j, w in zip(others, weights) if abs(w - 1) < 1e-6]
        if (len(parts) >= 2 and all(abs(w) < 1e-6 or abs(w - 1) < 1e-6 for w in weights)
                and np.allclose(x[:, parts].sum(axis=1), target, rtol=0, atol=tolerance)):
            found[name] = {"operation": "sum", "parts": [names[j] for j in parts]}
        elif len(names) <= 15:
            pair = next(((a, b) for a, b in combinations(others, 2)
                         if np.allclose(x[:, a] * x[:, b], target, rtol=0, atol=tolerance)), None)
            if pair:
                found[name] = {"operation": "product", "parts": [names[j] for j in pair]}
    return found


def numeric_summary(s: pd.Series) -> dict:
    x = pd.to_numeric(s, errors="coerce").dropna()
    if x.empty:
        return {}
    q1, q3 = x.quantile([0.25, 0.75])
    iqr = q3 - q1
    outliers = int(((x < q1 - 1.5 * iqr) | (x > q3 + 1.5 * iqr)).sum())
    return clean({
        "mean": x.mean(), "std": x.std(), "min": x.min(), "q1": q1, "median": x.median(), "q3": q3, "max": x.max(),
        "skew": x.skew() if len(x) > 2 else None, "zeros": int((x == 0).sum()), "iqr_outliers": outliers,
    })


def build_overview(df: pd.DataFrame) -> dict:
    n = len(df)
    columns = []
    warnings: list[dict] = []
    dup_rows = int(df.duplicated().sum())
    for position, c in enumerate(df.columns):
        s = df[c]
        guess, reason = classify(s, n, first=position == 0)
        kind = df.attrs.get("roles", {}).get(c) or guess
        if c in df.attrs.get("role_overrides", {}):
            reason = "set by you"
        elif kind != guess and df.attrs.get("documented_roles", {}).get(c) == kind:
            reason = "from the dataset's documentation"
        elif kind != guess:
            reason = "detected from the whole file"
        missing = int(s.isna().sum())
        nunique = int(s.nunique(dropna=True))
        info = {
            "name": c, "dtype": str(s.dtype), "kind": kind, "role_reason": reason, "missing": missing,
            "role_source": "user" if c in df.attrs.get("role_overrides", {}) else "inferred",
            "role": df.attrs.get("role_overrides", {}).get(c) or (
                "entity" if kind in ("categorical", "text") and _ENTITY_NAME.search(c) else kind),
            "missing_percent": 100 * missing / n if n else 0, "unique": nunique,
        }
        if kind == "numeric":
            info["stats"] = numeric_summary(s)
            if info["stats"].get("iqr_outliers", 0) > 0.05 * (n - missing) and n - missing >= 20:
                warnings.append({"column": c, "kind": "outliers", "severity": "info",
                                 "message": f"{info['stats']['iqr_outliers']:,} values ({100 * info['stats']['iqr_outliers'] / (n - missing):.1f}%) lie outside 1.5×IQR. Check before treating them as errors."})
        elif kind == "datetime":
            nn = s.dropna()
            info["stats"] = clean({"min": nn.min() if len(nn) else None, "max": nn.max() if len(nn) else None})
        if kind in ("categorical", "boolean"):
            vc = s.astype("object").where(s.notna(), None).value_counts(dropna=True).head(10)
            info["top_values"] = [{"value": clean(k), "count": int(v)} for k, v in vc.items()]
            if kind == "categorical" and nunique > 50:
                warnings.append({"column": c, "kind": "high_cardinality", "severity": "info",
                                 "message": f"{nunique:,} distinct values; charts show only the most frequent categories."})
        info["sample"] = clean(s.dropna().head(3).tolist())
        if missing / n > 0.5 if n else False:
            warnings.append({"column": c, "kind": "missing", "severity": "warning",
                             "message": f"{100 * missing / n:.1f}% of values are missing."})
        elif n and missing / n > 0.2:
            warnings.append({"column": c, "kind": "missing", "severity": "info",
                             "message": f"{100 * missing / n:.1f}% of values are missing."})
        if nunique == 1 and n > 1:
            warnings.append({"column": c, "kind": "constant", "severity": "info", "message": "Only one distinct value."})
        if kind == "identifier":
            warnings.append({"column": c, "kind": "identifier", "severity": "info",
                             "message": "Likely an identifier based on its name or values. Excluded from default averages and correlations."})
        if s.dtype == object:
            nn = s.dropna().astype(str)
            if len(nn):
                share = pd.to_numeric(nn.str.replace(",", "", regex=False), errors="coerce").notna().mean()
                if 0.3 <= share < 0.98:
                    warnings.append({"column": c, "kind": "mixed_types", "severity": "warning",
                                     "message": f"{100 * share:.0f}% of values look numeric and the rest do not — mixed types."})
        columns.append(clean(info))
    for name, rule in derived_columns(df, [c["name"] for c in columns if c["kind"] == "numeric"]).items():
        next(c for c in columns if c["name"] == name)["derived_from"] = rule
        warnings.append({"column": name, "kind": "derived", "severity": "info",
                         "message": f"Equals the {rule['operation']} of {', '.join(rule['parts'])} in the checked rows, so it moves with them by construction."})
    if dup_rows:
        warnings.insert(0, {"column": None, "kind": "duplicates", "severity": "warning",
                            "message": f"{dup_rows:,} rows are exact duplicates of an earlier row."})
    complete_rows = int(df.notna().all(axis=1).sum())
    return {
        "rows": n,
        "columns": len(df.columns),
        "memory_mb": float(df.memory_usage(deep=True).sum()) / 1e6,
        "memory_bytes": int(df.memory_usage(deep=True).sum()),
        "duplicate_rows": dup_rows,
        "complete_rows": complete_rows,
        "missing_cells": int(df.isna().sum().sum()),
        "column_info": columns,
        "warnings": warnings,
        "kinds": {k: [c["name"] for c in columns if c["kind"] == k] for k in ("numeric", "categorical", "datetime", "boolean", "text", "identifier")},
    }


def correlation(df: pd.DataFrame, cols: list[str], method: str = "pearson") -> dict:
    if method not in ("pearson", "spearman"):
        raise ValueError("Correlation method must be pearson or spearman.")
    if not 2 <= len(cols) <= MAX_CORR_COLUMNS or len(set(cols)) != len(cols):
        raise ValueError(f"Correlation needs 2 to {MAX_CORR_COLUMNS} distinct numeric columns.")
    if len(df) * len(cols) ** 2 > MAX_CORR_WORK:
        raise ValueError("This correlation exceeds the row × column² work limit. Filter rows or select fewer columns.")
    if set(cols) - set(df.columns):
        raise ValueError("Correlation includes an unknown column.")
    sub = df[cols].apply(pd.to_numeric, errors="coerce")
    mat = sub.corr(method=method, min_periods=3)
    notna = sub.notna().astype(int)
    pair_n = notna.T.dot(notna)
    return {"columns": cols, "method": method, "matrix": clean(mat.values), "pairwise_n": clean(pair_n.values)}


def preview(df: pd.DataFrame, offset: int, limit: int) -> dict:
    limit = max(1, min(limit, 200))
    part = df.iloc[offset: offset + limit]
    return {"offset": offset, "limit": limit, "total": len(df), "columns": list(df.columns),
            "rows": [clean(r) for r in part.to_dict(orient="records")],
            "source_rows": [int(i) + 2 for i in part.index] if df.attrs.get("source_is_table") else []}


def strongest_pairs(corr: dict, k: int = 10) -> list[dict]:
    cols, m, n = corr["columns"], corr["matrix"], corr["pairwise_n"]
    out = []
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            if m[i][j] is not None:
                out.append({"a": cols[i], "b": cols[j], "r": m[i][j], "n": n[i][j]})
    out.sort(key=lambda d: -abs(d["r"]))
    return out[:k]

