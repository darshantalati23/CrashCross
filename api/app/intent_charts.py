"""The local planner's charts and value bands, and follow-ups that change the chart under discussion."""

from __future__ import annotations

import re
from typing import NamedTuple

from . import bins as banding
from .conditions import Restriction, restrict
from .intent_slots import (
    _BAND_WORDS, _CHART_NOUNS, _COUNTING, _INTERVALS, adding, _aggregates, _binning, _chart_type,
    _choose_column, _groups, _labels, _measures, merge, outside_names, _paired, split_columns, top_count)
from .memory import Memory
from .plans import clarify, decline, plan, step
from .reading import Reading

_COLOURS = ("red", "blue", "green", "orange", "purple", "teal", "grey", "gray", "black", "pink", "brown", "yellow", "navy")


def _chart_options(r: Reading) -> dict:
    """Styling and layout choices shared by new charts and changes to the previous one."""
    options: dict = _binning(r)
    text = r.low.replace("trend line", "trendline")
    colour = re.search(r"\b(?:colou?r\w*|make|turn|paint)\b[^.]*?\b(" + "|".join(_COLOURS) + r")\b|(#[0-9a-f]{6})\b", r.text.casefold())
    if colour:
        options["colour"] = colour[1] or colour[2]
        r.consume_words(options["colour"])
    if re.search(r"\b(?:100%|percent(?:age)?) (?:stacked )?bar|\bstacked (?:to )?(?:100|percent)", text):
        options["barmode"] = "percent"
    elif re.search(r"\bstack(?:ed)?\b", text):
        options["barmode"] = "stack"
    elif re.search(r"\bgrouped\b|\bside by side\b", text):
        options["barmode"] = "group"
    if re.search(r"\btrendline\b|\bline of best fit\b|\bregression line\b", text):
        options["trendline"] = True
    if re.search(r"\bascending\b", text):
        options["sort"] = "ascending"
    elif re.search(r"\bdescending\b", text):
        options["sort"] = "descending"
    title = re.search(r"\btitled?\s+(?:it\s+)?[\"“']([^\"”']{1,100})[\"”']", r.text, re.I)
    if title:
        options["title"] = title[1]
        for i, word in enumerate(r.words):
            if word.start >= title.start(1) - 1 and word.end <= title.end(1) + 1:
                r.used[i] = True
    return options


def _axes(r: Reading) -> dict:
    """Columns placed on a named axis: "Midsem on the x axis", "y axis Total" or "Quiz on x"."""
    placed = {}
    for i, word in enumerate(r.words):
        joined = word.key in ("x-axis", "y-axis")
        spelled = word.key in ("x", "y") and i + 1 < len(r.words) and r.words[i + 1].key == "axis"
        before = i
        while before and r.words[before - 1].key in ("the", "its", "a"):
            before -= 1
        bare = word.key in ("x", "y") and before and r.words[before - 1].key == "on"
        if not (joined or spelled or bare):
            continue
        end = i + (2 if spelled else 1)
        if before and r.words[before - 1].key in ("on", "along", "as", "for", "in"):  # the column came first
            near = [c for at, c in sorted(r.columns) if at < i][-1:]
        else:
            near = [c for at, c in sorted(r.columns) if at >= end][:1]
        if near:
            placed[word.key[0]] = near[0]
            r.consume(i, end)
            r.consume_words("along")
    return placed


def _time_interval(r: Reading) -> str | None:
    text = outside_names(r)
    # "average daily rentals by month" groups by month: "daily" only describes what is averaged, so "by month" wins.
    # "per day of the week" and "by day type" group by a recurring or other column, never by calendar period.
    match = (re.search(r"\b(?:per|by|each|every) (day|week|month|quarter|year)\b(?! (?:of|type|types|name|number)\b)", text)
             or re.search(r"(?<!\baverage )(?<!\bavg )(?<!\bmean )(?<!\bmedian )(?<!\btypical )\b(daily|weekly|monthly|quarterly|yearly|annually)\b", text))
    return _INTERVALS[match[1]] if match else None


def _default_agg(r: Reading, measure: str) -> str:
    asked = _aggregates(r)
    if asked:
        return asked[0]
    if r.has("most", "contributed", "sold", "earns", "earned", "earn") or r.schema.additive(measure):
        return "sum"
    return "mean"


