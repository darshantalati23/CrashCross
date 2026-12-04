"""One definition of value bands, shared by histograms, banded bar and pie charts, tables and chat.

A bin width and a bin count are different requests: `bin_width=10` gives bands ten units wide,
`bins=10` gives ten equal bands. By default a band includes its lower edge and excludes its upper
one, except the last, which includes both; `closed="right"` mirrors that.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

MAX_BINS = 100
KEYS = ("bins", "bin_width", "bin_edges", "bin_start", "bin_end", "closed", "bin_labels")
MISSING, BELOW, ABOVE = -1, -2, -3


class BinError(ValueError):
    pass


def requested(spec: dict) -> bool:
    return any(spec.get(key) not in (None, [], "") for key in ("bins", "bin_width", "bin_edges"))


def _number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BinError(f"{name} must be a number.")
    return float(value)


def _show(value: float) -> str:
    return f"{value:.12g}"


@dataclass(frozen=True)
class Bins:
    edges: tuple[float, ...]
    closed: str
    labels: tuple[str, ...]

    @property
    def note(self) -> str:
        if self.closed == "left":
            return "Each band includes its lower edge and excludes its upper edge; the last band includes both."
        return "Each band includes its upper edge and excludes its lower edge; the first band includes both."

    def assign(self, values: pd.Series) -> np.ndarray:
        """The band number of every value, or MISSING, BELOW or ABOVE."""
        x = pd.to_numeric(values, errors="coerce").to_numpy(dtype=float, na_value=np.nan)
        edges = np.array(self.edges)
        index = np.searchsorted(edges, x, side="right" if self.closed == "left" else "left") - 1
        index[x == edges[-1 if self.closed == "left" else 0]] = len(edges) - 2 if self.closed == "left" else 0
        index[x < edges[0]] = BELOW
        index[x > edges[-1]] = ABOVE
        index[np.isnan(x)] = MISSING
        return index

    def column(self, values: pd.Series) -> pd.Series:
        """Band labels aligned with the rows; missing and out-of-range rows are empty."""
        index = self.assign(values)
        return pd.Series(np.where(index >= 0, np.array(self.labels, dtype=object)[np.maximum(index, 0)], None),
                         index=values.index, dtype=object)

    def table(self, values: pd.Series) -> tuple[list[dict], dict]:
        """One row per band, plus how many values the bands leave out and why."""
        index = self.assign(values)
        inside = int((index >= 0).sum())
        counts = np.bincount(index[index >= 0], minlength=len(self.labels))
        rows = [{"band": label, "from": low, "to": high, "count": int(n), "percent": 100 * n / inside if inside else None}
                for label, low, high, n in zip(self.labels, self.edges, self.edges[1:], counts)]
        return rows, {"in_bands": inside, "missing": int((index == MISSING).sum()),
                      "below_range": int((index == BELOW).sum()), "above_range": int((index == ABOVE).sum())}

    def exclusions(self, values: pd.Series) -> list[str]:
        _, left = self.table(values)
        parts = [f"{left['missing']:,} missing" if left["missing"] else "",
                 f"{left['below_range']:,} below {_show(self.edges[0])}" if left["below_range"] else "",
                 f"{left['above_range']:,} above {_show(self.edges[-1])}" if left["above_range"] else ""]
        parts = [p for p in parts if p]
        return [f"Left out of the bands: {', '.join(parts)}."] if parts else []


def make(values: pd.Series, spec: dict) -> Bins:
    """Bands from explicit edges, a width or a count, over the data's range unless one is given."""
    closed = spec.get("closed") or "left"
    if closed not in ("left", "right"):
        raise BinError("closed is left or right: the band edge that is included.")
    chosen = [key for key in ("bins", "bin_width", "bin_edges") if spec.get(key) not in (None, [], "")]
    if len(chosen) != 1:
        raise BinError("Give one of a bin count, a bin width or explicit bin edges.")
    x = pd.to_numeric(values, errors="coerce").dropna()
    x = x[np.isfinite(x.astype(float))]
    if chosen == ["bin_edges"]:
        given = spec["bin_edges"]
        if not isinstance(given, list) or not 2 <= len(given) <= MAX_BINS + 1:
            raise BinError(f"Give 2 to {MAX_BINS + 1} bin edges.")
        edges = [_number(v, "Each bin edge") for v in given]
        if any(a >= b for a, b in zip(edges, edges[1:])):
            raise BinError("Bin edges must increase.")
    else:
        if x.empty and (spec.get("bin_start") is None or spec.get("bin_end") is None):
            raise BinError("The column has no values to divide into bands.")
        start = None if spec.get("bin_start") is None else _number(spec["bin_start"], "The band start")
        end = None if spec.get("bin_end") is None else _number(spec["bin_end"], "The band end")
        if chosen == ["bin_width"]:
            width = _number(spec["bin_width"], "The bin width")
            if width <= 0:
                raise BinError("The bin width must be greater than zero.")
            # Without a given range, edges fall on multiples of the width.
            start = math.floor(float(x.min()) / width) * width if start is None else start
            end = math.ceil(float(x.max()) / width) * width if end is None else end
            if end <= start:
                end = start + width
            count = math.ceil(round((end - start) / width, 9))
            if count > MAX_BINS:
                raise BinError(f"A width of {_show(width)} needs {count:,} bands; use a width of at least {_show((end - start) / MAX_BINS)}.")
            edges = [round(start + i * width, 10) for i in range(count)] + [end]
        else:
            count = spec["bins"]
            if type(count) is not int or not 1 <= count <= MAX_BINS:
                raise BinError(f"The number of bins must be a whole number from 1 to {MAX_BINS}.")
            start = float(x.min()) if start is None else start
            end = float(x.max()) if end is None else end
            if end <= start:
                start, end = start - .5, start + .5
            edges = [float(v) for v in np.linspace(start, end, count + 1)]
    labels = spec.get("bin_labels")
    if labels:
        if not isinstance(labels, list) or len(labels) != len(edges) - 1 or len(set(map(str, labels))) != len(labels) \
                or any(not isinstance(v, str) or not 0 < len(v) <= 40 for v in labels):
            raise BinError(f"Give {len(edges) - 1} different band labels of up to 40 characters.")
    else:
        labels = []
        for i, (low, high) in enumerate(zip(edges, edges[1:])):
            left = "[" if closed == "left" or i == 0 else "("
            right = "]" if closed == "right" or i == len(edges) - 2 else ")"
            labels.append(f"{left}{_show(low)}, {_show(high)}{right}")
    return Bins(tuple(edges), closed, tuple(labels))


def suggested(values: pd.Series) -> dict:
    """Bins for a histogram when none are asked for: one per value over an integer range the rows can fill,
    otherwise about √n of them, between 5 and 30."""
    x = pd.to_numeric(values, errors="coerce").dropna()
    if len(x) and (x == x.round()).all() and x.max() - x.min() <= min(30, max(10, 2 * len(x) ** .5)):
        return {"bin_edges": list(range(int(x.min()), int(x.max()) + 2))}  # [v, v+1) for each v, the largest too
    return {"bins": min(30, max(5, round(len(x) ** .5)))}
