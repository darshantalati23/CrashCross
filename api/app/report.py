"""Session exports, generated from what was actually computed: HTML, JSON and a CSV bundle (ZIP).

The automatic EDA report, which needs no earlier analysis, is built in eda_report.py.
"""

from __future__ import annotations

import csv
import html
import io
import json
import zipfile
from collections.abc import Iterator
from datetime import datetime, timezone

import pandas as pd

from .cleaning import preparation, public as public_cleaning
from .scope import public as public_scope
from .sessions import Session
from .svg import render
from .util import clean

PLOTLY_CDN = "https://cdn.plot.ly/plotly-2.35.2.min.js"


def json_for_script(obj) -> str:
    """JSON that is safe inside an HTML <script> element: no '</script>', '<!--', '&' or line separators."""
    out = json.dumps(obj, default=str)
    return "".join(_SCRIPT_ESCAPES.get(ch, ch) for ch in out)


# Characters replaced by their JSON unicode escapes (backslash + u + 4 hex digits); JSON.parse and
# JavaScript object literals decode them back to the original text.
_SCRIPT_ESCAPES = {ch: chr(92) + f"u{ord(ch):04x}" for ch in ("<", ">", "&", chr(0x2028), chr(0x2029))}


def _esc(v) -> str:
    return html.escape("" if v is None else str(v))


def _fmt(v, *, identifier: bool = False) -> str:
    if identifier:
        return _esc(int(v) if isinstance(v, float) and v.is_integer() else v)
    if isinstance(v, float):
        return f"{v:,.4g}" if abs(v) < 1e6 else f"{v:,.0f}"
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}"
    return _esc(v)


def _table(columns: list[str], rows: list[dict], limit: int = 50, *, identifiers: set[str] | None = None,
           rest: str = "the full table is in the CSV bundle") -> str:
    head = "".join(f"<th>{_esc(c)}</th>" for c in columns)
    identifiers = identifiers or set()
    body = "".join("<tr>" + "".join(f"<td>{_fmt(r.get(c), identifier=c in identifiers)}</td>" for c in columns) + "</tr>" for r in rows[:limit])
    more = f"<p class='muted'>Showing {limit} of {len(rows)} rows; {rest}.</p>" if len(rows) > limit else ""
    return f"<div class='tw'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>{more}"


def source_rows(source: dict) -> dict[str, str]:
    """Where a catalogue dataset came from, as report rows."""
    return {"Public dataset": source["title"], "Variant": source["variant"], "Licence": source["licence"],
            "Citation": source["citation"], "Source page": source.get("page") or "none (written for EDAgent)",
            "File SHA-256": source["sha256"]}


def _bodies(record: dict) -> list[dict]:
    """The computed results of one saved record: a chart, or the step(s) of a chat answer."""
    return [record.get("result", record), *record.get("more_results", [])]


def _body_html(res: dict, figure_id: str, ov: dict, schema_version) -> str:
    parts = []
    if res.get("figure"):
        # The static drawing stays unless Plotly loads and replaces it with the interactive chart.
        parts.append(f"<div class='fig' id='{figure_id}'>{render(res['figure'], res.get('title'))}</div>"
                     f"<script>window.__figs=window.__figs||[];window.__figs.push(['{figure_id}',{json_for_script(res['figure'])}]);</script>")
    for n in res.get("notes") or []:
        parts.append(f"<p class='muted'>{_esc(n)}</p>")
    if res.get("facts"):
        parts.append(_table(["measure", "value"], [{"measure": k, "value": v} for k, v in res["facts"].items()]))
    if res.get("table"):
        roles = res.get("column_roles", {c["name"]: c["kind"] for c in ov["column_info"]})
        ids = {name for name, role in roles.items() if role == "identifier"} if res.get("operation") in ("lookup_rows", "rank") else set()
        parts.append(_table(res["table"]["columns"], res["table"]["rows"], identifiers=ids))
    evidence = {k: res[k] for k in ("operation", "params", "spec", "evidence", "resolution") if k in res}
    if evidence:
        evidence["schema_version"] = schema_version
        parts.append(f"<details><summary>Computation details</summary><pre>{_esc(json.dumps(evidence, indent=2))}</pre></details>")
    return "".join(parts)


def preparation_html(s: Session) -> str:
    """What was changed before the analysis, so that cleaned data is never mistaken for the file as imported."""
    steps = preparation(s)
    if not steps:
        return ""
    before = s.cleaning.original
    return (f"<p><b>These figures describe cleaned data, not the file as imported</b> ({before['rows']:,} rows × "
            f"{before['columns']} columns then, {s.overview['rows']:,} × {s.overview['columns']} now). Changes applied, in order:</p>"
            "<ol>" + "".join(f"<li>{_esc(title)}</li>" for title in steps) + "</ol>"
            "<p class='muted'>Results saved before a change keep the figures of the earlier data until recomputed.</p>")


