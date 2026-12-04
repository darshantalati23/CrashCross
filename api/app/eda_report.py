"""The automatic EDA report: computed from the rows in view, readable offline and printable.

It needs no AI provider and no earlier analysis. Findings are the same evidence objects that answer
"key insights" in chat (eda.analyse). Charts are static SVG, so the file runs no script and loads
nothing from the network; the browser's Print command turns it into a PDF.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd

from .charts import ChartError, build_chart
from .eda import analyse, unusual_values
from .ingest import DATE_FORMATS, analysis_view
from .profile import build_overview
from .report import _esc, _table
from .svg import render
from .util import clean

# Per depth: charts attached to findings, summary histograms, summary bar charts, listed key insights.
DEPTHS = {"quick": (6, 3, 2, 5), "detailed": (20, 8, 6, 10)}
SECTIONS = {"summary": "Executive summary", "overview": "Dataset overview", "quality": "Data quality",
            "distributions": "Distributions", "relationships": "Relationships", "groups": "Group comparisons",
            "trends": "Trends over time", "outliers": "Outliers", "statistics": "Statistical findings",
            "insights": "Key insights", "limitations": "Limitations", "conclusions": "Conclusions",
            "reproducibility": "Reproducibility"}
_SECTION_OF = {"quality": "quality", "distribution": "distributions", "relationship": "relationships",
               "group": "groups", "temporal": "trends", "outlier": "outliers"}
_NOWHERE_ELSE = "only the first rows are shown here"

_STYLE = """body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#1c2430;line-height:1.5}
h1,h2{font-family:Georgia,serif}h2{border-bottom:1px solid #d9d6cc;padding-bottom:.25rem;margin-top:2.2rem}h3{font-size:1rem;margin-bottom:.2rem}
nav ol{columns:2;font-size:.9rem}a{color:#164766}.muted{color:#6b7280;font-size:.85rem}.caveat{color:#8a4b14;font-size:.85rem}
table{border-collapse:collapse;font-size:.8rem;margin:.5rem 0;min-width:50%}th,td{border:1px solid #e5e7eb;padding:.25rem .45rem;text-align:left;vertical-align:top;overflow-wrap:anywhere}
th{background:#f3f4f6}.tw{overflow-x:auto}figure{margin:1rem 0}svg{width:100%;height:auto}figcaption{font-size:.8rem;color:#4b5563}
.finding{border-left:3px solid #1f5f8b;padding-left:.9rem;margin:1.2rem 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.75rem}
.tag{display:inline-block;background:#e7f0f7;color:#164766;border-radius:4px;padding:0 .4rem;font-size:.75rem}
@page{size:A4;margin:14mm}
@media print{body{margin:0;padding:0;max-width:none;font-size:10pt}nav{display:none}h2,h3{break-after:avoid}figure,tr,.finding{break-inside:avoid}
thead{display:table-header-group}.tw{overflow:visible}a{color:inherit;text-decoration:none}th,.tag{-webkit-print-color-adjust:exact;print-color-adjust:exact}}"""


class _Figures:
    """Draws the report's charts, once each, and keeps every specification for reproduction."""

    def __init__(self, df: pd.DataFrame):
        self.df, self.specs, self.numbers = df, [], {}

    def draw(self, spec: dict) -> str:
        key = json.dumps(spec, sort_keys=True, default=str)
        if key in self.numbers:
            return f"<p class='muted'>See Figure {self.numbers[key]}.</p>"
        # A split bar chart allows few colours; with the two columns swapped it may still fit.
        attempts = [spec, {**spec, "x": spec["color"], "color": spec["x"]}] if spec.get("color") else [spec]
        for attempt in attempts:
            try:
                chart = build_chart(self.df, attempt)
            except ChartError:
                continue
            drawing = render(chart["figure"], chart["title"])
            if not drawing:
                break
            self.specs.append(chart["spec"])
            self.numbers[key] = number = len(self.specs)
            return (f"<figure>{drawing}<figcaption><b>Figure {number}.</b> {_esc(chart['title'])}. "
                    f"{_esc(' '.join(chart['notes']))}</figcaption></figure>")
        return ""


def _p(value: float) -> str:
    return "p &lt; 0.001" if value < .001 else f"p = {value:.3f}"


def _list(items: list[str], tag: str = "ul") -> str:
    """A list of already-escaped HTML items."""
    return f"<{tag}>" + "".join(f"<li>{item}</li>" for item in items) + f"</{tag}>" if items else ""


def _link(finding: dict) -> str:
    return f"<a href='#{finding['id']}'>{finding['id']}</a>"


def _finding_html(finding: dict, figures: _Figures, charted: set[str]) -> str:
    adjusted = f" Adjusted {_p(finding['p_adjusted'])}." if "p_adjusted" in finding else ""
    parts = [f"<article class='finding' id='{finding['id']}'><h3><span class='tag'>{finding['id']}</span> {_esc(finding['title'])}</h3>",
             f"<p>{_esc(finding['summary'])}</p>",
             f"<p class='muted'>Method: {_esc(finding['method'])}. Based on {_esc(finding['population'])}.{adjusted}</p>"]
    if finding["table"]:
        parts.append(_table(finding["table"]["columns"], finding["table"]["rows"], 12, rest=_NOWHERE_ELSE))
    if finding["id"] in charted:
        parts.append(figures.draw(finding["chart"]))
    if finding["caveats"]:
        parts.append(f"<p class='caveat'>{_esc(' '.join(finding['caveats']))}</p>")
    return "".join(parts) + "</article>"


# ---- charts and descriptive tables ----------------------------------------------------------------
def _histogram(values: pd.Series, name: str) -> dict:
    """Bins that suit the column: one per value for an integer range the rows can fill, otherwise about √n."""
    x = pd.to_numeric(values, errors="coerce").dropna()
    if len(x) and (x == x.round()).all() and x.max() - x.min() <= min(30, max(10, 2 * len(x) ** .5)):
        return {"chart_type": "histogram", "x": name, "bin_width": 1}
    return {"chart_type": "histogram", "x": name, "bins": min(30, max(5, round(len(x) ** .5)))}

def _numeric_rows(view: pd.DataFrame, ov: dict) -> tuple[list[dict], list[dict]]:
    """Summary statistics and unusual-value counts for every numeric column."""
    summary, unusual = [], []
    for c in (c for c in ov["column_info"] if c["kind"] == "numeric"):
        x = pd.to_numeric(view[c["name"]], errors="coerce").dropna().astype(float)
        if not len(x):
            continue
        q1, median, q3 = x.quantile([.25, .5, .75])
        summary.append({"column": c["name"], "values": len(x), "missing": c["missing"], "mean": x.mean(), "std dev": x.std(),
                        "min": x.min(), "Q1": q1, "median": median, "Q3": q3, "max": x.max()})
        far = unusual_values(x)
        outside = x[(x < q1 - 1.5 * (q3 - q1)) | (x > q3 + 1.5 * (q3 - q1))]
        unusual.append({"column": c["name"], "values": len(x), "robust z above 3.5": "not assessed" if far is None else len(far),
                        "outside 1.5×IQR": len(outside), "lowest outside": outside.min() if len(outside) else None,
                        "highest outside": outside.max() if len(outside) else None})
    return clean(summary), clean(unusual)


def _category_rows(view: pd.DataFrame, ov: dict) -> list[dict]:
    rows = []
    for c in (c for c in ov["column_info"] if c["kind"] in ("categorical", "boolean")):
        counts = view[c["name"]].value_counts()
        if not len(counts):
            continue
        repeats = c["unique"] <= counts.sum() / 2  # with nearly distinct labels, naming a "most frequent" one says nothing
        rows.append({"column": c["name"], "distinct": c["unique"], "missing": c["missing"],
                     "most frequent": str(counts.index[0]) if repeats else "mostly different values",
                     "count": int(counts.iloc[0]) if repeats else None,
                     "share %": 100 * counts.iloc[0] / counts.sum() if repeats else None})
    return clean(rows)


# ---- sections -------------------------------------------------------------------------------------
def _executive(ov: dict, report: dict, scope: dict | None, objective: str | None) -> str:
    cells = ov["rows"] * ov["columns"]
    filtered = (f", those passing the filter “{scope['description']}” ({scope['rows']:,} of {scope['total_rows']:,})" if scope else "")
    items = [_esc(f"{ov['rows']:,} rows and {ov['columns']} columns were analysed{filtered}."),
             _esc(f"{100 * ov['missing_cells'] / cells if cells else 0:.1f}% of cells are empty and "
                  f"{ov['duplicate_rows']:,} rows are exact duplicates.")]
    if objective:
        named = ", ".join(report["focus"])
        if not named:
            focus = "it names no column of this file, so findings are ranked by strength only"
        elif any(set(report["focus"]) & set(f["columns"]) for f in report["findings"]):
            focus = f"findings involving {named} are ranked first"
        else:
            focus = f"no finding involving {named} passed the reporting thresholds"
        items.append(_esc(f"Objective: “{objective}” — {focus}."))
    top = report["findings"][:3]
    items += [f"<b>{_esc(f['title'])}.</b> {_esc(f['summary'])} ({_link(f)})" for f in top]
    if not top:
        items.append("No finding passed the reporting thresholds.")
    return _list(items)


def _conclusions(findings: list[dict]) -> str:
    """Closing remarks assembled only from the findings, with a concrete next check for each kind."""
    if not findings:
        return ("<p>No quality problem or material pattern passed the thresholds. That does not show there is none: "
                "small groups, rare values and relationships that are not monotonic can be missed.</p>")
    patterns = [f for f in findings if f["section"] != "quality"]
    parts = []
    if patterns:
        parts.append(f"<p>The highest-ranked pattern is <b>{_esc(patterns[0]['title'])}</b> ({_link(patterns[0])}): "
                     f"{_esc(patterns[0]['summary'])}</p>")
    checks = {"quality": "Resolve or explain the data-quality item “{title}” before relying on affected results",
              "outlier": "Check the values behind “{title}” against the source records",
              "distribution": "Choose summaries that suit the shape reported in “{title}”",
              "group": "For “{title}”, check whether the groups differ in other ways that could explain the gap",
              "relationship": "Treat “{title}” as a lead to investigate, not as evidence of cause",
              "temporal": "For “{title}”, check that the first and last periods are complete"}
    steps, seen = [], set()
    for f in findings:
        if f["section"] not in seen:
            seen.add(f["section"])
            steps.append(f"{_esc(checks[f['section']].format(title=f['title']))} ({_link(f)}).")
    return "".join(parts) + "<p>Suggested next checks:</p>" + _list(steps, "ol")


def build_report(df: pd.DataFrame, overview: dict, *, filename: str, file_format: str, depth: str = "quick",
                 objective: str | None = None, scope: dict | None = None, notes: list[str] = ()) -> str:
    """A complete HTML document. `df` and `overview` are the session's rows under the global filters."""
    finding_charts, histograms, bars, insights = DEPTHS[depth]
    view = analysis_view(df)
    ov = overview if len(view) == overview["rows"] else build_overview(view)
    report = analyse(view, ov, depth=depth, objective=objective)
    findings = report["findings"] = [{**f, "id": f"F{i}"} for i, f in enumerate(report["findings"], 1)]
    charted = {f["id"] for f in [f for f in findings if f["chart"]][:finding_charts]}
    figures = _Figures(view)
    body: dict[str, list[str]] = {key: [] for key in SECTIONS}

    # Sections are filled in document order, so figures are numbered as they are read.
    def add_findings(section: str) -> None:
        body[section] += [_finding_html(f, figures, charted) for f in findings if _SECTION_OF[f["section"]] == section]

    body["summary"].append(_executive(ov, report, scope, objective))

    body["overview"].append(_table(["measure", "value"], [
        {"measure": "Rows analysed", "value": ov["rows"]}, {"measure": "Columns", "value": ov["columns"]},
        {"measure": "Rows with no missing values", "value": ov["complete_rows"]}, {"measure": "Missing cells", "value": ov["missing_cells"]},
        {"measure": "Exact duplicate rows", "value": ov["duplicate_rows"]}]))
    body["overview"].append(_table(["name", "role", "dtype", "missing", "missing_percent", "unique", "role_reason"],
                                   ov["column_info"], 300, rest=_NOWHERE_ELSE))

    if notes:
        body["quality"].append("<p>Noted while reading the file:</p>" + _list([_esc(n) for n in notes]))
    warnings = [f"<b>{_esc(w['column'] or 'Dataset')}</b> — {_esc(w['message'])}" for w in ov["warnings"]]
    body["quality"].append(_list(warnings) or "<p>The automatic checks raised no quality warnings.</p>")
    if ov["missing_cells"]:
        body["quality"].append(figures.draw({"chart_type": "missing"}))
    add_findings("quality")

    summary, unusual = _numeric_rows(view, ov)
    categories = _category_rows(view, ov)
    if summary:
        body["distributions"].append("<h3>Numeric columns</h3>" + _table(list(summary[0]), summary, 60, rest=_NOWHERE_ELSE))
    if categories:
        body["distributions"].append("<h3>Categories</h3>" + _table(list(categories[0]), categories, 60, rest=_NOWHERE_ELSE))
    # Columns the objective names are charted first.
    first = lambda names: sorted(names, key=lambda name: name not in report["focus"])
    body["distributions"] += [figures.draw(_histogram(view[name], name))
                              for name in first([row["column"] for row in summary])[:histograms]]
    small = [row["column"] for row in categories if 1 < row["distinct"] <= 20]
    body["distributions"] += [figures.draw({"chart_type": "bar", "x": name}) for name in first(small)[:bars]]
    add_findings("distributions")

    numeric = first([row["column"] for row in summary])[:12]
    if len(numeric) > 1:
        body["relationships"].append(figures.draw({"chart_type": "heatmap", "columns": numeric}))
    for section in ("relationships", "groups", "trends"):
        add_findings(section)

    if unusual:
        body["outliers"].append(_table(list(unusual[0]), unusual, 60, rest=_NOWHERE_ELSE)
                                + "<p class='muted'>An unusual value is a prompt to check it, not proof of an error.</p>")
    add_findings("outliers")

    tested = [f for f in findings if f["section"] in ("relationship", "group", "temporal")]
    body["statistics"].append(f"<p>{report['tests']:,} tests were run across column pairs, group comparisons and trends. A result is "
                              "reported only when its effect is material and, where a p-value applies, it survives adjustment for "
                              "all of those tests.</p>")
    if tested:
        body["statistics"].append(_table(["finding", "columns", "method", "result", "adjusted p", "based on"], [
            {"finding": f["id"], "columns": " × ".join(f["columns"]), "method": f["method"], "result": f["summary"],
             "adjusted p": f"{f['p_adjusted']:.3g}" if "p_adjusted" in f else "not computed", "based on": f["population"]}
            for f in tested], 60, rest=_NOWHERE_ELSE))
    else:
        body["statistics"].append("<p>No tested relationship passed the thresholds.</p>")

    body["insights"].append(_list([f"<b>{_esc(f['title'])}</b> — {_esc(f['summary'])} ({_link(f)})" for f in findings[:insights]], "ol")
                            or "<p>No finding passed the reporting thresholds.</p>")
    if report["total"] > len(findings):
        body["insights"].append(f"<p class='muted'>{len(findings)} of {report['total']} findings are included in this report.</p>")

    limits = [*report["limitations"],
              "The report is produced from the file alone; it does not know how the data were collected or what the columns mean.",
              *(scope["notes"] if scope else [])]
    body["limitations"].append(_list([_esc(item) for item in dict.fromkeys(limits)]))

    body["conclusions"].append(_conclusions(findings))

    settings = {"File": f"{filename} ({file_format})", "Depth": depth, "Objective": objective or "none",
                "Global filters": scope["description"] if scope else "none", "Rows analysed": f"{ov['rows']:,}",
                "Dates read as": ", ".join(f"{c}: {DATE_FORMATS[o]}" for c, o in df.attrs.get("date_formats", {}).items()) or "detected",
                "Roles set by you": ", ".join(c["name"] for c in ov["column_info"] if c["role_source"] == "user") or "none",
                "Reporting thresholds": "|r| or |ρ| ≥ 0.4; ε² ≥ 0.06 or |rank-biserial| ≥ 0.3; Cramér's V ≥ 0.25; adjusted p < 0.05",
                "Random sampling": "fixed seed 0"}
    body["reproducibility"].append(_table(["setting", "value"], [{"setting": k, "value": v} for k, v in settings.items()]))
    if figures.specs:
        body["reproducibility"].append("<p>Chart specifications, in figure order:</p>" + _list(
            [f"<code>{_esc(json.dumps(spec, ensure_ascii=False, default=str))}</code>" for spec in figures.specs], "ol"))

    empty = {"relationships": "No relationship between columns was both strong and clear of chance after adjustment.",
             "groups": "No difference between categories was both material and clear of chance after adjustment.",
             "trends": "No consistent trend over time was found, or the file has no date column.",
             "outliers": "There is no numeric column to check for unusual values.",
             "distributions": "There is no numeric or categorical column to summarise."}
    sections, contents = [], []
    for number, (key, title) in enumerate(SECTIONS.items(), 1):
        content = "".join(body[key]) or f"<p>{empty[key]}</p>"
        contents.append(f"<a href='#{key}'>{title}</a>")
        sections.append(f"<section id='{key}'><h2>{number}. {title}</h2>{content}</section>")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            # Nothing may be fetched or executed, whatever the uploaded file contains.
            "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            f"<title>EDA report — {_esc(filename)}</title><style>{_STYLE}</style></head><body>"
            f"<h1>Exploratory data analysis</h1><p class='muted'><b>{_esc(filename)}</b> · {depth} report · generated {now}. "
            "Every number was computed by EDAgent; no AI provider was used.</p>"
            f"<nav aria-label='Contents'>{_list(contents, 'ol')}</nav>{''.join(sections)}</body></html>")
