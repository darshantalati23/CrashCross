"""Automatic exploratory analysis: bounded, ranked findings, each carrying its evidence.

The same findings answer "what is interesting here?", drive reports and rank associations with a
chosen column. Nothing is specific to a dataset: columns are chosen by their analytical role.
"""

from __future__ import annotations

import re
from time import monotonic

import numpy as np
import pandas as pd

from .entities import is_slip, label_tokens, match_column, tokens
from .filters import OpError, _col
from .inference import adjust, association, correlation_interval, correlation_p, kruskal
from .profile import ADDITIVE_NAMES, MAX_CORR_COLUMNS
from .util import clean, safe_figure

MAX_ROWS = 50_000          # tests use a fixed random sample above this size, and say so
MAX_NUMERIC = 25
MAX_CATEGORICAL = 12
MAX_LEVELS = 12            # categorical columns with more levels are not used as groupings
TIME_BUDGET_SECONDS = 12
QUICK_FINDINGS, DETAILED_FINDINGS = 8, 25


def _finding(section: str, title: str, summary: str, score: float, *, columns, method: str, population: str,
             table: dict | None = None, chart: dict | None = None, caveats=()) -> dict:
    return {"section": section, "title": title, "summary": summary, "score": round(float(score), 4), "columns": list(columns),
            "method": method, "population": population, "table": table, "chart": chart, "caveats": list(caveats)}


class _Frame:
    """The columns an analysis may use, from their roles, with a bounded row sample."""

    def __init__(self, df: pd.DataFrame, ov: dict, *, focus=(), quick: bool = False):
        self.rows = len(df)
        self.df = df.sample(MAX_ROWS, random_state=0).sort_index() if len(df) > MAX_ROWS else df
        info = {c["name"]: c for c in ov["column_info"]}
        self.info = info
        usable = [c for c in df.columns if c in info and info[c].get("unique", 0) > 1]
        priority = lambda c: (c not in focus, info[c].get("missing", 0))
        self.numeric = sorted((c for c in usable if info[c]["kind"] == "numeric"), key=priority)[:8 if quick else MAX_NUMERIC]
        self.groups = sorted((c for c in usable if info[c]["kind"] in ("categorical", "boolean")
                              and info[c]["unique"] <= MAX_LEVELS), key=priority)[:6 if quick else MAX_CATEGORICAL]
        self.dates = [c for c in usable if info[c]["kind"] == "datetime"]
        self.derived = {name: c["derived_from"] for name, c in info.items() if c.get("derived_from")}
        self.values = {c: pd.to_numeric(self.df[c], errors="coerce").astype(float) for c in self.numeric}

    def related(self, a: str, b: str) -> bool:
        """True when one column is computed from the other, so their association is built in."""
        return any(x in self.derived and y in self.derived[x]["parts"] for x, y in ((a, b), (b, a)))

    def sample_note(self) -> list[str]:
        if self.rows <= MAX_ROWS:
            return []
        return [f"Tests used a fixed random sample of {MAX_ROWS:,} of {self.rows:,} rows."]

    def split(self, group: str, measure: str) -> list[tuple[str, np.ndarray]]:
        """Values of a measure for each level of a grouping column with at least five of them."""
        pairs = pd.DataFrame({"g": self.df[group], "v": self.values[measure]}).dropna()
        return [(str(level), part["v"].to_numpy()) for level, part in pairs.groupby("g", observed=True) if len(part) >= 5]


def unusual_values(x: pd.Series) -> pd.Series | None:
    """Values far from the median by the robust z-score, or None when the spread (MAD) is zero."""
    median = x.median()
    mad = float((x - median).abs().median())
    return x[(0.6745 * (x - median) / mad).abs() > 3.5] if mad else None


