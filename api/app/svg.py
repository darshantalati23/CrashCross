"""Static SVG drawings of the figures this server builds, for reports that work offline and on paper.

Only the trace types produced by charts.py and eda.py are drawn. Every label is escaped: figure
text comes from uploaded files.
"""

from __future__ import annotations

import html
import math
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

WIDTH, HEIGHT = 720, 360
LEFT, RIGHT, TOP, BOTTOM = 70, 16, 30, 74
MAX_POINTS = 1500  # markers per chart; more would bloat a document without showing more


def _t(value) -> str:
    return html.escape(str(value).replace("&lt;", "<"))


def _short(value, limit: int = 18) -> str:
    text = str(value).replace("&lt;", "<")
    return html.escape(text if len(text) <= limit else text[:limit - 1] + "…")


def _number(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 10_000 else f"{value:,.4g}"


def ticks(low: float, high: float, count: int = 5) -> list[float]:
    """Round numbers covering a range."""
    if not math.isfinite(low) or not math.isfinite(high):
        return [0.0, 1.0]
    if high <= low:
        low, high = low - .5, high + .5
    raw = (high - low) / count
    power = 10 ** math.floor(math.log10(raw))
    step = next(s * power for s in (1, 2, 2.5, 5, 10) if s * power >= raw)
    first, last = math.floor(low / step), math.ceil(high / step)
    return [round(i * step, 10) for i in range(first, last + 1)]


class _Canvas:
    def __init__(self, title: str, width: int = WIDTH, height: int = HEIGHT):
        self.width, self.height = width, height
        self.parts = [f"<svg viewBox='0 0 {width} {height}' role='img' aria-label='{_t(title)}' xmlns='http://www.w3.org/2000/svg' "
                      "font-family='system-ui,sans-serif' font-size='11' fill='#1c2430'>", f"<title>{_t(title)}</title>"]

    def add(self, tag: str, text: str | None = None, **attributes):
        shown = " ".join(f"{k.rstrip('_').replace('_', '-')}='{v}'" for k, v in attributes.items())
        self.parts.append(f"<{tag} {shown}/>" if text is None else f"<{tag} {shown}>{text}</{tag}>")

    def text(self, x: float, y: float, value: str, anchor: str = "middle", **extra):
        self.add("text", value, x=f"{x:.1f}", y=f"{y:.1f}", text_anchor=anchor, **extra)

    def rect(self, x, y, w, h, colour, **extra):
        self.add("rect", x=f"{x:.1f}", y=f"{y:.1f}", width=f"{max(w, .5):.1f}", height=f"{max(h, 0):.1f}", fill=colour, **extra)

    def line(self, x1, y1, x2, y2, colour="#d9d6cc", **extra):
        self.add("line", x1=f"{x1:.1f}", y1=f"{y1:.1f}", x2=f"{x2:.1f}", y2=f"{y2:.1f}", stroke=colour, **extra)

    def done(self) -> str:
        return "".join(self.parts) + "</svg>"


def _title(layout: dict, axis: str) -> str:
    return str((layout.get(axis) or {}).get("title", {}).get("text", ""))


def _colour(trace: dict) -> str:
    return _t((trace.get("marker") or {}).get("color") or (trace.get("line") or {}).get("color") or "#1f5f8b")


def _legend(canvas: _Canvas, traces: list[dict]) -> None:
    named = [t for t in traces if t.get("name")]
    if len(named) < 2:
        return
    x = LEFT
    for trace in named[:8]:
        canvas.rect(x, 8, 10, 10, _colour(trace))
        canvas.text(x + 14, 17, _short(trace["name"]), "start")
        x += 30 + 6.2 * min(len(str(trace["name"])), 18)


def _positions(traces: list[dict], layout: dict):
    """How X values become horizontal positions: numbers, dates or categories."""
    values = [v for t in traces for v in (t.get("x") or [])]
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values if v is not None):
        return "number", None
    if all(t.get("type") == "scatter" for t in traces):
        dates = pd.to_datetime(pd.Series(values, dtype=object), errors="coerce", format="ISO8601")
        if len(values) and dates.notna().all():
            return "date", None
    order = (layout.get("xaxis") or {}).get("categoryarray") or list(dict.fromkeys(str(v) for v in values))
    return "category", [str(v) for v in order]


@dataclass
class _Plot:
    """Where data values fall on the drawing."""
    x_at: Callable
    y_at: Callable
    slot: float = 0.0  # width of one category; 0 on a continuous axis
    span: float = 1.0  # extent of a continuous axis in data units