def _bands(r: Reading, memory: Memory) -> dict | None:
    """Counts or summaries per value band: "how many students are in each 10 mark band of Total?"."""
    if not re.search(_BAND_WORDS, outside_names(r)) or _chart_type(r) or r.has(*_CHART_NOUNS):
        return None
    if not (_aggregates(r) or r.search(_COUNTING + r"|\btable\b|\bfrequency\b")):
        return None
    binning = _binning(r)
    where = restrict(r)
    numeric = _measures(r, where)
    if where.problem or not binning or not numeric or len(numeric) > 2:
        return None
    asked = _aggregates(r)
    params: dict = {"column": numeric[0], **binning}
    if len(numeric) == 2:
        if not asked:
            return None
        # "average Attendance per band of Total": the column named after the band word is the one cut up.
        word = next(i for i, key in enumerate(outside_names(r).split(" ")) if re.fullmatch(_BAND_WORDS, key))
        banded = next((c for at, c in sorted(r.columns) if at > word and c in numeric), numeric[-1])
        params.update(column=banded, target=next(c for c in numeric if c != banded), agg=asked[0])
    groups = _groups(r, where, r.schema.categories)
    if groups:
        params["group_by"] = groups[0]
    r.consume_words("frequency")
    return plan(step("bin_counts", **params, **where.params()))


class _Found(NamedTuple):
    """What a chart request names, by role."""
    numeric: list[str]
    groups: list[str]
    dates: list[str]
    interval: str | None


def _inferred_chart(r: Reading, options: dict, over_time: bool, found: _Found) -> str | None:
    """The chart a request describes without naming its type."""
    distribution = r.has("distribution", "distributions")
    if over_time and (found.dates or r.schema.dates):
        return "line"
    if any(k in options for k in banding.KEYS) or (distribution and found.numeric):
        return "histogram"
    if distribution and found.groups:
        return "bar"
    if not r.has(*_CHART_NOUNS) or (r.has("this", "that", "it") and not (found.numeric or found.groups)):
        return None
    return "scatter" if len(found.numeric) >= 2 else "bar" if found.groups else "histogram"


# Each chart family places the named columns in its own way. These return the fields of the chart, or else a
# finished answer: a question about the column that is missing, or None when the request cannot be drawn.
def _heatmap_columns(r: Reading, kind: str, found: _Found, choose) -> dict:
    return {"columns": found.numeric[:15]} if len(found.numeric) >= 2 else {}


def _scatter_columns(r: Reading, kind: str, found: _Found, choose) -> dict | None:
    if len(found.numeric) < 2:
        return clarify("A scatter plot needs two numeric columns. Which two?") if found.numeric else None
    return {"x": found.numeric[0], "y": found.numeric[1], "color": found.groups[0] if found.groups else None}


def _distribution_columns(r: Reading, kind: str, found: _Found, choose) -> dict | None:
    if found.numeric:
        return {"x": found.numeric[0], "color": found.groups[0] if found.groups else None}
    if found.groups and kind == "histogram":  # a histogram of categories is a bar chart of their counts
        return {"chart_type": "bar", "x": found.groups[0]}
    return choose(f"Which column should the {kind} show?", r.schema.numeric, lambda c: {"x": c})


def _box_columns(r: Reading, kind: str, found: _Found, choose) -> dict | None:
    split = found.groups[0] if found.groups else None
    if found.numeric:
        return {"y": found.numeric[0], "x": split}
    return choose(f"Which measurement should the {kind} plot show?", r.schema.numeric,
                  lambda c: {"y": c, **({"x": split} if split else {})})


def _line_columns(r: Reading, kind: str, found: _Found, choose) -> dict | None:
    ordered = [c for c in found.groups if c in r.schema.numeric]  # "line of average alcohol by quality"
    x = found.dates or ordered[:1] or r.schema.dates[:1] or found.numeric[1:2]
    if not x:
        return None
    measures = [c for c in found.numeric if c != x[0]]
    colours = [c for c in found.groups if c != x[0]]
    fields = {"x": x[0], "y": measures[0] if measures else None, "color": colours[0] if colours else None,
              "interval": found.interval}
    if measures and (asked := _aggregates(r)):
        fields["agg"] = asked[0]
    elif measures and found.interval and r.schema.additive(measures[0]):
        fields["agg"] = "sum"  # "monthly revenue" is each month's total, not its average row
        r.notes.append(f"Plotted the total {measures[0]} of each {found.interval}.")
    return fields