# ---- findings -------------------------------------------------------------------------------------
def _quality(frame: _Frame, ov: dict) -> list[dict]:
    rows, found = ov["rows"], []
    everyone = f"all {rows:,} rows"
    found += _missing_values(ov, everyone)
    for c in ov["column_info"]:
        if c["unique"] == 1 and rows > 1:
            found.append(_finding("quality", f"{c['name']} never varies", "Every non-missing value is the same.", .25,
                                  columns=[c["name"]], method="distinct count", population=everyone))
    if ov["duplicate_rows"]:
        found.append(_finding("quality", "Some rows are exact duplicates", f"{ov['duplicate_rows']:,} rows repeat an earlier row.", .55,
                              columns=[], method="whole-row comparison", population=everyone,
                              caveats=["Check whether these are repeated records or genuine repeats before removing any."]))
    for name, rule in frame.derived.items():
        found.append(_finding("quality", f"{name} is calculated from other columns",
                              f"{name} equals the {rule['operation']} of {', '.join(rule['parts'])}.", .2,
                              columns=[name, *rule["parts"]], method="exact arithmetic check", population="up to 2,000 complete rows",
                              caveats=["Its association with those columns is expected and is not ranked as a finding."]))
    for c in ov["column_info"]:
        if c["kind"] != "categorical" or not 1 < c["unique"] <= 200:
            continue
        variants = _spelling_variants(frame.df[c["name"]])
        if variants:
            shown = "; ".join(" / ".join(f"“{v}”" for v in group) for group in variants[:3])
            found.append(_finding("quality", f"{c['name']} has inconsistent spellings", f"Likely the same label written differently: {shown}.",
                                  .6, columns=[c["name"]], method="normalised and near-identical text", population=everyone,
                                  caveats=["Confirm the labels mean the same thing before combining them."]))
    return found


def _missing_values(ov: dict, everyone: str) -> list[dict]:
    """One finding for all the columns with gaps, so a patchy file does not crowd out every other result."""
    rows = ov["rows"]
    gaps = sorted((c for c in ov["column_info"] if rows and c["missing"] / rows >= .05), key=lambda c: -c["missing"])
    if not gaps:
        return []
    shares = [f"{c['name']} {100 * c['missing'] / rows:.1f}%" for c in gaps]
    if len(gaps) == 1:
        title = f"{gaps[0]['name']} has missing values"
        summary = f"{gaps[0]['missing']:,} of {rows:,} values ({100 * gaps[0]['missing'] / rows:.1f}%) are missing."
        table = None
    else:
        title = f"{len(gaps)} columns have missing values"
        summary = f"Share of rows missing: {', '.join(shares[:6])}{', …' if len(gaps) > 6 else ''}."
        table = {"columns": ["column", "missing", "missing_percent"],
                 "rows": [{"column": c["name"], "missing": c["missing"], "missing_percent": round(100 * c["missing"] / rows, 1)} for c in gaps]}
    return [_finding("quality", title, summary, .3 + gaps[0]["missing"] / rows / 2, columns=[c["name"] for c in gaps],
                     method="count of empty cells", population=everyone, table=table, chart={"chart_type": "missing"},
                     caveats=["Analyses of a column with gaps describe only the rows that have it."])]


def _spelling_variants(s: pd.Series) -> list[list[str]]:
    written, similar = spelling_variants(s)
    return written + similar


def spelling_variants(s: pd.Series) -> tuple[list[list[str]], list[list[str]]]:
    """Labels that look like one label written differently: (same words in another case, spacing or
    punctuation, near-identical words). The second kind may well be different things."""
    labels = [str(v) for v in s.dropna().unique()]
    groups: dict[str, list[str]] = {}
    for label in labels:
        # label_tokens keeps signed and decimal numbers whole, so "-5" and "5" stay apart.
        groups.setdefault(" ".join(label_tokens(label)), []).append(label)
    written = [g for key, g in groups.items() if len(g) > 1 and key]
    similar = []
    if len(groups) <= 50:  # near-identical words, e.g. "Chemistry" and "Chemisty"
        keys = [k for k in groups if len(k) >= 5 and not any(ch.isdigit() for ch in k)]
        similar = [groups[a] + groups[b] for i, a in enumerate(keys) for b in keys[i + 1:] if a[0] == b[0] and is_slip(a, b)]
    return written, similar