def html_report(s: Session) -> str:
    ov = s.overview
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    parts: list[str] = []
    parts.append(f"<h1>EDAgent analysis report</h1><p class='muted'>Dataset <b>{_esc(s.filename)}</b> ({_esc(s.file_format)}) · generated {now}. "
                 "Findings and tables were generated by the EDAgent backend. An AI provider may have selected the operation.</p>")
    if s.source:
        parts.append(_table(["setting", "value"], [{"setting": k, "value": v} for k, v in source_rows(s.source).items()]))
    if s.scope:
        parts.append(f"<p><b>Global filters at export:</b> {_esc(s.scope['description'])} ({s.scope['rows']:,} of "
                     f"{s.scope['total_rows']:,} rows). Each result notes the filters it was computed under.</p>")
    parts.append(preparation_html(s))
    parts.append("<h2>1. Dataset overview</h2>")
    parts.append(_table(["measure", "value"], [
        {"measure": "Rows", "value": ov["rows"]}, {"measure": "Columns", "value": ov["columns"]},
        {"measure": "Exact duplicate rows", "value": ov["duplicate_rows"]}, {"measure": "Rows with no missing values", "value": ov["complete_rows"]},
        {"measure": "Missing cells", "value": ov["missing_cells"]}]))
    if s.notes:
        parts.append("<ul>" + "".join(f"<li>{_esc(n)}</li>" for n in s.notes) + "</ul>")
    if s.details:
        parts.append(f"<details><summary>Import audit</summary><pre>{_esc(json.dumps(s.details, indent=2))}</pre></details>")
    parts.append("<h2>2. Columns</h2>")
    parts.append(_table(["name", "kind", "dtype", "missing", "missing_percent", "unique"], ov["column_info"], 500))
    parts.append("<h2>3. Quality checks</h2>")
    if ov["warnings"]:
        parts.append("<ul>" + "".join(f"<li><b>{_esc(w['column'] or 'Dataset')}</b> — {_esc(w['message'])}</li>" for w in ov["warnings"]) + "</ul>")
    else:
        parts.append("<p>No quality warnings were raised by the automatic checks.</p>")
    parts.append("<h2>4. Results</h2>")
    if not s.results:
        parts.append("<p class='muted'>No charts or chat answers were created in this session.</p>")
    for i, r in enumerate(s.results, 1):
        bodies = _bodies(r)
        title = bodies[0].get("title") or r.get("question") or "Result"
        parts.append(f"<section class='res'><h3>4.{i} {_esc(title)}</h3>")
        if r.get("question"):
            parts.append(f"<p><b>Question:</b> {_esc(r['question'])}</p>")
        if r.get("explanation"):
            label = "Earlier AI explanation" if r.get("explanation_source") == "ai" else "Computed findings"
            parts.append(f"<p class='expl'><span class='tag'>{label}</span> {_esc(r['explanation'])}</p>")
        if r.get("interpretation"):
            parts.append(f"<p class='expl'><span class='tag'>AI interpretation</span> {_esc(r['interpretation'])}</p>")
        for step, res in enumerate(bodies, 1):
            if step > 1:
                parts.append(f"<h4>{_esc(res.get('title') or f'Step {step}')}</h4>")
            parts.append(_body_html(res, f"fig{i}_{step}", ov, r.get("schema_version")))
        parts.append("</section>")
    style = """body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#1c2430;line-height:1.5}
h1{font-family:Georgia,serif}h2{border-bottom:1px solid #ddd;padding-bottom:.25rem;margin-top:2rem}.muted{color:#6b7280;font-size:.9rem}
table{border-collapse:collapse;font-size:.85rem;margin:.5rem 0}th,td{border:1px solid #e5e7eb;padding:.25rem .5rem;text-align:left}th{background:#f3f4f6}
.tw{overflow-x:auto}.res{border:1px solid #e5e7eb;border-radius:8px;padding:.5rem 1rem;margin:1rem 0}.fig{min-height:300px}.fig svg{width:100%;height:auto}
.tag{display:inline-block;background:#e7f0f7;color:#164766;border-radius:4px;padding:0 .4rem;font-size:.75rem;margin-right:.25rem}
@media print{.fig{page-break-inside:avoid}}"""
    # The drawing library is fetched only by reports that hold a chart; without it the static drawings remain.
    script = (f"<script src='{PLOTLY_CDN}'></script><script>(window.__figs||[]).forEach(function(f){{"
              "if(!window.Plotly)return;var box=document.getElementById(f[0]);box.textContent='';box.style.height='380px';"
              "Plotly.newPlot(box,f[1].data,f[1].layout,{displaylogo:false,responsive:true});});</script>"
              if any(res.get("figure") for r in s.results for res in _bodies(r)) else "")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>EDAgent report — {_esc(s.filename)}</title><style>{style}</style></head><body>{''.join(parts)}{script}</body></html>")