def _category_columns(r: Reading, kind: str, found: _Found, choose) -> dict | None:
    """Bar, pie and donut charts: categories along the axis, optionally measured."""
    if not found.groups:
        if found.numeric:
            return {"x": found.numeric[0]}
        return choose(f"Which column should the {kind} chart show?", r.schema.categories, lambda c: {"x": c})
    fields = {"x": found.groups[0]}
    if kind == "bar" and len(found.groups) > 1:
        fields["color"] = found.groups[1]
    if found.numeric:
        # A pie shows parts of a whole, so a measure is summed unless something else was asked.
        default = _default_agg(r, found.numeric[0]) if kind == "bar" else (_aggregates(r) or ["sum"])[0]
        fields.update(y=found.numeric[0], agg=default)
    return fields


def category_split(r: Reading) -> str | None:
    """A pie of how records split between categories asks for their frequencies."""
    for at, column in r.columns:
        if at >= 2 and column in r.schema.categories and [w.key for w in r.words[at - 2:at]] in (
            ["split", "between"], ["split", "among"],
        ) and not r.column_list(r.schema.numeric):
            return column
    return None


_CHART_COLUMNS = {"heatmap": _heatmap_columns, "scatter": _scatter_columns, "histogram": _distribution_columns,
                  "ecdf": _distribution_columns, "box": _box_columns, "violin": _box_columns, "line": _line_columns,
                  "bar": _category_columns, "pie": _category_columns, "donut": _category_columns}


def _placed_axes(r: Reading, kind: str, numeric: list[str]) -> dict:
    """Columns the question put on a named axis, for the charts that have two."""
    axes = _axes(r)
    if kind not in ("scatter", "line", "bar", "box", "violin"):
        return {}
    if kind == "scatter" and len(axes) == 1:  # the other numeric column takes the other axis
        (axis, column), = axes.items()
        axes["y" if axis == "x" else "x"] = next((c for c in numeric if c != column), None)
    return {axis: column for axis, column in axes.items() if column}


def _chart(r: Reading, memory: Memory) -> dict | None:
    kind = _chart_type(r)
    schema = r.schema
    over_time = bool(r.search(r"\bover time\b|\btrend\b|\bchanged? over\b")) or _time_interval(r) is not None
    if not (kind or r.has(*_CHART_NOUNS) or r.has("distribution", "distributions") or over_time
            or re.search(_BAND_WORDS, outside_names(r))):
        return None
    if r.search(_COUNTING) and not kind:
        return None
    options = _chart_options(r)
    top = top_count(r)
    if top:
        options["top_n"] = top[1]
        if top[0] == "bottom":
            options["sort"] = "ascending"
    interval = _time_interval(r)
    where = restrict(r)
    if where.problem:
        return None
    rows = where.params()
    if kind in ("pie", "donut") and (category := category_split(r)):
        return plan(step("chart", chart_type=kind, x=category, agg="count", **options, **rows))
    found = _Found(_measures(r, where), _groups(r, where, _labels(schema)) or _paired(r)[:1],
                   _groups(r, where, schema.dates), interval)
    split = [c for c in split_columns(r, where, fragment=True) if c in schema.numeric]
    # "average alcohol by quality" splits alcohol by quality; with nothing else to measure, or after "top 5", the
    # column after "by" is the measurement itself.
    if split and not top and kind not in ("scatter", "heatmap") and set(found.numeric) - set(split):
        found = found._replace(numeric=[c for c in found.numeric if c not in split], groups=list(dict.fromkeys(split + found.groups)))
    kind = kind or _inferred_chart(r, options, over_time, found)
    if not kind or (top and top[0] == "bottom" and kind != "bar"):
        return None
    if kind == "line" and not (found.numeric or found.dates or schema.dates):
        return None

    def choose(message: str, columns: list[str], make) -> dict | None:
        """Ask which column to draw, offering charts that differ only in that."""
        return _choose_column(message, columns, lambda c: plan(step("chart", chart_type=kind, **make(c), **options, **rows)))

    placed = _CHART_COLUMNS[kind](r, kind, found, choose) if kind in _CHART_COLUMNS else {}
    if placed is None or "type" in placed:
        return placed
    spec = {"chart_type": kind, **placed, **_placed_axes(r, kind, found.numeric), **options}
    return plan(step("chart", **{k: v for k, v in spec.items() if v is not None}, **rows))