def _distributions(frame: _Frame) -> list[dict]:
    found = []
    for name in frame.numeric:
        x = frame.values[name].dropna()
        if len(x) < 10:
            continue
        median, q1, q3 = x.median(), x.quantile(.25), x.quantile(.75)
        population = f"{len(x):,} non-missing values"
        spread = f"median {median:,.4g}, middle half {q1:,.4g} to {q3:,.4g}"
        unusual = unusual_values(x)
        if unusual is not None and len(unusual):
            found.append(_finding("outlier", f"{name} has unusual values",
                                  f"{len(unusual):,} values lie far from the typical range ({spread}); the most extreme is "
                                  f"{unusual.iloc[(unusual - median).abs().argmax()]:,.4g}.", .3 + min(.25, 5 * len(unusual) / len(x)),
                                  columns=[name], method="robust z-score above 3.5 (median and MAD)", population=population,
                                  chart={"chart_type": "box", "y": name}, caveats=["Unusual is not the same as wrong."]))
        skew = x.skew()
        if abs(skew) > 1:
            found.append(_finding("distribution", f"{name} is strongly skewed",
                                  f"A long tail towards {'high' if skew > 0 else 'low'} values: {spread}, mean {x.mean():,.4g}.",
                                  .3 + min(.15, abs(skew) / 20), columns=[name], method="sample skewness", population=population,
                                  chart={"chart_type": "histogram", "x": name}, caveats=["The median describes a typical value better than the mean."]))
    for name in frame.groups:
        counts = frame.df[name].value_counts()
        if len(counts) > 1 and counts.iloc[0] / counts.sum() >= .8:
            found.append(_finding("distribution", f"{name} is dominated by one value",
                                  f"“{counts.index[0]}” accounts for {100 * counts.iloc[0] / counts.sum():.1f}% of values.", .35,
                                  columns=[name], method="frequency count", population=f"{int(counts.sum()):,} non-missing values",
                                  chart={"chart_type": "bar", "x": name}, caveats=["Comparisons with the rare values rest on few rows."]))
    return found


# Each scan below returns one (finding, p) pair per test it ran, with no finding when the effect is too small
# to report. Every p-value stays in the list so the adjustment counts all the tests, not only the promising ones.
Tested = list[tuple[dict | None, float | None]]


def _numeric_pairs(frame: _Frame, deadline: float) -> Tested:
    names = frame.numeric[:MAX_CORR_COLUMNS]
    if len(names) < 2:
        return []
    table = pd.DataFrame({c: frame.values[c] for c in names})
    pearson, spearman = table.corr(min_periods=10), table.rank().corr(min_periods=10)
    present = table.notna().astype(int)
    counts = present.T.dot(present)
    found = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            r, rho = pearson.at[a, b], spearman.at[a, b]
            if monotonic() > deadline or frame.related(a, b) or pd.isna(r):
                continue
            n = int(counts.at[a, b])
            strength = max(abs(r), abs(rho))
            p = correlation_p(float(r if abs(r) >= abs(rho) else rho), n)
            p = None if p is None else min(1.0, 2 * p)  # doubled because the stronger of two coefficients is tested
            if strength < .4:
                found.append((None, p))
                continue
            caveats = ["Association does not show that one causes the other."]
            if abs(rho) - abs(r) > .15:
                caveats.append("The rank correlation is much stronger, so the relationship is probably not a straight line.")
            interval = correlation_interval(float(r), n)
            shown = f" (95% CI {interval[0]:.2f} to {interval[1]:.2f})" if interval else ""
            found.append((_finding("relationship", f"{a} and {b} move {'together' if r > 0 else 'in opposite directions'}",
                                   f"Pearson r = {r:.2f}{shown}, Spearman ρ = {rho:.2f}.", .9 * strength, columns=[a, b],
                                   method="Pearson and Spearman correlation", population=f"{n:,} rows with both values",
                                   chart={"chart_type": "scatter", "x": a, "y": b, "trendline": True}, caveats=caveats), p))
    return found