def _vertical_ticks(traces: list[dict], stacked: bool) -> list[float]:
    heights: list[float] = []
    totals: dict = {}
    for trace in traces:
        if trace["type"] == "box":
            heights += [trace["lowerfence"][0], trace["upperfence"][0]]
            continue
        heights += [v for v in trace.get("y", []) if v is not None]
        if trace["type"] == "bar":
            heights.append(0)
            for x, y in zip(trace.get("x", []), trace.get("y", [])):
                totals[x] = totals.get(x, 0) + (y or 0)
    if stacked:
        heights += list(totals.values())
    heights = [float(v) for v in heights if v is not None] or [0.0, 1.0]
    return ticks(min(heights), max(heights))


def _category_axis(canvas: _Canvas, categories: list[str], y_at: Callable) -> _Plot:
    slot = (WIDTH - LEFT - RIGHT) / max(len(categories), 1)
    index = {c: i for i, c in enumerate(categories)}
    rotate = len(categories) > 6 or any(len(c) > 14 for c in categories)
    every = max(1, math.ceil(len(categories) / 30))  # label only as many as stay legible
    for i, name in list(enumerate(categories))[::every]:
        x, y = LEFT + slot * (i + .5), HEIGHT - BOTTOM + 16
        extra = {"transform": f"rotate(-30 {x:.1f} {y:.1f})"} if rotate else {}
        canvas.text(x, y, _short(name, 14 if rotate else 18), "end" if rotate else "middle", **extra)
    return _Plot(lambda v: LEFT + slot * (index.get(str(v), 0) + .5), y_at, slot=slot)


def _continuous_axis(canvas: _Canvas, traces: list[dict], dates: bool, xs: Callable, y_at: Callable) -> _Plot:
    spread = []
    for trace in traces:
        widths = trace.get("width") or [0] * len(trace.get("x", []))
        for x, width in zip(xs(trace), widths):
            if x is not None:
                spread += [x - width / 2, x + width / 2]
    spread = spread or [0.0, 1.0]
    if dates:
        first, last = min(spread), max(spread)
        last = last if last > first else first + 86_400
        marks = list(np.linspace(first, last, 5))
    else:
        marks = ticks(min(spread), max(spread), 6)
        first, last = marks[0], marks[-1]

    def x_at(v):
        return LEFT + (WIDTH - LEFT - RIGHT) * (v - first) / (last - first)

    for mark in marks:
        canvas.text(x_at(mark), HEIGHT - BOTTOM + 16, pd.Timestamp(mark, unit="s").strftime("%Y-%m-%d") if dates else _number(mark))
    return _Plot(x_at, y_at, span=last - first)


def _draw_bars(canvas: _Canvas, plot: _Plot, trace: dict, position: int, side_by_side: int, base: dict | None) -> None:
    """One bar series: the `position`-th of `side_by_side` in each category, or stacked on the running totals in `base`."""
    widths = trace.get("width")
    for j, (x, y) in enumerate(zip(trace.get("x", []), trace.get("y", []))):
        if y is None:
            continue
        if plot.slot:
            full = plot.slot * .78
            each = full / side_by_side
            left = plot.x_at(x) - full / 2 + (position * each if side_by_side > 1 else 0)
        else:
            width = widths[j] if widths else plot.span / max(len(trace["x"]), 1) * .8
            left, each = plot.x_at(x - width / 2), (WIDTH - LEFT - RIGHT) * width / plot.span - 1
        bottom = base.get(x, 0) if base is not None else 0
        top = bottom + y
        canvas.rect(left, plot.y_at(max(top, bottom)), each, abs(plot.y_at(bottom) - plot.y_at(top)), _colour(trace),
                    fill_opacity=trace.get("opacity", 1))
        if base is not None:
            base[x] = top