def _converted(spec: dict, kind: str) -> dict:
    """Carry the previous chart's columns over to another chart type."""
    spec, old = dict(spec), spec.get("chart_type")
    if kind in ("box", "violin") and old in ("histogram", "ecdf", None):
        spec["y"], spec["x"] = spec.get("x"), spec.pop("color", None)
    elif kind in ("histogram", "ecdf") and old in ("box", "violin"):
        spec["x"], spec["color"], spec["y"] = spec.get("y"), spec.get("x"), None
    elif kind in ("histogram", "ecdf") and old in ("bar", "pie", "donut") and spec.get("y"):
        spec["x"], spec["y"] = spec["y"], None
    if kind not in ("bar", "line", "pie", "donut"):
        spec.pop("agg", None)
    if kind not in ("histogram", "bar", "pie", "donut"):
        for key in banding.KEYS:
            spec.pop(key, None)
    if kind != "bar":
        spec.pop("barmode", None)
    if kind != "scatter":
        spec.pop("trendline", None)
    if kind != "line":
        spec.pop("interval", None)
    spec["chart_type"] = kind
    return {k: v for k, v in spec.items() if v is not None}


def _previous_chart(memory: Memory) -> dict | None:
    """The chart being discussed: the latest one drawn, or one that shows the latest grouped table.

    Nothing is returned when a later result cannot be drawn faithfully, so "plot that" never
    silently redraws something older or drops part of the table.
    """
    last = memory.last["operation"] if memory.last else None
    if last == "bin_counts":
        p = memory.last["params"]
        return {"chart_type": "histogram", "x": p["column"], "color": p.get("group_by"),
                **{k: p[k] for k in (*banding.KEYS, "filters", "filter_mode") if k in p}}
    if last in ("group_aggregate", "value_counts") and memory.query:
        p = memory.query["params"]
        if memory.query["operation"] == "value_counts":
            return {"chart_type": "bar", "x": p["column"]}
        if p.get("having") or p.get("metrics"):
            return None
        keys = p["group_by"] if isinstance(p["group_by"], list) else [p["group_by"]]
        spec = {"chart_type": "line" if "interval" in p else "bar", "x": keys[0], "color": keys[1] if len(keys) > 1 else None,
                "y": p.get("target"), "agg": p.get("agg"), "interval": p.get("interval"), "top_n": p.get("top_n"),
                "sort": "ascending" if p.get("order") == "asc" and "interval" not in p else None,
                "filters": p.get("filters"), "filter_mode": p.get("filter_mode")}
        return {k: v for k, v in spec.items() if v}
    if last in ("aggregate", "rank", "share") and memory.focus == "query":
        return None
    return dict(memory.chart) if memory.chart else None


def _tabled(spec: dict) -> dict | None:
    """The table behind a summarising chart. A chart of individual points has none."""
    kind, rows = spec.get("chart_type"), {k: spec[k] for k in ("filters", "filter_mode") if k in spec}
    bands = {k: spec[k] for k in banding.KEYS if k in spec}
    metric = {"target": spec["y"], "agg": spec.get("agg") or ("sum" if kind in ("pie", "donut") else "mean")} if spec.get("y") else {}
    split = {"group_by": spec["color"]} if spec.get("color") else {}
    if kind == "histogram" or (bands and kind in ("bar", "pie", "donut")):
        return step("bin_counts", column=spec["x"], **split, **bands, **metric, **rows)
    if kind not in ("bar", "line", "pie", "donut") or not spec.get("x"):
        return None
    keys = [spec["x"], *split.values()]
    extra = {k: spec[k] for k in ("interval", "top_n") if k in spec}
    if spec.get("sort") == "ascending":
        extra["order"] = "asc"
    return step("group_aggregate", group_by=keys if len(keys) > 1 else keys[0], **(metric or {"agg": "count_rows"}), **extra, **rows)