def _group_differences(frame: _Frame, deadline: float) -> Tested:
    found = []
    for group in frame.groups:
        for measure in frame.numeric:
            if monotonic() > deadline:
                return found
            if frame.related(group, measure):
                continue
            parts = frame.split(group, measure)
            levels = {values[0] for _, values in parts}
            if len(levels) > 1 and not any(np.ptp(values) for _, values in parts):  # e.g. a price list: nothing to test
                found.append((_finding("quality", f"{measure} is fixed within each {group}",
                                       f"Each {group} has a single {measure} value, so one column determines the other.", .22,
                                       columns=[group, measure], method="range within each group",
                                       population=f"{sum(len(v) for _, v in parts):,} rows in groups of at least 5",
                                       caveats=["This is a property of how the data are built, not a discovered effect."]), None))
                continue
            test = kruskal([values for _, values in parts]) if len(parts) >= 2 else None
            if not test:
                continue
            if not (test["epsilon_squared"] >= .06 or abs(test.get("rank_biserial", 0)) >= .3):
                found.append((None, test["p"]))
                continue
            rows = sorted(({"group": level, "n": len(v), "median": float(np.median(v)), "mean": float(v.mean())} for level, v in parts),
                          key=lambda row: -row["median"])
            high, low = rows[0], rows[-1]
            found.append((_finding("group", f"{measure} differs by {group}",
                                   f"Median {measure} is {high['median']:,.4g} for {high['group']} and {low['median']:,.4g} for {low['group']} "
                                   f"(ε² = {test['epsilon_squared']:.2f}).", .9 * test["epsilon_squared"] ** .5, columns=[group, measure],
                                   method=("Mann-Whitney" if len(parts) == 2 else "Kruskal-Wallis") + " test with effect size ε²",
                                   population=f"{test['n']:,} rows in groups of at least 5",
                                   table={"columns": list(rows[0]), "rows": clean(rows)},
                                   chart={"chart_type": "box", "x": group, "y": measure},
                                   caveats=["Groups may differ in other ways that explain the gap."]), test["p"]))
    return found


def _category_pairs(frame: _Frame, deadline: float) -> Tested:
    found = []
    for i, a in enumerate(frame.groups):
        for b in frame.groups[i + 1:]:
            if monotonic() > deadline:
                return found
            test = association(pd.crosstab(frame.df[a], frame.df[b]).to_numpy())
            if not test:
                continue
            if test["v"] < .25:
                found.append((None, test["p"]))
                continue
            caveats = ["Association does not show that one causes the other."]
            if not test["reliable"]:
                caveats.append("Some expected counts are too small for a chi-square test, so no p-value is given.")
            found.append((_finding("relationship", f"{a} and {b} are associated", f"Cramér's V = {test['v']:.2f}.", .8 * test["v"],
                                   columns=[a, b], method="Cramér's V (bias corrected) and chi-square test",
                                   population=f"{test['n']:,} rows with both values",
                                   chart={"chart_type": "bar", "x": a, "color": b, "barmode": "percent"}, caveats=caveats), test["p"]))
    return found


