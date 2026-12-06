"""Readings of a question that several parts of the local planner share: columns by role, aggregations,
rankings, bins, chart types and how a follow-up's conditions combine with earlier ones."""

from __future__ import annotations

import re

from .conditions import Restriction
from .plans import clarify
from .reading import AGGREGATES, Reading, Schema

_MEASURE_WORDS = re.compile(r"mark|score|grade", re.I)
_CHARTS = (("heatmap", "heatmap"), ("donut", "donut"), ("doughnut", "donut"), ("pie", "pie"), ("histogram", "histogram"),
           ("scatter", "scatter"), ("violin", "violin"), ("ecdf", "ecdf"), ("cumulative", "ecdf"), ("boxplot", "box"),
           ("box", "box"), ("bar", "bar"), ("bars", "bar"), ("line", "line"))
_CHART_NOUNS = ("chart", "charts", "plot", "plots", "graph", "graphs", "visualise", "visualize", "visualisation",
                "visualization", "draw", "graphically")
_INTERVALS = {"daily": "day", "day": "day", "weekly": "week", "week": "week", "monthly": "month", "month": "month",
              "quarterly": "quarter", "quarter": "quarter", "yearly": "year", "annually": "year", "year": "year"}
NUMBER_WORDS = {word: number for number, word in enumerate("one two three four five six seven eight nine ten".split(), 1)}
_LEADING = ("top", "highest", "largest", "biggest", "best", "greatest")
_TRAILING = ("bottom", "lowest", "smallest", "worst", "fewest")
_LOWER, _UPPER = ("gt", "gte"), ("lt", "lte")
_BAND_WORDS = r"\b(?:bands?|bins?|intervals?|buckets?)\b"
_COUNTING = r"\bhow many\b|\bcount\b|\bnumber of\b"


def _choose_column(message: str, columns: list[str], make) -> dict | None:
    return clarify(message, columns[:4], [make(c) for c in columns[:4]]) if columns else None


# ---- shared slot helpers --------------------------------------------------------------------------
def _aggregates(r: Reading) -> list[str]:
    found = []
    if r.search(r"\bstandard deviation\b"):
        found.append("std")
    if r.search(r"\badd(?:s|ed|ing)? up\b"):
        found.append("sum")
        r.consume_words("add", "adds", "added", "adding")
    for i, word in enumerate(r.words):
        if not r.used[i] and word.key in AGGREGATES and AGGREGATES[word.key] not in found:
            found.append(AGGREGATES[word.key])
    return found


def _groups(r: Reading, where: Restriction, kinds: list[str]) -> list[str]:
    """Columns the question asks about or splits by: mentions that are not part of a condition."""
    return list(dict.fromkeys(c for at, c in sorted(r.columns) if c in kinds and at not in where.subjects))


def _measures(r: Reading, where: Restriction) -> list[str]:
    """The numeric columns asked about; when every mention restricts rows, those columns."""
    return _groups(r, where, r.schema.numeric) or r.column_list(r.schema.numeric)


def _labels(schema: Schema) -> list[str]:
    return schema.categories + [n for n in schema.names if n not in schema.categories]


_SPLIT_CUES = ("by", "per", "each", "every", "across")
# "Sorted by Marks" orders rows and "divided by Units" is arithmetic: neither splits anything.
_NOT_SPLITS = ("sort", "sorted", "sorting", "order", "ordered", "ordering", "rank", "ranked", "arrange", "arranged",
               "divide", "divided", "multiply", "multiplied", "increase", "increased", "decrease", "decreased", "followed")
_BEFORE_COLUMN = ("each", "every", "the", "their", "different", "distinct", "individual", "unique", "value", "values", "of",
                  "level", "levels")
_AFTER_COLUMN = ("rating", "ratings", "level", "levels", "value", "values", "group", "groups", "category", "categories")
_SUMMARY_WORDS = ("average", "avg", "mean", "median", "sum", "total", "combined", "std", "stdev", "deviation", "maximum",
                  "max", "minimum", "min")
_HOLDS = ("has", "have", "had", "gets", "got", "shows", "show", "contains", "averages")


def split_columns(r: Reading, where: Restriction, *, fragment: bool = False) -> list[str]:
    """Columns the question explicitly splits its figures by, whatever their type.

    A rating, year or semester is stored as a number and is still a grouping in "average Marks by
    Semester" or "which quality has the highest average alcohol". It is only read that way when the
    question also says what to compute for each of them (a summary of another measurement, or a
    count), so "top 5 students by Marks" stays a ranking and "average alcohol and quality" two
    averages. A `fragment` such as "and by quality?" carries that calculation over from before.
    """
    keys = [w.key for w in r.words]
    mentions = dict(r.columns)
    end_of = lambda at: r.spans.get(at, at + 1)
    found: list[str] = []
    asked_which = False
    for i, key in enumerate(keys):
        if key in _SPLIT_CUES and not (i and keys[i - 1] in _NOT_SPLITS):
            at = i + 1
            while at < len(keys) and at not in mentions and keys[at] in _BEFORE_COLUMN:
                at += 1
        elif key in ("which", "what") and i + 1 in mentions:
            at = i + 1
            after = end_of(at)
            if keys[after:after + 1] and keys[after] in (*_AFTER_COLUMN, "score", "scores"):
                after += 1
            if keys[after:after + 1] and keys[after] in _HOLDS:
                asked_which = True
            else:
                continue
        else:
            continue
        while at in mentions and at not in where.subjects:
            found.append(mentions[at])
            end = end_of(at)
            if end < len(keys) and keys[end] in _AFTER_COLUMN:  # "across quality ratings"
                r.consume(end, end + 1)
                end += 1
            if keys[end:end + 1] in (["and"], ["&"]):
                at = end + 1
            elif 0 < end < len(keys) and "," in r.text[r.words[end - 1].end:r.words[end].start]:
                at = end
            else:
                break
    found = list(dict.fromkeys(found))
    if not found or fragment:
        return found
    counting = bool(r.search(_COUNTING))
    measured = any(c in r.schema.numeric and c not in found and at not in where.subjects for at, c in r.columns)
    summary = asked_which or any(not r.used[i] and key in _SUMMARY_WORDS for i, key in enumerate(keys))
    return found if counting or (measured and summary) else []


