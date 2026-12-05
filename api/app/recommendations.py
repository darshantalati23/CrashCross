"""Suggested fixes, found in the profile and the data with fixed rules. No AI is involved.

Each suggestion states what was observed and how much of the data it touches, and carries the
steps that "Preview fix" would show. Nothing is ever applied from here. Where the right treatment
needs a decision the data cannot make (a date order, bounds for unusual values), the steps are a
starting point for the form instead.
"""

from __future__ import annotations

import pandas as pd

from .eda import spelling_variants, unusual_values
from .plans import step
from .reading import Schema

MAX_SUGGESTIONS = 12
MAX_COLUMNS_PER_KIND = 4
MAX_GROUPS = 5  # spelling groups merged by one suggestion


def _suggestion(key: str, title: str, issue: str, affected: int, treatment: str, consequence: str,
                steps: list[dict], *, decide: bool = False) -> dict:
    return {"id": key, "title": title, "issue": issue, "affected": affected, "treatment": treatment,
            "consequence": consequence, "steps": steps, "needs_decision": decide}


def _share(count: int, rows: int) -> str:
    return f"{count:,} of {rows:,} rows ({100 * count / rows:.1f}%)" if rows else f"{count:,} rows"


def _duplicates(df: pd.DataFrame, ov: dict) -> list[dict]:
    count = ov["duplicate_rows"]
    if not count:
        return []
    return [_suggestion("duplicates", "Remove exact duplicate rows", f"{_share(count, ov['rows'])} repeat an earlier row in every column.",
                        count, "Remove the repeats and keep the first of each.",
                        "Identical records can be genuine repeats, such as two equal sales. Check the preview.",
                        [step("drop_duplicates", keep="first")])]


def _missing(df: pd.DataFrame, ov: dict) -> list[dict]:
    rows, found = ov["rows"], []
    gaps = sorted((c for c in ov["column_info"] if c["missing"]), key=lambda c: -c["missing"])[:MAX_COLUMNS_PER_KIND]
    for c in gaps:
        name, count = c["name"], c["missing"]
        issue = f"{name} is missing in {_share(count, rows)}."
        if count >= 0.6 * rows:
            found.append(_suggestion(f"missing:{name}", f"{name} is mostly empty", issue, count, "Consider removing the column.",
                                     "Its few recorded values are lost from the working data.",
                                     [step("select_columns", columns=[name], mode="remove")], decide=True))
        elif c["kind"] == "numeric" and not c.get("derived_from"):
            found.append(_suggestion(f"missing:{name}", f"Fill missing {name}", issue, count, "Fill with the median of the recorded values.",
                                     "Filled values are estimates and narrow the column's spread. Leaving them missing is often right.",
                                     [step("fill_missing", column=name, method="median")]))
        else:
            counts = df[name].value_counts()
            single = len(counts) > 1 and counts.iloc[0] > counts.iloc[1] or len(counts) == 1
            usable = c["kind"] in ("categorical", "boolean") and single
            found.append(_suggestion(
                f"missing:{name}", f"Handle missing {name}", issue, count,
                f"Fill with the most frequent value, “{counts.index[0]}”." if usable else "Remove the rows that lack it.",
                "This assumes the gaps resemble the recorded values." if usable else "Those rows are lost from every analysis.",
                [step("fill_missing", column=name, method="mode") if usable else step("drop_missing", columns=[name])]))
    return found