def _trends(frame: _Frame) -> Tested:
    if not frame.dates:
        return []
    date = frame.dates[0]
    when = pd.to_datetime(frame.df[date], errors="coerce")
    span = (when.max() - when.min()).days if when.notna().any() else 0
    unit, label = ("M", "month") if span > 90 else ("D", "day")
    found = []
    for name in frame.numeric[:8]:
        pairs = pd.DataFrame({"t": when.dt.to_period(unit), "v": frame.values[name]}).dropna()
        additive = bool(ADDITIVE_NAMES.search(name))
        series = pairs.groupby("t")["v"].sum() if additive else pairs.groupby("t")["v"].mean()
        if len(series) < 6 or series.nunique() < 2:
            continue
        rho = pd.Series(np.arange(len(series), dtype=float)).corr(pd.Series(series.to_numpy()).rank())
        p = correlation_p(float(rho), len(series))  # none below ten periods
        if abs(rho) < .6:
            found.append((None, p))
            continue
        what = f"{'total' if additive else 'average'} {name} per {label}"
        caveats = ["The first and last periods may be incomplete.", "A trend in the past is not a forecast."]
        if p is None:
            caveats.insert(0, f"Fewer than ten {label}s: too few to test whether this could be chance.")
        found.append((_finding("temporal", f"{name} {'rises' if rho > 0 else 'falls'} over time",
                               f"The {what} went from {series.iloc[0]:,.4g} ({series.index[0]}) to {series.iloc[-1]:,.4g} ({series.index[-1]}).",
                               .65 * abs(rho), columns=[date, name], method=f"rank correlation of {label} order with the {what} (ρ = {rho:.2f})",
                               population=f"{len(series)} {label}s",
                               chart={"chart_type": "line", "x": date, "y": name, "agg": "sum" if additive else "mean", "interval": label},
                               caveats=caveats), p))
    return found


def objective_columns(objective: str | None, columns: list[str]) -> list[str]:
    """Columns a free-text objective names, used to rank related findings first."""
    words = re.findall(r"[\w'-]+", objective or "")[:40]
    named = []
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            column, _ = match_column(" ".join(words[i:i + size]), columns)
            if column and column not in named:
                named.append(column)
    return named


def analyse(df: pd.DataFrame, ov: dict, *, depth: str = "quick", objective: str | None = None) -> dict:
    """Ranked findings. Tested relationships are kept only when their effect is material and, where a
    p-value exists, it survives adjustment for the number of tests run."""
    deadline = monotonic() + TIME_BUDGET_SECONDS
    focus = objective_columns(objective, list(df.columns))
    frame = _Frame(df, ov, focus=focus, quick=depth == "quick")
    tested = _numeric_pairs(frame, deadline) + _group_differences(frame, deadline)
    if depth == "detailed" and monotonic() <= deadline:
        tested += _category_pairs(frame, deadline)
        if monotonic() <= deadline:
            tested += _trends(frame)
    findings = _quality(frame, ov) + _distributions(frame)
    for (item, _), p in zip(tested, adjust([p for _, p in tested])):
        if item is None or (p is not None and p >= .05):
            continue
        if p is not None:
            item["p_adjusted"] = p
        findings.append(item)
    focus_set = set(focus)
    findings.sort(key=lambda item: (focus_set.isdisjoint(item["columns"]), -item["score"]))
    limitations = ["Findings are associations and descriptions of this file only; they do not establish causes or predict new data.",
                   "p-values are adjusted for multiple testing (Benjamini-Hochberg) and use large-sample approximations.", *frame.sample_note()]
    if sum(c["kind"] == "numeric" and c["unique"] > 1 for c in ov["column_info"]) > len(frame.numeric):
        limitations.append(f"Compared {len(frame.numeric)} numeric columns, prioritising named and more complete measurements.")
    if depth == "quick":
        limitations.append("Quick screens numeric relationships and group differences. Detailed also checks categorical associations and time trends when the data support them.")
    if monotonic() > deadline:
        limitations.append("The time budget was reached, so some column pairs were not tested.")
    limit = DETAILED_FINDINGS if depth == "detailed" else QUICK_FINDINGS
    return {"findings": findings[:limit], "total": len(findings), "focus": focus, "tests": sum(p is not None for _, p in tested),
            "limitations": limitations}