_AS_TABLE = re.compile(r"(?:and |now )?(?:(?:show|give|make|put)(?: me)? (?:it |that |this )?)?(?:as|in(?:to)?) (?:a )?table(?: form)?(?: instead| please)?")
# Openings that carry on from a chart without saying "it". "Now show the distribution of …" is a new request.
_CHART_FRAGMENT = re.compile(r"(?:and|what about|how about|only|just|show only|show just|in|for|by|exclude|excluding|without|but|also)\b")


def _changed_chart(r: Reading, spec: dict, where: Restriction, columns: list[str], asked: list[str], options: dict,
                   regroup: bool) -> dict | None:
    """The chart under discussion with a follow-up's aggregation, columns and styling applied."""
    if asked:
        if spec["chart_type"] not in ("bar", "line", "pie", "donut") or (asked[0] != "count_rows" and not spec.get("y")):
            return None
        spec = {**spec, "agg": "count" if asked[0] == "count_rows" else asked[0]}
    if columns:
        if regroup:
            spec["color"] = columns[-1]
        elif numeric := _groups(r, where, r.schema.numeric):
            spec["y" if spec["chart_type"] in ("box", "violin") or spec.get("y") else "x"] = numeric[0]
        else:
            spec["x"] = columns[0]
    if "barmode" in options and spec["chart_type"] != "bar":
        spec = _converted(spec, "bar")
    if any(k in options for k in banding.KEYS):
        spec = {k: v for k, v in spec.items() if k not in banding.KEYS}
        if spec["chart_type"] not in ("histogram", "bar", "pie", "donut"):
            spec = _converted(spec, "histogram")
    return {**spec, **options}


def _follow_up_chart(r: Reading, memory: Memory) -> dict | None:
    base = _previous_chart(memory)
    if not base:
        return None
    drawn = bool(memory.last and memory.last["operation"] == "chart")
    if drawn and _AS_TABLE.fullmatch(r.low.strip(" .?!")):
        r.consume(0, len(r.words))
        table = _tabled(base)
        return plan(table) if table else decline("That chart plots individual values, so it has no summary table. "
                                                 "Ask for the statistics you need instead.")
    fragment = drawn and bool(_CHART_FRAGMENT.match(r.low)) and not r.search(r"\b(?:distribution|correlation|relationship|compare)\b")
    refers = bool(fragment or r.has("it", "that", "this", "instead") or r.search(r"\b(?:the|this|that|same) (?:chart|graph|plot)\b")
                  or re.match(r"(?:now|change|make|switch|turn|add|use|stack|group|split|sort|colou?r)\b", r.low))
    if not refers:
        return None
    kind = _chart_type(r)
    options = _chart_options(r)
    if top := top_count(r):
        options.update(top_n=top[1], **({"sort": "ascending"} if top[0] == "bottom" else {}))
    regroup = bool(r.search(r"\b(?:group|split|colou?r|break)(?:ed)? (?:it |this |them |that )?(?:down )?by\b"))
    where = restrict(r, previous=base.get("filters"))
    if where.problem:
        return None
    columns = _groups(r, where, r.schema.columns)
    asked = _aggregates(r) if drawn and (fragment or r.has("instead", "use")) else []  # "use the average instead"
    swap = columns and (fragment or r.has("instead"))
    # "plot it" after a grouped table draws that table.
    draw = (memory.last and memory.last["operation"] in ("group_aggregate", "value_counts", "bin_counts")
            and r.search(r"\b(?:plot|chart|graph|visuali[sz]e|draw) (?:it|this|that|them)\b"))
    narrowed = drawn and where.conditions and not _aggregates(r)
    restyled = any(k in options for k in ("barmode", "colour", "trendline", *banding.KEYS))
    if not (kind or options or regroup or swap or draw or narrowed or asked):
        return None
    if not (drawn or kind or draw or regroup or restyled):
        return None  # "by units instead" after a table changes the table, not its presentation
    r.consume_words("add", "switch", "convert", "turn", "change", "swap", "redraw", "replace", "keep", "use")
    spec = _changed_chart(r, _converted(base, kind) if kind else base, where, columns, asked, options, regroup)
    if spec is None:
        return None
    if new := where.filters():
        if spec.get("filter_mode") == "any" or (where.any_of and spec.get("filters")):
            return None
        spec["filters"] = merge(spec.get("filters", []), new, adding(r))
        if where.any_of and len(new) > 1:
            spec["filter_mode"] = "any"
    return plan(step("chart", **{k: v for k, v in spec.items() if v is not None}))