def _text(df: pd.DataFrame, ov: dict) -> list[dict]:
    """Numbers stored as text, stray spaces and labels written several ways."""
    found: list[dict] = []
    names = set(Schema(df, ov).names)
    mixed = {w["column"]: w["message"] for w in ov["warnings"] if w["kind"] == "mixed_types"}
    for name, message in list(mixed.items())[:MAX_COLUMNS_PER_KIND]:
        values = df[name].dropna().astype(str)
        bad = int(pd.to_numeric(values.str.strip().str.replace(",", "", regex=False), errors="coerce").isna().sum())
        found.append(_suggestion(f"number:{name}", f"Read {name} as a number", f"{name}: {message}", len(values),
                                 "Convert to numbers; values that are not numbers become missing.",
                                 f"{bad:,} value(s) that cannot be read are lost. Look at them before agreeing.",
                                 [step("convert_type", column=name, to="number", invalid="missing")]))
    spaced = merged = near = 0
    for c in ov["column_info"]:
        name = c["name"]
        if c["kind"] not in ("categorical", "text") or not (df[name].dtype == object or isinstance(df[name].dtype, pd.StringDtype)):
            continue
        values = df[name].dropna()
        words = values.astype(str)
        stray = int((words != words.str.strip().str.replace(r"[^\S\r\n]{2,}", " ", regex=True)).sum())
        if stray and spaced < MAX_COLUMNS_PER_KIND:
            spaced += 1
            found.append(_suggestion(f"spaces:{name}", f"Tidy the spaces in {name}",
                                     f"{stray:,} value(s) of {name} have leading, trailing or repeated spaces.", stray,
                                     "Trim the ends and collapse repeated spaces.", "The words themselves are unchanged.",
                                     [step("standardise_text", column=name, trim=True, collapse_spaces=True)]))
        # People's names that look alike are usually different people, so only category labels are compared.
        if c["kind"] != "categorical" or name in names or not 1 < c["unique"] <= 200:
            continue
        counts = words.value_counts()
        written, similar = spelling_variants(values)
        for kind, groups in (("written", written), ("similar", similar)):
            pairs, affected, shown = [], 0, []
            for group in groups[:MAX_GROUPS]:
                ordered = sorted(group, key=lambda label: (-int(counts.get(label, 0)), label != label.strip(), label))
                main, others = ordered[0], ordered[1:]
                pairs += [{"from": other, "to": main.strip()} for other in others if other != main.strip()]
                affected += int(sum(counts.get(other, 0) for other in others))
                shown.append(" / ".join(f"“{label}” ({int(counts.get(label, 0)):,})" for label in ordered))
            if not pairs or (kind == "written" and merged >= MAX_COLUMNS_PER_KIND) or (kind == "similar" and near >= MAX_COLUMNS_PER_KIND):
                continue
            merged, near = merged + (kind == "written"), near + (kind == "similar")
            found.append(_suggestion(
                f"{kind}:{name}", f"{'Unify' if kind == 'written' else 'Check'} the spelling of {name} labels",
                f"{'The same words are written differently' if kind == 'written' else 'Some labels differ by what may be a typing slip'}: "
                f"{'; '.join(shown)}.", affected, "Replace each with the most frequent spelling.",
                "Groups merge in every count and average." if kind == "written"
                else "Merge them only if they mean the same thing; similar words can be different categories.",
                [step("replace_values", column=name, replacements=pairs[:100])], decide=kind == "similar"))
    return found


def _dates(df: pd.DataFrame, ov: dict, ambiguous: list[str]) -> list[dict]:
    found = []
    for name in ambiguous:
        if name not in df or not (df[name].dtype == object or isinstance(df[name].dtype, pd.StringDtype)):
            continue
        count = int(df[name].notna().sum())
        found.append(_suggestion(f"date:{name}", f"Read {name} as dates",
                                 f"{name} holds dates such as “{df[name].dropna().iloc[0] if count else ''}” that could be read two ways.",
                                 count, "Convert to dates once you know whether the day or the month comes first.",
                                 "The wrong order silently moves dates to other months.",
                                 [step("convert_type", column=name, to="datetime", date_order="dmy")], decide=True))
    return found[:MAX_COLUMNS_PER_KIND]


def _constant(df: pd.DataFrame, ov: dict) -> list[dict]:
    names = [c["name"] for c in ov["column_info"] if c["unique"] == 1 and not c["missing"] and ov["rows"] > 1]
    if not names or len(names) >= ov["columns"]:
        return []
    return [_suggestion("constant", "Remove columns that never vary", f"{', '.join(names[:6])} hold(s) a single value in every row.",
                        ov["rows"], "Remove them from the working data.", "They add nothing to comparisons, but may document the file.",
                        [step("select_columns", columns=names[:50], mode="remove")])]


def _unusual(df: pd.DataFrame, ov: dict) -> list[dict]:
    found = []
    for c in (c for c in ov["column_info"] if c["kind"] == "numeric" and c.get("stats") and not c.get("derived_from")):
        x = pd.to_numeric(df[c["name"]], errors="coerce").dropna().astype(float)
        far = unusual_values(x) if len(x) >= 10 else None
        if far is None or not len(far):
            continue
        q1, q3 = c["stats"]["q1"], c["stats"]["q3"]
        lower, upper = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
        if not ((x < lower) | (x > upper)).any():
            continue
        found.append((len(far) / len(x), _suggestion(
            f"unusual:{c['name']}", f"Review unusual values of {c['name']}",
            f"{len(far):,} value(s) lie far from the typical range ({x.min():,.4g} to {x.max():,.4g}; middle half {q1:,.4g} to {q3:,.4g}).",
            len(far), "Inspect them. Cap or remove them only if they are errors.",
            "Unusual values are often real. The suggested bounds are Tukey fences, not limits of what is valid.",
            [step("handle_outliers", column=c["name"], action="cap", lower=float(lower), upper=float(upper))], decide=True)))
    return [item for _, item in sorted(found, key=lambda pair: -pair[0])[:2]]


def recommend(df: pd.DataFrame, overview: dict, *, ambiguous_dates: list[str] = ()) -> list[dict]:
    """Suggestions for the working data, most clear-cut first. Only problems that are present are listed."""
    found = (_duplicates(df, overview) + _text(df, overview) + _dates(df, overview, list(ambiguous_dates))
             + _missing(df, overview) + _constant(df, overview) + _unusual(df, overview))
    return found[:MAX_SUGGESTIONS]