def overview_highlights(ov: dict) -> list[str]:
    """Plain-language observations from the existing profile, without another data scan."""
    rows, columns = ov["rows"], ov["column_info"]
    if not rows:
        return []
    notes = []
    numeric = [c for c in columns if c["kind"] == "numeric" and c.get("stats", {}).get("median") is not None]
    if numeric:
        measure = min(numeric, key=lambda c: (not bool(c.get("derived_from")),
                                              not ("total" in tokens(c["name"]) or ADDITIVE_NAMES.search(c["name"])), c["missing"]))
        stats = measure["stats"]
        notes.append(f"{measure['name']} has a median of {stats['median']:,.4g} across {rows - measure['missing']:,} recorded values. "
                     f"The middle half runs from {stats['q1']:,.4g} to {stats['q3']:,.4g}.")
    categories = [c for c in columns if c.get("role") != "entity" and c.get("top_values") and 1 < c["unique"] <= MAX_LEVELS]
    if categories:
        category = max(categories, key=lambda c: c["top_values"][0]["count"])
        top = category["top_values"][0]
        notes.append(f"In {category['name']}, “{top['value']}” is the most frequent value "
                     f"({top['count']:,} of {rows - category['missing']:,} recorded values).")
    gap = max(columns, key=lambda c: c["missing"], default=None)
    if gap and gap["missing"]:
        notes.append(f"{gap['name']} has the most missing values ({gap['missing']:,} of {rows:,} rows).")
    date = next((c for c in columns if c["kind"] == "datetime" and c["unique"] > 1), None)
    if date:
        notes.append(f"{date['name']} covers {date['stats']['min'][:10]} through {date['stats']['max'][:10]}.")
    return notes