def numbered(schema, column: str) -> bool:
    """A grouping column whose labels are numbers or dates, listed in their own order."""
    return column in schema.numeric or column in schema.dates


def _paired(r: Reading) -> list[str]:
    """Columns with two or more values named ("East and North"): the question compares them."""
    return list(dict.fromkeys(c for _, c, _ in r.values if len({v for _, other, v in r.values if other == c}) > 1))


def top_count(r: Reading) -> tuple[str, int] | None:
    """"top 3", "five largest", "bottom two": how many leading or trailing items are asked for."""
    keys = [w.key for w in r.words]
    for i in range(len(keys) - 1):
        for rank_at, count_at in ((i, i + 1), (i + 1, i)):
            count = keys[count_at]
            number = NUMBER_WORDS.get(count) or (int(count) if count.isdigit() and len(count) <= 3 else None)
            bound = count_at and keys[count_at - 1] in ("above", "below", "over", "under", "than", "least", "most", "between", "to")
            if keys[rank_at] in _LEADING + _TRAILING and number and not bound and not r.used[count_at]:
                r.consume(i, i + 2)
                return ("bottom" if keys[rank_at] in _TRAILING else "top"), number
    return None


def merge(earlier: list[dict], new: list[dict], adding: bool) -> list[dict]:
    """Conditions after a follow-up: a new one replaces what it speaks about and keeps the rest.

    Exclusions accumulate ("and exclude West"). "But below 60" or "also below 60" narrows "above 40"
    into a range; "and below 15?" after "above 20" asks the parallel question instead.
    """
    def survives(old: dict) -> bool:
        rivals = [f for f in new if f["column"] == old["column"]]
        if not rivals:
            return True
        if old["op"] == "ne":
            return all(f["op"] == "ne" and f != old for f in rivals)
        return adding and all(_range(old, f) for f in rivals)

    return [f for f in earlier if survives(f)] + new


def _range(a: dict, b: dict) -> bool:
    """Whether a lower and an upper bound together leave room between them."""
    low, high = (a, b) if a["op"] in _LOWER else (b, a)
    return low["op"] in _LOWER and high["op"] in _UPPER and low["value"] < high["value"]


def adding(r: Reading) -> bool:
    return bool(re.match(r"(?:but|also|and also)\b", r.low)) or r.has("also", "too")


def _binning(r: Reading) -> dict:
    """Explicit edges, a bin width, or a bin count. A width of 10 is never read as ten bins."""
    text = r.text.casefold()
    ranges = re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)(?![\w.])", text)
    if len(ranges) >= 2:
        edges = sorted({float(v) for pair in ranges for v in pair})
        if len(edges) == len(ranges) + 1:
            for i, word in enumerate(r.words):
                if re.fullmatch(r"\d+(?:\.\d+)?(?:[-–]\d+(?:\.\d+)?)?", word.key) or word.key in ("to", "-"):
                    r.used[i] = True
            return {"bin_edges": [int(e) if e.is_integer() else e for e in edges]}
    nouns = r"(?:intervals?|bins?|bands?|buckets?|ranges?|steps?)"
    width = (re.search(nouns + r"\s+(?:of\s+|with\s+|at\s+)?(?:an?\s+)?(?:width\s+|size\s+)?(?:of\s+)?(\d+(?:\.\d+)?)(?!\s*-)", text)
             or re.search(r"(\d+(?:\.\d+)?)[\s-]*(?:marks?|points?|units?|scores?)[\s-]*(?:wide\s+)?" + nouns, text)
             or re.search(r"width\s+(?:of\s+)?(\d+(?:\.\d+)?)", text))
    if width:
        r.consume_words(width[1])
        return {"bin_width": float(width[1]) if "." in width[1] else int(width[1])}
    count = re.search(r"(\d+)(?:\s+(?:equal(?:ly)?[\s-]+(?:sized\s+|spaced\s+)?)?(?:bins|buckets|intervals|bands)"
                      r"|-(?:bin|bucket|interval|band))\b", text)
    if count:
        r.consume_words(count[1], *(w.key for w in r.words if w.key.startswith(count[1] + "-")))
        return {"bins": int(count[1])}
    return {}


# ---- charts ---------------------------------------------------------------------------------------
def _chart_type(r: Reading) -> str | None:
    if r.has("missing", "missingness") and r.has(*_CHART_NOUNS):
        return "missing"
    text = r.low.replace("trend line", "trendline")
    words = set(text.split())
    for word, kind in _CHARTS:
        if word in words and not (word == "line" and "fit" in words):
            return kind
    return None


# ---- checks on a finished plan --------------------------------------------------------------------
def inside_names(r: Reading) -> set[int]:
    """Positions of the words that spell the columns the question names."""
    return {i for at, _ in r.columns for i in range(at, r.spans.get(at, at + 1))}


def outside_names(r: Reading) -> str:
    """The question without those words: "weekly spend" or "age band" names a column, not a period or a binning."""
    inside = inside_names(r)
    return " ".join("·" if i in inside else w.key for i, w in enumerate(r.words))


def strings(value) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return [str(value)]