def _draw_scatter(canvas: _Canvas, plot: _Plot, trace: dict, xs: list, total_points: int) -> int:
    """Lines and markers of one series. Returns how many markers were drawn."""
    points = [(plot.x_at(x), plot.y_at(y)) for x, y in zip(xs, trace.get("y", [])) if x is not None and y is not None]
    colour, mode, line = _colour(trace), trace.get("mode", ""), trace.get("line", {})
    if "lines" in mode and len(points) > 1:
        if line.get("shape") == "hv":
            points = [p for a, b in zip(points, points[1:]) for p in (a, (b[0], a[1]))] + [points[-1]]
        dash = {"stroke_dasharray": "6 4"} if line.get("dash") else {}
        canvas.add("polyline", points=" ".join(f"{x:.1f},{y:.1f}" for x, y in points), fill="none", stroke=colour,
                   stroke_width="1.8", **dash)
    if "markers" not in mode:
        return 0
    keep = points if total_points <= MAX_POINTS else points[::math.ceil(total_points / MAX_POINTS)]
    for x, y in keep:
        canvas.add("circle", cx=f"{x:.1f}", cy=f"{y:.1f}", r="2.4", fill=colour, fill_opacity=".6")
    return len(keep)


def _draw_box(canvas: _Canvas, plot: _Plot, trace: dict) -> None:
    """Box and violin traces are both shown as quartiles on paper."""
    if trace["type"] == "box":
        q1, median, q3, bottom, top = (trace[k][0] for k in ("q1", "median", "q3", "lowerfence", "upperfence"))
        name = trace["x"][0]
    else:
        values = np.array([v for v in trace.get("y", []) if v is not None], dtype=float)
        if not len(values):
            return
        q1, median, q3 = np.quantile(values, [.25, .5, .75])
        bottom, top, name = values.min(), values.max(), trace["name"]
    colour, centre, half, y_at = _colour(trace), plot.x_at(name), min(plot.slot * .3, 40), plot.y_at
    canvas.line(centre, y_at(bottom), centre, y_at(top), colour)
    canvas.rect(centre - half, y_at(q3), 2 * half, y_at(q1) - y_at(q3), colour, fill_opacity=".35", stroke=colour)
    canvas.line(centre - half, y_at(median), centre + half, y_at(median), colour, stroke_width="2.5")


def _cartesian(figure: dict, title: str) -> str:
    traces, layout = figure["data"], figure.get("layout", {})
    kind, categories = _positions(traces, layout)
    stacked = layout.get("barmode") == "stack"
    plot_w, plot_h = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM

    def xs(trace):
        return [pd.Timestamp(v).timestamp() if kind == "date" else v for v in trace.get("x", [])]

    scale = _vertical_ticks(traces, stacked)

    def y_at(v):
        return TOP + plot_h * (1 - (v - scale[0]) / (scale[-1] - scale[0]))

    canvas = _Canvas(title)
    for tick in scale:
        canvas.line(LEFT, y_at(tick), WIDTH - RIGHT, y_at(tick))
        canvas.text(LEFT - 6, y_at(tick) + 4, _number(tick), "end")
    plot = (_category_axis(canvas, categories, y_at) if kind == "category"
            else _continuous_axis(canvas, traces, kind == "date", xs, y_at))

    bars = [t for t in traces if t["type"] == "bar"]
    base: dict | None = {} if stacked else None
    total_points = sum(len(t.get("y", [])) for t in traces if t["type"] == "scatter" and "markers" in t.get("mode", ""))
    drawn = 0
    for trace in traces:
        if trace["type"] == "bar":
            _draw_bars(canvas, plot, trace, bars.index(trace), 1 if stacked else len(bars), base)
        elif trace["type"] == "scatter":
            drawn += _draw_scatter(canvas, plot, trace, xs(trace), total_points)
        else:
            _draw_box(canvas, plot, trace)
    if total_points > MAX_POINTS:
        canvas.text(WIDTH - RIGHT, TOP - 6, f"static chart draws {drawn:,} of {total_points:,} plotted points", "end", fill="#6b7280")
    if not any(t["type"] in ("box", "violin") for t in traces):
        _legend(canvas, traces)
    canvas.line(LEFT, TOP + plot_h, WIDTH - RIGHT, TOP + plot_h, "#6b7280")
    canvas.text(LEFT + plot_w / 2, HEIGHT - 8, _short(_title(layout, "xaxis"), 60))
    canvas.text(14, TOP + plot_h / 2, _short(_title(layout, "yaxis"), 40), transform=f"rotate(-90 14 {TOP + plot_h / 2:.1f})")
    return canvas.done()