# ---- operations -----------------------------------------------------------------------------------
def op_insights(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    depth = p.get("depth", "quick")
    objective = p.get("objective")
    if depth not in ("quick", "detailed") or (objective is not None and (not isinstance(objective, str) or len(objective) > 300)):
        raise OpError("depth is quick or detailed, and objective is text of up to 300 characters.")
    report = analyse(df, ov, depth=depth, objective=objective)
    rows = [{"rank": i, "finding": f["title"], "evidence": f["summary"], "method": f["method"], "population": f["population"]}
            for i, f in enumerate(report["findings"], 1)]
    return {"title": "Key findings", "total_results": report["total"],
            "facts": {"findings": report["total"], "shown": len(rows), "relationships_tested": report["tests"]},
            "notes": report["limitations"], "table": {"columns": ["rank", "finding", "evidence", "method", "population"], "rows": rows}}


def op_associations(df: pd.DataFrame, ov: dict, p: dict) -> dict:
    """Which other columns move with the target, each measured in a way that suits its type."""
    target = _col(df, p.get("target"))
    frame = _Frame(df, ov)
    kind = frame.info[target]["kind"]
    if kind == "numeric":
        frame.values.setdefault(target, pd.to_numeric(frame.df[target], errors="coerce").astype(float))
    elif kind not in ("categorical", "boolean") or not 1 < frame.info[target]["unique"] <= 30:
        raise OpError("Choose a numeric column, or a category with 2 to 30 levels, to look for associations.")
    rows, p_values = [], []

    def add(variable: str, measure: str, value: float, size: float, p_value, n: int):
        # `size` puts the three measures on a rough 0 to 1 scale, only to order and label them.
        rows.append({"variable": variable, "measure": measure, "value": value, "size": size, "n": n,
                     "built_in": "yes" if frame.related(target, variable) else "no"})
        p_values.append(p_value)

    def compare_groups(variable: str, parts: list[tuple[str, np.ndarray]]):
        if len(parts) >= 2 and (test := kruskal([values for _, values in parts])):
            add(variable, "ε² between groups", test["epsilon_squared"], test["epsilon_squared"] ** .5, test["p"], test["n"])

    for name in (c for c in frame.numeric if c != target):
        if kind != "numeric":
            compare_groups(name, frame.split(target, name))
            continue
        pair = pd.DataFrame({"a": frame.values[target], "b": frame.values[name]}).dropna()
        if len(pair) >= 10 and pair["a"].nunique() > 1 and pair["b"].nunique() > 1:
            rho = float(pair["a"].rank().corr(pair["b"].rank()))
            add(name, "Spearman ρ", rho, abs(rho), correlation_p(rho, len(pair)), len(pair))
    for name in (c for c in frame.groups if c != target):
        if kind == "numeric":
            compare_groups(name, frame.split(name, target))
        elif test := association(pd.crosstab(frame.df[target], frame.df[name]).to_numpy()):
            add(name, "Cramér's V", test["v"], test["v"], test["p"], test["n"])
    if not rows:
        raise OpError(f"No other column has enough values to be compared with {target}.")
    for row, adjusted in zip(rows, adjust(p_values)):
        row["p_adjusted"] = adjusted
    rows.sort(key=lambda row: (row["built_in"] == "yes", -row["size"]))
    for row in rows:
        row["strength"] = "strong" if row["size"] >= .6 else "moderate" if row["size"] >= .35 else "weak"
    shown = rows[:p.get("top_n", 15)]
    plotted = [row for row in shown if row["built_in"] == "no"][:10][::-1]
    columns = ["variable", "measure", "value", "strength", "p_adjusted", "n", "built_in"]
    notes = ["Values describe how columns move together in this file. They do not show what causes what.",
             "Spearman ρ ranges from −1 to 1; ε² and Cramér's V from 0 to 1. p-values are Benjamini-Hochberg adjusted.",
             "The chart puts |ρ|, √ε² and V on one 0 to 1 axis to order them; they are not exactly equivalent.",
             *frame.sample_note()]
    if any(row["built_in"] == "yes" for row in shown):
        notes.append(f"Rows marked built in are calculated from {target}, or {target} from them, and are listed last.")
    figure = {"data": [{"type": "bar", "orientation": "h", "y": [r["variable"] for r in plotted], "x": [r["size"] for r in plotted],
                        "text": [r["measure"] for r in plotted], "marker": {"color": "#1f5f8b"}}],
              "layout": {"title": {"text": f"Association with {target}"}, "xaxis": {"title": {"text": "Strength (0 to 1)"}, "range": [0, 1]},
                         "yaxis": {"automargin": True}, "margin": {"t": 50}}}
    return clean({"title": f"What is associated with {target}", "total_results": len(rows), "notes": notes,
                  "facts": {"target": target, "columns_compared": len(rows)}, **({"figure": safe_figure(figure)} if plotted else {}),
                  "table": {"columns": columns, "rows": [{k: row[k] for k in columns} for row in shown]}})


def suggestions(ov: dict) -> list[str]:
    """Starter questions that fit this file and that the local planner can answer."""
    info = ov.get("column_info", [])
    numeric = [c for c in info if c["kind"] == "numeric" and c.get("unique", 0) > 1]
    main = next((c["name"] for c in numeric if c.get("derived_from")), None) or next((c["name"] for c in numeric), None)
    other = next((c["name"] for c in numeric if c["name"] != main), None)
    groups = [c["name"] for c in info if c["kind"] in ("categorical", "boolean") and 1 < c.get("unique", 0) <= MAX_LEVELS
              and c["unique"] < ov.get("rows", 0)]  # a label that never repeats, such as a name, groups nothing
    dates = ov.get("kinds", {}).get("datetime", [])
    ideas = ["Analyse this dataset and tell me the most interesting insights"]
    if ov.get("missing_cells"):
        ideas.append("Which columns have the most missing values?")
    if main and (other or groups) and ov.get("rows", 0) >= 10:  # fewer rows cannot be compared
        ideas.append(f"What factors are associated with {main}?")
    if main and groups:
        ideas.append(f"Average {main} by {groups[0]}")
    if main and dates:
        ideas.append(f"Show monthly trend of {main} by {dates[0]}")
    if main:
        ideas.append(f"Show a histogram of {main}")
    if groups:
        ideas.append(f"Show a bar chart of {groups[0]}")
    ideas.append("Dataset overview")
    return list(dict.fromkeys(ideas))[:6]