def results_json(s: Session) -> str:
    columns = [{k: v for k, v in column.items() if k not in ("sample", "top_values")} for column in s.overview["column_info"]]
    overview = {**s.overview, "column_info": columns}
    return json.dumps(clean({"filename": s.filename, "format": s.file_format, "source": s.source, "overview": overview, "notes": s.notes,
                             "import_audit": s.details, "schema_version": s.schema_version, "global_filters": public_scope(s.scope),
                             "data_version": s.data_version, "data_preparation": preparation(s),
                             "results": s.results, "exported": datetime.now(timezone.utc).isoformat()}), indent=2, default=str)


def _csv(columns: list[str], rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([_spreadsheet_cell(v) for v in columns])
    for r in rows:
        vals = []
        for c in columns:
            v = r.get(c)
            vals.append(_spreadsheet_cell(v))
        w.writerow(vals)
    return buf.getvalue()


def _spreadsheet_cell(value) -> str:
    text = "" if value is None else str(value)
    candidate = text.lstrip()
    if (text.startswith(("\t", "\r", "\n")) or candidate.startswith(("=", "+", "-", "@"))) and not _is_number(candidate):
        return "'" + text
    return text


CSV_CHUNK = 5000


def cleaned_csv(df: pd.DataFrame) -> Iterator[bytes]:
    """The working data as CSV, written a few thousand rows at a time. Text that a spreadsheet would
    read as a formula is prefixed with an apostrophe; numbers are written in full."""
    forms = {}
    for column in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[column]):  # one format for the whole column
            dates = df[column].dropna()
            forms[column] = "%Y-%m-%d" if (dates == dates.dt.normalize()).all() else "%Y-%m-%dT%H:%M:%S"
    text = [c for c in df.columns if df[c].dtype == object or isinstance(df[c].dtype, (pd.StringDtype, pd.CategoricalDtype))]
    header = [_spreadsheet_cell(c) for c in df.columns]
    for start in range(0, len(df) or 1, CSV_CHUNK):
        part = df.iloc[start:start + CSV_CHUNK].copy()
        for column, form in forms.items():
            part[column] = part[column].dt.strftime(form)
        for column in text:
            part[column] = part[column].astype("object").map(_spreadsheet_cell, na_action="ignore")
        yield part.to_csv(index=False, header=header if start == 0 else False, lineterminator="\n").encode("utf-8")


def history_json(s: Session) -> str:
    """The confirmed changes with every parameter needed to repeat them on the same file."""
    c = s.cleaning
    source = {k: s.source[k] for k in ("id", "version", "sha256", "title", "licence")} if s.source else None
    return json.dumps(clean({
        "format": "edagent.cleaning-history", "version": 1, "exported": datetime.now(timezone.utc).isoformat(),
        "dataset": {"filename": s.filename, "format": s.file_format, "sha256": s.checksum, "library": source,
                    "date_formats": (c.source if c else s.df).attrs.get("date_formats", {})},
        "original": c.original if c else None,
        "current": {"rows": s.overview["rows"], "columns": s.overview["columns"]},
        "batches": [{"applied": item["at"], "titles": item["titles"], "steps": item["steps"]} for item in (c.history if c else [])],
    }), indent=2, ensure_ascii=False)


def _is_number(v: str) -> bool:
    try:
        float(v)
        return True
    except ValueError:
        return False


def bundle_zip(s: Session) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.html", html_report(s))
        z.writestr("results.json", results_json(s))
        z.writestr("columns.csv", _csv(["name", "kind", "dtype", "missing", "missing_percent", "unique"], s.overview["column_info"]))
        for i, r in enumerate(s.results, 1):
            for step, res in enumerate(_bodies(r), 1):
                if res.get("table"):
                    number = f"{i:02d}" if step == 1 else f"{i:02d}_{step}"
                    z.writestr(f"tables/{number}_{(res.get('operation') or res.get('kind') or 'result')}.csv",
                               _csv(res["table"]["columns"], res["table"]["rows"]))
    return buf.getvalue()