def _horizontal(figure: dict, title: str) -> str:
    trace = figure["data"][0]
    labels, values = trace.get("y", []), [v or 0 for v in trace.get("x", [])]
    height = 50 + 20 * max(len(labels), 1)
    canvas = _Canvas(title, height=height)
    fixed = (figure.get("layout", {}).get("xaxis") or {}).get("range")  # e.g. percentages on 0 to 100
    scale = ticks(0, fixed[1] if fixed else max([*values, 0]) or 1)
    top_value = scale[-1]
    left, width = 190, WIDTH - 190 - RIGHT
    for tick in scale:
        x = left + width * tick / top_value
        canvas.line(x, 6, x, height - 36)
        canvas.text(x, height - 22, _number(tick))
    for i, (label, value) in enumerate(zip(labels[::-1], values[::-1])):  # first item drawn at the bottom by Plotly
        y = 8 + 20 * i
        canvas.rect(left, y, width * max(value, 0) / top_value, 14, _colour(trace))
        canvas.text(left - 6, y + 11, _short(label, 28), "end")
    canvas.text(left + width / 2, height - 6, _short(_title(figure.get("layout", {}), "xaxis"), 60))
    return canvas.done()


def _pie(figure: dict, title: str) -> str:
    trace = figure["data"][0]
    labels, values = trace["labels"], [v or 0 for v in trace["values"]]
    colours = [_t(colour) for colour in trace["marker"]["colors"]]
    canvas = _Canvas(title)
    total = sum(values) or 1
    cx, cy, radius = 180, HEIGHT / 2, 140
    angle = -math.pi / 2
    for i, value in enumerate(values):
        sweep = 2 * math.pi * value / total
        if sweep >= 2 * math.pi - 1e-9:
            canvas.add("circle", cx=cx, cy=f"{cy}", r=radius, fill=colours[i])
        else:
            a, b = (cx + radius * math.cos(angle), cy + radius * math.sin(angle)), \
                   (cx + radius * math.cos(angle + sweep), cy + radius * math.sin(angle + sweep))
            canvas.add("path", d=f"M{cx},{cy} L{a[0]:.1f},{a[1]:.1f} A{radius},{radius} 0 {int(sweep > math.pi)} 1 {b[0]:.1f},{b[1]:.1f} Z",
                       fill=colours[i], stroke="white")
        angle += sweep
    if trace.get("hole"):
        canvas.add("circle", cx=cx, cy=f"{cy}", r=f"{radius * trace['hole']:.1f}", fill="white")
    for i, (label, value) in enumerate(zip(labels[:16], values)):
        y = 30 + 20 * i
        canvas.rect(380, y - 10, 11, 11, colours[i])
        canvas.text(398, y, f"{_short(label, 30)} · {100 * value / total:.1f}%", "start")
    return canvas.done()


def _heatmap(figure: dict, title: str) -> str:
    trace = figure["data"][0]
    names, matrix = trace["x"], trace["z"]
    left, top, cell = 150, 10, min(46, int(520 / max(len(names), 1)))
    height = top + cell * len(names) + 100
    canvas = _Canvas(title, height=height)
    for i, row in enumerate(matrix):
        canvas.text(left - 6, top + cell * i + cell / 2 + 4, _short(names[i], 22), "end")
        for j, value in enumerate(row):
            strength = 0 if value is None else min(abs(value), 1)
            base = (33, 102, 172) if (value or 0) >= 0 else (178, 24, 43)
            fill = "#" + "".join(f"{round(255 + (c - 255) * strength):02x}" for c in base)
            canvas.rect(left + cell * j, top + cell * i, cell - 1, cell - 1, fill)
            if value is not None and cell >= 28:
                canvas.text(left + cell * j + cell / 2, top + cell * i + cell / 2 + 4, f"{value:.2f}",
                            fill="white" if strength > .55 else "#1c2430", font_size="9")
    for j, name in enumerate(names):
        x, y = left + cell * j + cell / 2, top + cell * len(names) + 12
        canvas.text(x, y, _short(name, 16), "end", transform=f"rotate(-45 {x:.1f} {y:.1f})")
    return canvas.done()


def render(figure: dict, title: str | None = None) -> str:
    """An SVG drawing of a figure, or an empty string for a figure type that has no static form."""
    traces = figure.get("data") or []
    if not traces:
        return ""
    title = title or str((figure.get("layout") or {}).get("title", {}).get("text", "Chart"))
    kind = traces[0].get("type")
    if kind == "pie":
        return _pie(figure, title)
    if kind == "heatmap":
        return _heatmap(figure, title)
    if traces[0].get("orientation") == "h":
        return _horizontal(figure, title)
    if kind in ("bar", "scatter", "box", "violin"):
        return _cartesian(figure, title)
    return ""
