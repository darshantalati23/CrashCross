"""Local planner: common questions and follow-ups become validated plans without any AI call.

Each builder recognises one kind of request from the slots in `reading.py` and takes the rows it
is about from `conditions.py`. A plan is only returned when every meaningful word of the question
has been accounted for and applied; anything else is left to the optional AI planner, so
unfamiliar phrasing is never half-answered.
"""

from __future__ import annotations

import re

from . import bins as banding
from .conditions import ROW_NOUNS, Condition, Restriction, comparator_at, comparisons, restrict, yes_no_labels
from .entities import fold, is_slip, tokens
from .memory import Memory
from .plans import MAX_STEPS, clarify, decline, offer, plan, step, steps_of
from .profile import ADDITIVE_NAMES
from .reading import AGGREGATES, KEYWORDS, Reading, Schema, plurals

_MEASURE_WORDS = re.compile(r"mark|score|grade", re.I)
_PEOPLE = ("he", "she", "him", "his", "her", "hers", "they", "them", "their")
_PEERS = ("classmates", "class", "peers", "peer", "rest", "others", "cohort", "everyone", "everybody")
_COMPARE = ("compare", "compared", "comparison", "comparing", "rank", "ranks", "ranked", "percentile", "relative",
            "perform", "performs", "performed", "performing", "performance", "doing", "stand", "standing", "fare",
            "improve", "improvement", "versus", "vs")
_CHARTS = (("heatmap", "heatmap"), ("donut", "donut"), ("doughnut", "donut"), ("pie", "pie"), ("histogram", "histogram"),
           ("scatter", "scatter"), ("violin", "violin"), ("ecdf", "ecdf"), ("cumulative", "ecdf"), ("boxplot", "box"),
           ("box", "box"), ("bar", "bar"), ("bars", "bar"), ("line", "line"))
_CHART_NOUNS = ("chart", "charts", "plot", "plots", "graph", "graphs", "visualise", "visualize", "visualisation",
                "visualization", "draw", "graphically")
_COLOURS = ("red", "blue", "green", "orange", "purple", "teal", "grey", "gray", "black", "pink", "brown", "yellow", "navy")
_INTERVALS = {"daily": "day", "day": "day", "weekly": "week", "week": "week", "monthly": "month", "month": "month",
              "quarterly": "quarter", "quarter": "quarter", "yearly": "year", "annually": "year", "year": "year"}
_TIME_WORDS = r"(?:day|week|month|quarter|year)s?|daily|weekly|monthly|quarterly|yearly|annually"
# Generic words for "a row". A noun such as "employee" only counts when a column is named after it.
_ROW_WORDS = {"row", "record", "entry", "observation", "line", "sample", "case", "one", "item", "sale", "transaction",
              "reading", "measurement", "response"}
NUMBER_WORDS = {word: number for number, word in enumerate("one two three four five six seven eight nine ten".split(), 1)}
_LEADING = ("top", "highest", "largest", "biggest", "best", "greatest")
_TRAILING = ("bottom", "lowest", "smallest", "worst", "fewest")
_SUPERLATIVES = ("most", "least", "fewest", "more", "less", "fewer", "top", "bottom", "best", "worst", "rank", "ranked")
_LOWER, _UPPER = ("gt", "gte"), ("lt", "lte")
_INSIGHTS = r"\binsights?\b|\binteresting\b|\bkey findings?\b|\bexploratory\b|\beda\b|\banaly[sz]e (?:this|the|my) (?:data|dataset|file|table)\b"
_CAUSE_WORDS = r"\b(?:influences?|affects?|drives?|determines?|impacts?)\b"
_BAND_WORDS = r"\b(?:bands?|bins?|intervals?|buckets?)\b"
_COUNTING = r"\bhow many\b|\bcount\b|\bnumber of\b"
_DIFFERENCE = r"\b(?:differ|differs|differences?|differently)\b|\bsignificantly different\b"
_ASSOCIATED = r"\b(?:associated|related|linked|correlated|connected|factors?|distinguish(?:es)?|differentiates?)\b|" + _CAUSE_WORDS
_SHARE_WORD = r"percent(?:age)?|proportion|fraction|share|%"
_SHARE_LINKS = {"are", "is", "was", "were", "have", "has", "had", "who", "that", "which", "would", "did", "do", "does",
                "come", "comes", "came"}


def _choose_column(message: str, columns: list[str], make) -> dict | None:
    return clarify(message, columns[:4], [make(c) for c in columns[:4]]) if columns else None


# Wording that asks where one record stands in a distribution. A plan without a reference
# population cannot answer it, so `chat.py` rejects any other AI plan for such a question.
_PEER_COMPARISON = re.compile(
    r"\bpercentile\b|\brelative to (?:\w+ )?(?:peers|classmates)\b|\bcompared (?:with|to) (?:the )?(?:cohort|class|average|median)\b"
    r"|\b(?:how (?:good|well)|how does|where does|compare)\b.+\b(?:relative to|against|with|versus|vs\.?|to)\s+(?:(?:his|her|their|the) )?"
    r"(?:classmates|peers|class\b|dataset|rest of the class|class distribution|overall (?:distribution|average))", re.I)
_MARKS_COMPARISON = re.compile(
    r"\bcompare\b.+?['’]s (?:marks|scores|grades) (?:with|against|to) (?:the )?([a-z]+)(?: and ([a-z]+))?"
    r"(?: (?:marks|scores|grades))?[ ?!.]*$", re.I)


def comparison_requested(question: str) -> bool:
    if _PEER_COMPARISON.search(question):
        return True
    marks = _MARKS_COMPARISON.search(question)
    return bool(marks) and all(any(word == term or is_slip(word, term) for term in ("mean", "median", "average"))
                               for word in (w.casefold() for w in marks.groups() if w))


# ---- corrections of the previous request ----------------------------------------------------------
# "no" only opens a correction before punctuation or another such word: "no more than 70" is a bound.
_CORRECTION = re.compile(r"(?i)^\s*(?:(?:(?:no|nope)\b(?:\s*[,.!;:-]|(?=\s+(?:i mean|sorry|actually)))|"
                         r"(?:sorry|oops|actually|wait|rather(?! than))\b[\s,.!;:-]*)\s*)*(?:i (?:meant|mean)\b[\s,:-]*)?")
_INSTEAD_OF = re.compile(r"(?i)^(.*?\w)[\s,]+(?:not|instead of|rather than) (?:the )?([\w ]+?)[\s.?!]*$")
_NEW_REQUEST = re.compile(r"(?i)(?:what(?! about)|which|who|how(?! about)|show|list|give|compare|count|find|plot|draw|is|are|do|does|can)\b")


def revise(question: str, memory: Memory) -> str:
    """"No, I meant West" and "sorry, median not average" change one part of the previous request."""
    start = _CORRECTION.match(question).end()
    rest = question[start:].strip()
    if not memory.last or not start or rest.strip(" .!").casefold() in ("", "thanks", "thank you"):
        return question
    if replaced := _INSTEAD_OF.match(rest):  # drop "not average" when that is what is being replaced
        previous = {fold(s) for s in strings(memory.last["params"])} | {fold(word) for word in AGGREGATES}
        if fold(replaced[2]) in previous:
            rest = replaced[1]
    return rest if _NEW_REQUEST.match(rest) else f"and {rest}"


# ---- requests that need no reading of the data ----------------------------------------------------
def _meta(low: str) -> dict | None:
    if low in ("reset", "start over", "new analysis", "start a new analysis", "clear context", "forget that", "forget this"):
        return {"type": "reset"}
    if re.fullmatch(r"(?:show (?:me )?(?:an? )?|give me (?:an? )?)?(?:dataset |data )?(?:overview|summary)"
                    r"(?: of (?:the |this |my )?(?:dataset|data|file|table))?|overview|"
                    r"(?:summari[sz]e|describe) (?:the |this )?(?:dataset|data|file|table)|how many rows and columns|what is in (?:this|the) (?:dataset|data|file)", low):
        return plan(step("overview"))
    if low in ("missing values", "show missingness", "show missing values", "missingness") or re.fullmatch(
            r"which columns (?:have|contain)(?: the most)? missing (?:values|data)(?: and how many (?:\w+ )?are affected)?", low):
        return plan(step("missingness"))
    if low == "which numeric columns are most strongly correlated":
        return plan(step("correlation"))
    if low in ("how many rows", "count rows", "how many records", "count records"):
        return plan(step("aggregate", agg="count_rows"))
    return None


def _refuse(low: str) -> dict | None:
    if re.match(r"(?:please )?(?:can you )?(?:delete|remove|drop|erase|overwrite|edit|modify|update|replace) ", low) and \
            re.search(r"\b(rows?|records?|values?|data|cells?|entries|columns?)\b", low) and \
            not re.search(r"\b(chart|graph|plot|colou?r|bins?|intervals?|trendline|filter)\b", low):
        return decline("EDAgent never edits your uploaded data. You can leave rows out of an analysis with a filter instead, "
                       "for example “average Total for the South section”.")
    if re.match(r"(?:please )?(?:can you )?(?:e-?mail|send|share|post|upload|publish|message|text) ", low):
        return decline("EDAgent only analyses the uploaded file and cannot send or share anything. "
                       "Use the Reports tab to download results.")
    if re.search(r"\b(?:write|generate|create|give me)\b.*\b(?:code|python|sql|script)\b|\btrain\b.*\bmodel\b", low):
        return decline("EDAgent does not write or run code or train models. It computes approved statistics, charts and reports.")
    return None


def _unsupported(r: Reading, memory: Memory) -> dict | None:
    """Forecasts and causes: say so at once and offer the closest thing the data can support."""
    forecast = r.search(r"\b(?:predict|prediction|forecast|forecasting)\b|\bnext (?:year|month|week|semester|quarter|term)\b")
    # A column that happens to be called "Cause" has already been consumed, so it does not count.
    causal = any(not r.used[i] and w.key in ("cause", "causes", "caused", "causing") for i, w in enumerate(r.words))
    why = causal or r.search(r"\bwhy\b|\bwhat caus\w+\b|\breason for\b")
    if not (forecast or why):
        return None
    limitation = ("EDAgent describes the data it holds; it does not forecast future values." if forecast
                  else "The data can show what is associated, not what causes it." if causal
                  else "The data can show what is unusual or associated, not why it happened.")
    schema = r.schema
    where = restrict(r)
    rows = where.params()  # the offered analysis covers the same rows as the question
    numeric = r.column_list(schema.numeric)
    if r.entity and r.entity["column"] in schema.names:
        params = {"entity_column": r.entity["column"], "entity": r.entity["value"], **({"columns": numeric} if numeric else {})}
        return offer(limitation, "Compare the current record with the others", plan(step("compare_entity", **params)))
    measure = (numeric or [c for c in schema.numeric if ADDITIVE_NAMES.search(c)] or schema.numeric)
    if not measure:
        return decline(limitation)
    if forecast and schema.dates:
        spec = dict(chart_type="line", x=schema.dates[0], y=measure[0], agg="sum" if ADDITIVE_NAMES.search(measure[0]) else "mean")
        return offer(limitation, f"Show how {measure[0]} has changed over {schema.dates[0]}", plan(step("chart", **spec, **rows)))
    if causal and len(numeric) >= 2:
        return offer(limitation, f"Show how {numeric[0]} and {numeric[1]} vary together",
                     plan(step("correlation", columns=numeric[:2], method="pearson", **rows)))
    if why and len(schema.columns) > 1:
        return offer(limitation, f"Show what is associated with {measure[0]}", plan(step("associations", target=measure[0], **rows)))
    return offer(limitation, f"Show the distribution of {measure[0]}", plan(step("chart", chart_type="histogram", x=measure[0], **rows)))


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


def _paired(r: Reading) -> list[str]:
    """Columns with two or more values named ("East and North"): the question compares them."""
    return list(dict.fromkeys(c for _, c, _ in r.values if len({v for _, other, v in r.values if other == c}) > 1))


def _row_words(schema: Schema) -> set[str]:
    """Words that mean rows in this file: the usual row nouns and the nouns its identifier and name columns use."""
    named = {tokens(c)[0] for c in schema.identifiers + schema.names if tokens(c)}
    return ROW_NOUNS | _ROW_WORDS | named | {word + "s" for word in named | _ROW_WORDS}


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
    match = r.search(r"\b(daily|weekly|monthly|quarterly|yearly|annually)\b|\b(?:per|by|each|every) (day|week|month|quarter|year)\b")
    return _INTERVALS[match[1] or match[2]] if match else None


def _default_agg(r: Reading, measure: str) -> str:
    asked = _aggregates(r)
    if asked:
        return asked[0]
    if r.has("most", "contributed", "sold", "earns", "earned", "earn") or ADDITIVE_NAMES.search(measure):
        return "sum"
    return "mean"


def _bands(r: Reading, memory: Memory) -> dict | None:
    """Counts or summaries per value band: "how many students are in each 10 mark band of Total?"."""
    if not r.search(_BAND_WORDS) or _chart_type(r) or r.has(*_CHART_NOUNS):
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
        word = next(i for i, w in enumerate(r.words) if re.fullmatch(_BAND_WORDS, w.key))
        banded = next((c for at, c in sorted(r.columns) if at > word and c in numeric), numeric[-1])
        params.update(column=banded, target=next(c for c in numeric if c != banded), agg=asked[0])
    groups = _groups(r, where, r.schema.categories)
    if groups:
        params["group_by"] = groups[0]
    r.consume_words("frequency")
    return plan(step("bin_counts", **params, **where.params()))


def _chart(r: Reading, memory: Memory) -> dict | None:
    kind = _chart_type(r)
    schema = r.schema
    over_time = bool(r.search(r"\bover time\b|\btrend\b|\bchanged? over\b")) or _time_interval(r) is not None
    generic = r.has(*_CHART_NOUNS)
    distribution = r.has("distribution", "distributions")
    if not (kind or generic or distribution or over_time or r.search(_BAND_WORDS)):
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
    numeric, dates = _measures(r, where), _groups(r, where, schema.dates)
    groups = _groups(r, where, _labels(schema)) or _paired(r)[:1]
    if not kind:
        if over_time and (dates or schema.dates):
            kind = "line"
        elif any(k in options for k in banding.KEYS) or (distribution and numeric):
            kind = "histogram"
        elif distribution and groups:
            kind = "bar"
        elif generic:
            if r.has("this", "that", "it") and not (numeric or groups):
                return None
            kind = "scatter" if len(numeric) >= 2 else "bar" if groups else "histogram"
        else:
            return None
    if top and top[0] == "bottom" and kind != "bar":
        return None
    if kind == "line" and not (numeric or dates or schema.dates):
        return None
    spec: dict = {"chart_type": kind}

    def choose(message: str, columns: list[str], make) -> dict | None:
        return _choose_column(message, columns, lambda c: plan(step("chart", **{**spec, **make(c), **options, **rows})))

    if kind == "heatmap":
        if len(numeric) >= 2:
            spec["columns"] = numeric[:15]
    elif kind == "scatter":
        if len(numeric) < 2:
            return clarify("A scatter plot needs two numeric columns. Which two?") if numeric else None
        spec.update(x=numeric[0], y=numeric[1], color=groups[0] if groups else None)
    elif kind in ("histogram", "ecdf"):
        if not numeric and groups and kind == "histogram":
            spec.update(chart_type="bar", x=groups[0])
        elif not numeric:
            return choose(f"Which column should the {kind} show?", schema.numeric, lambda c: {"x": c})
        else:
            spec.update(x=numeric[0], color=groups[0] if groups else None)
    elif kind in ("box", "violin"):
        if not numeric:
            x = {"x": groups[0]} if groups else {}
            return choose(f"Which measurement should the {kind} plot show?", schema.numeric, lambda c: {"y": c, **x})
        spec.update(y=numeric[0], x=groups[0] if groups else None)
    elif kind == "line":
        x = (dates or schema.dates[:1] or numeric[1:2])
        if not x:
            return None
        measures = [c for c in numeric if c != x[0]]
        spec.update(x=x[0], y=measures[0] if measures else None, color=groups[0] if groups else None, interval=interval)
        if measures and (asked := _aggregates(r)):
            spec["agg"] = asked[0]
        elif measures and interval and ADDITIVE_NAMES.search(measures[0]):
            spec["agg"] = "sum"  # "monthly revenue" is each month's total, not its average row
            r.notes.append(f"Plotted the total {measures[0]} of each {interval}.")
    elif kind in ("bar", "pie", "donut"):
        if groups:
            spec["x"] = groups[0]
            if kind == "bar" and len(groups) > 1:
                spec["color"] = groups[1]
            if numeric:
                # A pie shows parts of a whole, so a measure is summed unless something else was asked.
                default = _default_agg(r, numeric[0]) if kind == "bar" else (_aggregates(r) or ["sum"])[0]
                spec.update(y=numeric[0], agg=default)
        elif numeric:
            spec["x"] = numeric[0]
        else:
            return choose(f"Which column should the {kind} chart show?", schema.categories, lambda c: {"x": c})
    axes = _axes(r)
    if axes and kind in ("scatter", "line", "bar", "box", "violin"):
        if kind == "scatter" and len(axes) == 1:  # the other numeric column takes the other axis
            (axis, column), = axes.items()
            axes["y" if axis == "x" else "x"] = next((c for c in numeric if c != column), None)
        spec.update({axis: column for axis, column in axes.items() if column})
    spec = {k: v for k, v in {**spec, **options}.items() if v is not None}
    return plan(step("chart", **spec, **rows))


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
    regroup = r.search(r"\b(?:group|split|colou?r|break)(?:ed)? (?:it |this |them |that )?(?:down )?by\b")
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
    spec = _converted(base, kind) if kind else base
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
    spec.update(options)
    if new := where.filters():
        if spec.get("filter_mode") == "any" or (where.any_of and spec.get("filters")):
            return None
        spec["filters"] = merge(spec.get("filters", []), new, adding(r))
        if where.any_of and len(new) > 1:
            spec["filter_mode"] = "any"
    return plan(step("chart", **{k: v for k, v in spec.items() if v is not None}))


# ---- comparisons ----------------------------------------------------------------------------------
def _record_target(r: Reading) -> dict | None:
    """How to compare the one record named by an identifier."""
    column, value = r.records[0]["column"], r.records[0]["value"]
    rows = r.schema.df[r.schema.df[column].astype("string").str.casefold() == str(value).casefold()]
    if len(rows) != 1 or not r.schema.names:
        return None
    name = r.schema.names[0]
    return {"entity_column": name, "entity": str(rows[name].iloc[0]), "target_filters": r.records[:1]}


def answer_open(pending: dict, text: str, df, overview: dict) -> dict | None:
    """Fill an open question ("Who do you mean?") from a reply that is only a name or identifier."""
    text = re.sub(r"(?i)^\s*(?:i meant?|it'?s|its|for|use)\s+", "", text.strip()).strip(" .?!")
    r = Reading(text, Schema(df, overview))
    template = steps_of(pending["template"])[0]
    if r.records and not r.leftover():
        target = _record_target(r)
    else:
        r.late_names()
        if r.entity and r.entity["column"] in r.schema.names and not r.leftover() and not _aggregates(r):
            target = {"entity_column": r.entity["column"], "entity": r.entity["value"]}
        elif r.schema.names and re.fullmatch(r"(?:[A-Z][\w.'’-]*\s*){1,5}", text) and text.split()[0].casefold() not in KEYWORDS:
            target = {"entity_column": r.schema.names[0], "entity": text}  # unknown label: the search reports it
        else:
            return None
    return plan(step(template["operation"], **{**template["params"], **target})) if target else None


def answer_identifier(pending: dict, text: str, df, overview: dict) -> dict | None:
    """A reply to "which one?" that is only an identifier, even one that is not among the options."""
    r = Reading(text, Schema(df, overview))
    if not r.records or r.leftover() or any(c not in r.schema.identifiers for c in r.column_list()):
        return None
    target, chosen = _record_target(r), next((p for p in pending["plans"] if p), None)
    if not target or not chosen or not any("entity" in s["params"] for s in steps_of(chosen)):
        return None
    return plan(*(step(s["operation"], **{**{k: v for k, v in s["params"].items() if k != "target_filters"}, **target, "match": "eq"})
                  if "entity" in s["params"] else s for s in steps_of(chosen)))


def _comparison_params(r: Reading, column: str, value: str) -> dict | None:
    """Parameters of a peer comparison: the target, the measurements and the reference cohort."""
    params: dict = {"entity_column": column, "entity": value}
    where = restrict(r, identities=False)  # the named record is the target, not a condition on the cohort
    if where.problem:
        return None
    metrics = _groups(r, where, r.schema.numeric)
    if not metrics and r.has("marks", "mark", "scores", "score", "grades", "grade"):
        metrics = [c for c in r.schema.numeric if _MEASURE_WORDS.search(c) and c not in {x.column for x in where.conditions}]
    if metrics:
        params["columns"] = metrics[:20]
    params.update(where.params(skip={column}))
    if r.has(*_CHART_NOUNS):
        params["visualize"] = True
    if r.search(r"\btop quartile\b"):
        choose = metrics or r.schema.numeric
        totals = [c for c in choose if "total" in c.casefold()]
        if len(choose) == 1 or len(totals) == 1:
            params["top_quartile_of"] = (totals or choose)[0]
    if r.has("exclude", "excluding") and r.has("incomplete"):
        params["complete_cases"] = r.schema.numeric[:20]
        r.consume_words("exclude", "excluding")
    return params


def _comparing(r: Reading, column: str, value: str, **extra) -> dict | None:
    params = _comparison_params(r, column, value)
    return plan(step("compare_entity", **params, **extra)) if params else None


def _compare(r: Reading, memory: Memory) -> dict | None:
    stacked = r.search(r"\b(?:stacks?|measures?|sizes?) up\b")
    if stacked:
        r.consume_words("stack", "stacks", "measure", "measures", "size", "sizes")
    performing = r.search(r"\bhow (?:did|has|is|was|does) .+? (?:do|done|doing)\b")
    if performing:
        r.consume_words("do", "done", "doing")
    peers, doing = r.has(*_PEERS), r.has(*_COMPARE) or bool(stacked or performing)
    if not (peers or doing) or not r.schema.names:
        return None
    r.late_names()
    if r.entity and r.entity["column"] in r.schema.names:
        return _comparing(r, r.entity["column"], r.entity["value"])
    if r.records:  # a record named by identifier
        target = _record_target(r)
        if not target:
            return None
        return _comparing(r, target["entity_column"], target["entity"], target_filters=target["target_filters"])
    named = re.match(r"(?i)(?:please )?compare (.+?)(?:['’]s [\w ]+?)? (?:with|to|against|versus|vs\.?) (?:the |his |her |their )?"
                     r"(?:rest|class|classmates|peers|others|other \w+|everyone|cohort|dataset)\b", r.text)
    if named and named[1][:1].isupper() and not r.has(*_PEOPLE):
        for i, word in enumerate(r.words):
            if named.start(1) <= word.start < named.end(1):
                r.used[i] = True
        return _comparing(r, r.schema.names[0], named[1])
    return None


def _follow_up_compare(r: Reading, memory: Memory) -> dict | None:
    people = r.has(*_PEOPLE)
    singular = r.has("he", "she", "him", "his", "her", "hers")
    if r.has("they", "them", "their") and not singular and memory.focus in ("rows", "query"):
        return None  # after a list or a total, "their" means those rows, not the person discussed earlier
    compared = bool(memory.last and memory.last["operation"] == "compare_entity")  # "this" is the comparison
    if not memory.entity:
        # "their average Total" after a condition speaks of the rows just described, not of one person.
        rows = not singular and (_aggregates(r) or r.values or restrict(r.copy(), identities=False).conditions)
        if people and not rows and r.schema.names and (r.has(*_COMPARE) or r.column_list(r.schema.numeric)):
            r.late_names()
            if not r.entity and (template := _comparing(r, r.schema.names[0], "")):
                return clarify("Who do you mean? Type a name or an identifier.", kind="open", template=template)
        return None
    base = {"entity_column": memory.entity["column"], "entity": memory.entity["value"], "match": "eq",
            **({"target_filters": memory.entity["target_filters"]} if memory.entity.get("target_filters") else {}),
            **(memory.comparison or {})}
    if compared:
        previous = memory.last["params"]
        if re.fullmatch(r"(?:now )?(?:show|chart|plot|graph|visuali[sz]e) (?:this|that|it)(?: comparison)?(?: graphically| as a (?:bar )?(?:chart|graph|plot))?[ .?!]*|show (?:this|that|it) graphically", r.low):
            return plan(step("compare_entity", **{**previous, "visualize": True}))
        if r.has("incomplete") and r.has("exclude", "excluding"):
            r.consume_words("exclude", "excluding", "assessments", "assessment", "scores")
            return plan(step("compare_entity", **{**previous, "complete_cases": r.schema.numeric[:20]}))
        if r.search(r"\btop quartile\b"):
            metrics = previous.get("columns") or r.schema.numeric
            totals = [c for c in metrics if "total" in c.casefold()]
            if len(metrics) == 1 or len(totals) == 1:
                return plan(step("compare_entity", **{**previous, "top_quartile_of": (totals or metrics)[0]}))
        if r.search(r"^(?:and |now )?(?:(?:only|just) )?(?:against|versus|vs|within|among|only|just)\b"):  # another cohort
            probe = r.copy()
            where = restrict(probe, identities=False)
            cohort = where.filters(skip={memory.entity["column"]})
            if cohort and not (where.problem or where.any_of):
                r.used, r.restriction = probe.used, where
                return plan(step("compare_entity", **{**previous, "filters": merge(previous.get("filters", []), cohort, adding(r))}))
    returning = re.fullmatch(r"(?i)(?:and |now |ok(?:ay)?,? )?(?:go(?:ing)? )?back to (.+?)[ .?!]*", r.text)
    if returning and memory.comparison is not None:
        r.consume_words("go", "going", "back")
        r.late_names()
        if r.entity and r.entity["column"] in r.schema.names:
            return plan(step("compare_entity", **memory.comparison, entity_column=r.entity["column"], entity=r.entity["value"]))
    other = re.fullmatch(r"(?i)(?:and |now )?(?:do (?:the )?same(?: comparison)? for|same(?: comparison| thing)? for|how about|"
                         r"what about|and for|now for|and|also) (.+?)[ .?!]*", r.text)
    comparing = memory.focus == "compare"  # an overview or chart in between does not change the subject
    if other and memory.focus in ("compare", "lookup"):  # the same question about someone else
        r.late_names()
        if r.entity and r.entity["column"] in r.schema.names:
            who = {"entity_column": r.entity["column"], "entity": r.entity["value"]}
            if comparing:
                return plan(step("compare_entity", **(memory.comparison or {}), **who))
            if memory.last and memory.last["operation"] == "lookup_rows":
                shown = {k: v for k, v in memory.last["params"].items() if k == "columns"}
                return plan(step("lookup_rows", **who, **shown))  # the typed name is resolved like any other
    metrics = r.column_list(r.schema.numeric)
    if not metrics and r.has("marks", "mark", "scores", "grades"):
        metrics = [c for c in r.schema.numeric if _MEASURE_WORDS.search(c)]
    about_person = people and (r.has(*_COMPARE) or r.has("do", "did", "about", "score", "scored", "get", "got") or metrics)
    fragment = (memory.focus in ("compare", "lookup") and metrics and not _aggregates(r)
                and re.match(r"(?:and|what about|how about|now|also|only|just|in)\b", r.low))
    if not (about_person or fragment) or r.entity:
        return None
    asks_value = metrics and r.search(r"^(?:and )?what(?: is| was| are| were)? (?:his|her|their) ")
    wants_value = memory.focus == "lookup" if fragment else asks_value or (r.has("score", "scored", "get", "got") and not comparing)
    if wants_value and not r.has(*_COMPARE):
        one = {"filters": base["target_filters"]} if base.get("target_filters") else {}  # tells shared names apart
        return plan(step("lookup_rows", entity_column=base["entity_column"], entity=base["entity"], match="eq",
                         **({"columns": metrics} if metrics else {}), **one))
    extra = _comparison_params(r, base["entity_column"], base["entity"])
    if extra is None:
        return None
    params = {**base, **extra}
    if "filters" in extra:
        params["filters"] = merge(base.get("filters", []), extra["filters"], adding(r))
    if "columns" not in extra or r.has("improve", "improvement", "weak", "weakest"):
        params.pop("columns", None)
    return plan(step("compare_entity", **params))


# ---- shares and thresholds ------------------------------------------------------------------------
def _threshold(r: Reading, memory: Memory) -> dict | None:
    """"Customers whose total revenue is above 500": groups kept or left out by their own figure."""
    if _chart_type(r) or r.has(*_CHART_NOUNS):
        return None
    where = restrict(r, thresholds=True)
    if where.problem or len(where.having) != 1:
        return None
    wanted = where.having[0]
    if _aggregates(r) or _groups(r, where, r.schema.numeric):
        return None  # a second calculation over the qualifying groups is not one table
    return plan(step("group_aggregate", group_by=wanted["group"], agg=wanted["agg"],
                     **({"target": wanted["target"]} if "target" in wanted else {}),
                     having={"op": wanted["op"], "value": wanted["value"]}, **where.params()))


def _share(r: Reading, memory: Memory) -> dict | None:
    """"What percentage of East orders are Widget?": the rows meeting one condition out of those meeting another.

    Conditions before the linking verb describe the whole and those after it the part; a single
    condition is the part of everything. A numeric column that is not a condition is shared by sum.
    """
    keys = [w.key for w in r.words]
    word = next((i for i, key in enumerate(keys) if re.fullmatch(_SHARE_WORD, key) or keys[i:i + 2] == ["per", "cent"]), None)
    if word is None or _chart_type(r) or r.has(*_CHART_NOUNS):
        return None
    r.consume(word, word + (2 if keys[word] == "per" else 1))
    r.consume_words("belong", "belongs", "fall", "falls", "account", "accounts", "contribute", "contributes", "represent",
                    "represents", "generated", "generate", "made", "make", "placed", "out")
    where = restrict(r)
    if where.problem or any(not r.used[i] and key in ("higher", "lower", "increase", "decrease", "change", "growth", "difference")
                            for i, key in enumerate(keys)):
        return None
    for position, column in r.columns:  # "what percentage recommend": naming a yes/no column asks for its yes rows
        labels = yes_no_labels(r, column)
        if (labels and position not in where.subjects and not (position and keys[position - 1] in ("by", "per", "each", "across"))
                and all(c.column != column for c in where.conditions)):
            where.conditions.append(Condition(column, "eq", labels[True], position, position + 1))
            where.subjects.add(position)
    asked = set(_aggregates(r))
    if asked - {"sum"}:
        return None
    link = next((i for i in range(word + 1, len(keys))
                 if keys[i] in _SHARE_LINKS and not any(c.start <= i < c.end for c in where.conditions)), None)
    measures = [(at, c) for at, c in sorted(r.columns) if c in r.schema.numeric and at not in where.subjects]
    if len(measures) > 1 or (measures and link is not None and measures[0][0] > link):
        return None
    measure = {"agg": "sum", "target": measures[0][1]} if measures else {"agg": "count_rows"}
    groups = list(dict.fromkeys(c for at, c in sorted(r.columns) if c in r.schema.categories and at not in where.subjects
                                and at and keys[at - 1] in ("by", "per", "each", "across")))
    found = sorted(where.conditions, key=lambda c: c.start)
    if link is None:
        one_list = len({(c.column, c.op) for c in found}) == 1 and found[0].op == "eq" if found else False
        if len(found) > 1 and not (one_list or where.any_of):
            return None  # nothing says which condition is the whole and which the part
        whole, part = [], found
    else:
        whole, part = [c for c in found if c.start < link], [c for c in found if c.start >= link]
        if not part:
            whole, part = [], whole
    if len(groups) > 1 or ((where.any_of or where.outside) and whole and part):
        return None
    if not part:  # "share of revenue by region"
        return plan(step("group_aggregate", group_by=groups[0], percent_contribution=True, **measure)) if groups else None
    params = {"part": Restriction(part).filters(), **measure, **Restriction(whole).params()}
    if where.any_of and len(params["part"]) > 1:
        params["part_mode"] = "any"
    if groups:
        params["group_by"] = groups[0]
    return plan(step("share", **params))


# ---- tables ---------------------------------------------------------------------------------------
def _missing(r: Reading, memory: Memory) -> dict | None:
    mentioned = r.has("missing", "blank", "null", "empty", "missingness")
    where = restrict(r)
    absent = [c.column for c in where.conditions if c.op == "is_null"]
    if where.problem or not (absent or mentioned):
        return None
    if not r.column_list():
        if r.search(r"\bwhich columns?\b"):
            r.used = [True] * len(r.used)
        return plan(step("missingness"))
    counting = r.search(_COUNTING)
    if not (counting or r.has("show", "list", "find", "which")):
        return None
    filtered = {c.column for c in where.conditions}
    target = absent[0] if absent else next((c for c in r.column_list() if c not in filtered), None)
    if not target:
        return None
    if counting and len(absent) <= 1:
        others = Restriction([c for c in where.conditions if not (c.op == "is_null" and c.column == target)], any_of=where.any_of)
        return plan(step("aggregate", agg="count_missing", target=target, **others.params()))
    if counting:
        return plan(step("aggregate", agg="count_rows", **where.params()))
    if absent:
        return plan(step("lookup_rows", **where.params()))
    if where.any_of:
        return None
    return plan(step("lookup_rows", filters=[*where.filters(), {"column": target, "op": "is_null"}]))


def _outliers(r: Reading, memory: Memory) -> dict | None:
    if not r.has("outlier", "outliers", "anomaly", "anomalies", "unusual"):
        return None
    where = restrict(r)
    if where.problem:
        return None
    numeric, rows = _measures(r, where), where.params()
    if numeric:
        return plan(step("outliers", column=numeric[0], **rows))
    return _choose_column("Which measurement should I screen for outliers?", r.schema.numeric,
                          lambda c: plan(step("outliers", column=c, **rows)))


def _insights(r: Reading, memory: Memory) -> dict | None:
    """"What is interesting here?": the automatic analysis, with any columns named as its focus."""
    if not r.search(_INSIGHTS) or r.entity or r.records or r.has("outlier", "outliers", "missing"):
        return None
    depth = "detailed" if r.search(r"\b(?:detailed|deep|thorough|comprehensive|full|in.depth)\b") else "quick"
    r.consume_words("detailed", "deep", "thorough", "comprehensive", "full", "depth", "in-depth", "quick", "brief", "eda",
                    "exploratory", "tell", "run", "perform", "there", "here")
    where = restrict(r)
    if where.problem:
        return None
    filtered = {c.column for c in where.conditions}
    focus = [c for c in r.column_list() if c not in filtered]
    return plan(step("insights", depth=depth, **({"objective": ", ".join(focus)} if focus else {}), **where.params()))


def _associations(r: Reading, memory: Memory) -> dict | None:
    """"What goes with Total?": how every other column is associated with the one named."""
    if not r.search(_ASSOCIATED) or r.entity or r.records:
        return None
    if r.search(_CAUSE_WORDS):
        r.notes.append("EDAgent measures association; it cannot show what causes or drives a value.")
    r.consume_words("influence", "influences", "affect", "affects", "drive", "drives", "determine", "determines", "impact",
                    "impacts", "linked", "connected", "differentiate", "differentiates", "matter", "matters", "strongly",
                    "closely", "variables", "variable")
    where = restrict(r)
    targets = [c for c in r.column_list() if c not in {x.column for x in where.conditions}]
    if where.problem or len(targets) != 1:
        return None
    return plan(step("associations", target=targets[0], **where.params()))


def _group_difference(r: Reading, memory: Memory) -> dict | None:
    """"Is there a difference in Total between sections?": group summaries with a test."""
    if not r.search(_DIFFERENCE) or r.entity or r.records:
        return None
    r.consume_words("significant", "significantly", "statistically", "there", "test", "gap", "do", "does")
    where = restrict(r)
    if where.problem or "sum" in _aggregates(r):  # a difference between totals is a grouped total, not a rank test
        return None
    numeric = _measures(r, where)
    groups = _groups(r, where, r.schema.categories) or _paired(r)[:1]
    if not groups and len(r.values) == 1:
        groups = [r.values[0][1]]
    if len(numeric) != 1 or len(groups) != 1:
        return None
    # One named value of the grouping column still means "compare it with the other groups".
    return plan(step("group_compare", group_by=groups[0], target=numeric[0], **where.params(skip=set(groups))))


def _relationship(r: Reading, memory: Memory) -> dict | None:
    together = r.search(r"\b(?:move|moves|vary|varies|go|goes|rise|rises|change|changes) together\b")
    if not (together or r.has("correlation", "correlations", "correlated", "correlate", "relationship", "relationships",
                              "related", "association")):
        return None
    if together:
        r.consume_words("move", "moves", "vary", "varies", "go", "goes", "rise", "rises", "together", "tend")
    method = "spearman" if r.has("spearman") else "pearson"
    r.consume_words("spearman", "pearson")
    where = restrict(r)
    if where.problem:
        return None
    numeric = [c for c in r.column_list(r.schema.numeric) if c not in {x.column for x in where.conditions}]
    if len(numeric) >= 2:
        return plan(step("correlation", columns=numeric[:15], method=method, **where.params()))
    return plan(step("correlation", method=method, **where.params())) if not numeric else None


def _ranked_groups(r: Reading, measure: str, group: str) -> tuple[str, str | None]:
    """The aggregation and sort order asked for by wording such as "highest average Total"."""
    def says(*keys: str) -> bool:  # words not already used, as "higher than 50" is by its filter
        return any(not r.used[i] and w.key in keys for i, w in enumerate(r.words))

    lows = ("lowest", "least", "worst", "bottom", "lower", "smallest", "fewest")
    highs = ("highest", "most", "best", "top", "higher", "greater", "largest", "peak", "busiest")
    order = "asc" if says(*lows) and not says(*highs) else None
    asked = _aggregates(r)
    ranking = says("highest", "lowest", "most", "least", "largest", "smallest", "higher", "lower", "greater", "peak", "busiest")
    if ranking:
        asked = [a for a in asked if a not in ("max", "min")]
    if ranking and not asked:
        agg = "sum" if r.has("most", "least") or ADDITIVE_NAMES.search(measure) else "mean"
        r.notes.append(f"Interpreted “highest” or “lowest” by comparing the {'total' if agg == 'sum' else 'average'} {measure} of each {group}.")
    else:
        agg = asked[0] if asked else _default_agg(r, measure)
    r.consume_words("peak", "busiest", "fewest")
    return agg, order


def _period(r: Reading, memory: Memory) -> dict | None:
    """"In which month was total Revenue the highest?": periods of a date column ranked by a total or an average."""
    asked = r.search(r"\b(?:which|what) (day|week|month|quarter|year)\b")
    if not asked or not r.schema.dates or any(r.words[at].key.startswith(asked[1]) for at, _ in r.columns):
        return None
    unit = asked[1]
    where = restrict(r)
    if where.problem:
        return None
    filtered = {c.column for c in where.conditions}
    numeric = [c for c in _groups(r, where, r.schema.numeric) if c not in filtered]
    if numeric:
        agg, order = _ranked_groups(r, numeric[0], unit)
        measure = {"target": numeric[0]}
    elif r.has("most", "fewest", "least", "busiest", "many"):
        agg, order, measure = "count_rows", "asc" if r.has("fewest", "least") else None, {}
        r.consume_words("fewest", "busiest")
    else:
        return None
    dates = _groups(r, where, r.schema.dates) or r.schema.dates
    return plan(step("group_aggregate", group_by=dates[0], interval=unit, agg=agg, **measure,
                     **({"order": order} if order else {}), **where.params()))


def _count(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    ranked = r.search(r"\b(most|fewest|least)\b(?: number of)? (\w+)")
    ranked = ranked if ranked and ranked[2] in _row_words(schema) else None  # "which team has the most tickets"
    if not (r.search(_COUNTING) or ranked):
        return None
    top = top_count(r)
    where = restrict(r)
    if where.problem or (_groups(r, where, schema.numeric) and _aggregates(r)):
        return None  # "the count and the average of ..." is a grouped table
    columns = _groups(r, where, schema.columns)
    rows = where.params()
    if r.has("distinct", "unique", "different") and columns:
        return plan(step("aggregate", agg="count_distinct", target=columns[0], **rows))
    if r.has("valid") and columns:
        return plan(step("aggregate", agg="count_valid", target=columns[0], **rows))
    groups = _groups(r, where, schema.categories)
    if groups and (r.search(r"\b(?:each|per|by|in every|every)\b") or ranked or top):
        order = {"order": "asc"} if (ranked and ranked[1] != "most") or (top and top[0] == "bottom") else {}
        limit = {"top_n": top[1]} if top else {}
        return plan(step("group_aggregate", group_by=groups[0], agg="count_rows", **order, **limit, **rows))
    if ranked or top:
        return None
    # "how many customers" asks for different customers, never for the number of rows.
    asked = re.search(r"\bhow many (\w+)", r.low)
    kind = asked and next((c for c in columns if c in schema.categories + schema.names and asked[1] in plurals(c)), None)
    if kind:
        if any(c.column in schema.numeric for c in where.conditions):
            return None  # "customers with Revenue above 500": per row or in total is not for us to guess
        return plan(step("aggregate", agg="count_distinct", target=kind, **rows))
    if not rows and columns and not r.search(r"\brows?\b|\brecords?\b"):
        return None
    return plan(step("aggregate", agg="count_rows", **rows))


def _rank(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    single = r.search(r"\b(?:who|which (?:student|person|record|row|entry|item))\b") and r.search(r"\b(highest|lowest|most|least|best|worst|top|bottom|maximum|minimum)\b")
    top = top_count(r)
    if not (top or single):
        return None
    where = restrict(r)
    numeric = _measures(r, where)
    if where.problem or not numeric:
        return None
    # A label that is almost unique ("Student Name") names individual rows, even if two people
    # share one. Ranking any other label means totalling its rows, which `_group` does.
    filtered = {column for _, column, _ in r.values}
    groups = [c for c in _groups(r, where, _labels(schema)) if c not in filtered]
    if any(g not in schema.names or schema.df[g].nunique() <= 0.9 * len(schema.df) for g in groups):
        return None
    if set(_aggregates(r)) & {"mean", "median", "std"}:
        return None  # "the average of the top 10" is a calculation over a ranking, which is not supported
    order, top_n = top or ("bottom" if r.has("lowest", "least", "worst", "bottom", "minimum") else "top", 1)
    return plan(step("rank", column=numeric[0], columns=(schema.names + schema.identifiers)[:4], order=order, top_n=top_n,
                     **where.params()))


def _lookup(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    if _aggregates(r):
        return None
    asked = r.has("record", "records", "details", "detail", "show", "find", "what", "list", "get", "give", "display", "who", "which", "profile", "information")
    if not asked and not r.records:
        return None
    where = restrict(r)
    ranking = any(not r.used[i] and w.key in _SUPERLATIVES for i, w in enumerate(r.words))
    if where.problem or ranking:  # "which region sold the most" needs totals; a list of rows does not answer it
        return None
    columns = r.column_list()
    named = r.entity if r.entity and r.entity["column"] in schema.names else None
    left_out = named and any(c.column == named["column"] and c.op == "ne" for c in where.conditions)
    if named and not left_out:
        wanted = [c for c in columns if c != named["column"]]
        return plan(step("lookup_rows", entity_column=named["column"], entity=named["value"],
                         **({"columns": wanted} if wanted else {}), **where.params(skip={named["column"]})))
    rows = where.params()
    if not rows or not (r.records or left_out or r.has("show", "find", "list", "get", "give", "display", "which", "who")):
        return None
    shown = [c for c in dict.fromkeys(schema.names[:1] + columns) if c not in {f["column"] for f in r.records}]
    return plan(step("lookup_rows", **rows, **({"columns": shown} if columns else {})))


def _group(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    top = top_count(r)
    where = restrict(r)
    if where.problem:
        return None
    numeric = _measures(r, where)
    paired = _paired(r)
    groups = _groups(r, where, _labels(schema)) or paired[:1]
    cue = r.search(r"\b(?:by|per|each|across|between|which|rank|compare|top|bottom|for every)\b")
    if not (groups and numeric and (cue or top)):
        return None
    # "How does East compare by section?" shows every section; "by section for East" shows East.
    reference = r.has(*_COMPARE) or r.search(r"\b(?:other|others|rest)\b")
    extra: dict = where.params(skip=set(groups) - set(paired) if reference else set())
    if top:
        extra.update(top_n=top[1], order="asc" if top[0] == "bottom" else "desc")
    agg, order = _ranked_groups(r, numeric[0], groups[0])
    if order:
        extra.setdefault("order", order)
    keys = groups[0] if len(groups) == 1 else groups[:3]
    asked = _aggregates(r)
    counted = r.search(r"\b(?:count|number) of (\w+)")
    counted = bool(counted and asked and counted[1] in _row_words(schema))  # "the number of tickets and average hours"
    if len(numeric) > 1 or counted:  # every measure named, never just the first
        metrics = [{"agg": a, "target": c} for c in numeric[:4] for a in (asked or [_default_agg(r, c)])[:3]]
        return plan(step("group_aggregate", group_by=keys, metrics=[{"agg": "count_rows"}] * counted + metrics, **extra))
    return plan(step("group_aggregate", group_by=keys, target=numeric[0], agg=agg, **extra))


def _aggregate(r: Reading, memory: Memory) -> dict | None:
    if not r.column_list(r.schema.numeric):
        return None
    where = restrict(r)
    asked, numeric = _aggregates(r), _measures(r, where)
    if where.problem:
        return None
    if not asked:
        # "How much revenue came from Widget?", "units in March": an amount that adds up means its total.
        if not (len(numeric) == 1 and ADDITIVE_NAMES.search(numeric[0]) and (where.conditions or r.search(r"\bhow much\b"))
                and not r.search(r"\b(?:which|who|what|show|list|find|each|per|by)\b")):
            return None
        asked = ["sum"]
        r.notes.append(f"Added up {numeric[0]}; ask for the average or another summary if you meant that.")
    if len(asked) == 1 and len(numeric) == 1:
        return plan(step("aggregate", agg=asked[0], target=numeric[0], **where.params()))
    metrics = [{"agg": a, "target": c} for c in numeric[:4] for a in asked[:3]]
    return plan(step("aggregate", metrics=metrics, **where.params()))


def _describe(r: Reading, memory: Memory) -> dict | None:
    if not r.has("describe", "summarize", "summarise", "summary"):
        return None
    where = restrict(r)
    columns = _groups(r, where, r.schema.columns) or r.column_list()
    if where.problem or len(columns) != 1:
        return None
    return plan(step("describe_column", column=columns[0], **where.params(skip={columns[0]})))


# ---- follow-ups to a table ------------------------------------------------------------------------
FOLLOW_UP_OPENING = re.compile(r"(?:and|what about|how about|now|also|only|just|for|by|in|exclude|excluding|except|without|but|make (?:it|that)|sort)\b")
_ASCENDING = r"\b(?:smallest|lowest|fewest|least|bottom) first\b|\bascending\b"
_DESCENDING = r"\b(?:largest|biggest|highest|most|top) first\b|\bdescending\b"


def lifted(r: Reading, filters: list[dict]) -> set[str]:
    """"... for all cities" or "and overall?": earlier conditions the follow-up lifts."""
    columns = {f["column"] for f in filters}
    if r.has("overall", "everyone", "everything") or r.search(r"\ball (?:rows|records|of them)\b"):
        return columns
    named = [(at, c) for at, c in r.columns if at and r.words[at - 1].key in ("all", "every", "any") and c in columns]
    for item in named:
        r.columns.remove(item)
    return {c for _, c in named}


_CLEAR_FILTERS = re.compile(r"(?:and |now )?(?:please )?(?:(?:remove|clear|drop|reset|lift) (?:(?P<which>that|this|the last|the|my|all|"
                            r"all the|all of the|every) )?(?:(?P<column>.+?) )?(?P<noun>filters?)|without (?:any )?filters?|no filters?)(?: please)?")
_RESIZE = re.compile(r"(?:and |now )?(?:make (?:it|that)|change (?:it|that) to) (?:the )?(?:(?P<end>top|bottom) )?"
                     r"(?P<count>\d{1,2}|two|three|four|five|six|seven|eight|nine|ten)(?: instead| please)?")
_RESTORE = re.compile(r"(?:and |now )?(?:add|include|bring|put) (?P<value>.+?) (?:back(?: in)?|again|too|as well)(?: please)?")


def _edit_previous(r: Reading, memory: Memory) -> dict | None:
    """Edits that name no new analysis: clearing a filter, resizing a ranking, putting a left-out value back.

    Each pattern must match the whole message, so these plans need no further coverage check.
    """
    if not memory.last:
        return None
    operation, params = memory.last["operation"], dict(memory.last["params"])
    low, filters = r.low.strip(" .?!"), list(params.get("filters", []))
    if match := _CLEAR_FILTERS.fullmatch(low):
        column = next((c for c in r.schema.columns if c.casefold() == match["column"]), None) if match["column"] else None
        if match["column"] and not column:
            return None
        if column:
            kept = [f for f in filters if f["column"] != column]
        else:  # "that filter" is the latest one; "the filters" and "all filters" are all of them
            single = match["noun"] == "filter" and match["which"] in ("that", "this", "the last", "the")
            kept = filters[:-1] if single else []
        if kept == filters:
            return decline("The previous result used no such filter, so there is nothing to remove.")
        r.notes.append(f"Removed the {', '.join(dict.fromkeys(f['column'] for f in filters if f not in kept))} condition.")
        filters = kept
    elif match := _RESIZE.fullmatch(low):
        if "top_n" not in params:
            return None
        params["top_n"] = NUMBER_WORDS.get(match["count"]) or int(match["count"])
        if match["end"]:
            key, low_end = ("order", "bottom") if operation == "rank" else ("sort", "ascending") if operation == "chart" else ("order", "asc")
            params.pop(key, None)
            if match["end"] == "bottom":
                params[key] = low_end
    elif match := _RESTORE.fullmatch(low):
        found = [(c, v) for _, c, v in r.values if fold(str(v)) == fold(match["value"])]
        if len(found) != 1:
            return None
        column, value = found[0]
        held = [f for f in filters if f["column"] == column]
        if not held or params.get("filter_mode") == "any":
            return None
        if all(f["op"] == "ne" for f in held):
            filters = [f for f in filters if not (f["column"] == column and fold(str(f["value"])) == fold(str(value)))]
        elif len(held) == 1 and held[0]["op"] in ("eq", "in"):
            values = held[0]["value"] if held[0]["op"] == "in" else [held[0]["value"]]
            filters[filters.index(held[0])] = {"column": column, "op": "in", "value": [*values, value]}
        else:
            return None
    else:
        return None
    r.consume(0, len(r.words))
    params.pop("filters", None)
    if filters:
        params["filters"] = filters
    else:
        params.pop("filter_mode", None)
    return plan(step(operation, **params))


def _follow_up_query(r: Reading, memory: Memory) -> dict | None:
    """A fragment that changes one part of the previous calculation and keeps the rest."""
    if not memory.query or memory.focus != "query" or (memory.last or {}).get("operation") == "chart":
        return None
    operation = memory.query["operation"]
    if operation not in ("aggregate", "group_aggregate", "associations", "bin_counts", "rank", "share"):
        return None
    sorting = "asc" if r.search(_ASCENDING) else "desc" if r.search(_DESCENDING) else None
    short = len(r.words) <= 7 and (sorting or r.has("instead", "only", "ones"))
    if not (FOLLOW_UP_OPENING.match(r.low) or short):
        return None
    params = dict(memory.query["params"])
    if operation == "associations":
        columns = r.column_list()
        return plan(step(operation, **{**params, "target": columns[0]})) if len(columns) == 1 else None
    changed = False
    binning = _binning(r) if operation == "bin_counts" else {}
    if binning:
        params = {k: v for k, v in params.items() if k not in banding.KEYS} | binning
        changed = True
    top = top_count(r)
    if sorting:
        r.consume_words("first", "smallest", "lowest", "fewest", "least", "largest", "biggest", "highest", "most", "top", "bottom", "sort")
    found = comparisons(r)
    if params.get("having") and len(found) == 1 and len(found[0][2]) == 1 and not r.column_list(r.schema.numeric):
        start, end, ((op, value),) = found[0]  # "and above 20000?" moves the threshold on the groups
        params["having"], changed = {"op": op, "value": value}, True
        r.consume(start, end)
    dropped = lifted(r, params.get("filters", []))
    where = restrict(r, previous=params.get("filters"))
    if where.problem or where.having:
        return None
    numeric, groups = _groups(r, where, r.schema.numeric), _groups(r, where, r.schema.categories)
    asked = _aggregates(r)
    if operation == "bin_counts":
        if numeric:
            params["column"], changed = numeric[0], True
    elif operation == "rank":
        if groups or asked:
            return None
        if numeric:
            params["column"], changed = numeric[0], True
        if top:
            params.update(order=top[0], top_n=top[1])
            changed = True
        elif sorting:
            params["order"], changed = "bottom" if sorting == "asc" else "top", True
    elif operation == "share":
        if numeric or groups or asked or top or sorting:
            return None
    else:
        if numeric:
            params.pop("metrics", None)
            params["target"], changed = numeric[0], True
            if params.get("agg") in (None, "count_rows"):
                params["agg"] = "mean"
        if groups and (operation == "group_aggregate" or r.search(r"\b(?:by|per|each)\b")):
            operation, params["group_by"], changed = "group_aggregate", groups[0], True
            params.pop("interval", None)
            kept = [f for f in params.get("filters", []) if not (f["column"] == groups[0] and f["op"] in ("eq", "in"))]
            if len(kept) < len(params.get("filters", [])):
                r.notes.append(f"Removed the earlier {groups[0]} condition to show every group.")
                params["filters"] = kept
        if asked:
            params.pop("metrics", None)
            params["agg"], changed = asked[0], True
            if asked[0] != "count_rows" and not params.get("target"):
                return None
        if top or sorting:
            if operation != "group_aggregate":
                return None
            params["order"] = ("asc" if top[0] == "bottom" else "desc") if top else sorting
            if top:
                params["top_n"] = top[1]
            changed = True
    new = where.filters()
    if new or dropped:
        # After a share, a condition on a column of the part changes the part; any other changes the whole.
        of_part = operation == "share" and new and {f["column"] for f in new} <= {f["column"] for f in params["part"]}
        key, mode = ("part", "part_mode") if of_part else ("filters", "filter_mode")
        earlier = [f for f in params.get(key, []) if f["column"] not in dropped]
        if earlier and (params.get(mode) == "any" or where.any_of):
            return None
        merged = merge(earlier, new, adding(r))
        params.pop(key, None)
        if merged:
            params[key] = merged
        if where.any_of and len(new) > 1:
            params[mode] = "any"
        elif not earlier:
            params.pop(mode, None)
        changed = True
    return plan(step(operation, **{k: v for k, v in params.items() if v != []})) if changed else None


# Order matters: more specific readings of a question are tried first.
_BUILDERS = (_edit_previous, _follow_up_chart, _threshold, _share, _bands, _chart, _compare, _follow_up_compare, _insights, _missing, _outliers,
             _associations, _group_difference, _relationship, _period, _count, _follow_up_query, _rank, _lookup, _group,
             _aggregate, _describe)
# These carry the previous request forward themselves; the others read a message on its own.
_FOLLOW_UPS = (_follow_up_chart, _follow_up_compare, _follow_up_query)


# ---- checks on a finished plan --------------------------------------------------------------------
def strings(value) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return [str(value)]


def covers(r: Reading, result: dict, *, listings: bool = False) -> bool:
    """Whether every column, value, identifier and name the question mentions is part of the plan.

    A builder that reads two columns and computes with one would answer a different question.
    With `listings`, a record listing that names no columns counts as showing all of them.
    """
    steps = steps_of(result)
    params = [s["params"] for s in steps]
    said = {fold(s) for s in strings(params)}  # labels may differ in case from the file; execution resolves them
    objective = " ".join(str(p.get("objective", "")) for p in params)
    grouped = {c for p in params for key in ("group_by", "x", "color") if p.get(key) for c in strings(p[key])}
    whole_table = any(s["operation"] in ("overview", "missingness") or s["params"].get("chart_type") == "missing"
                      or (listings and s["operation"] == "lookup_rows" and not s["params"].get("columns")) for s in steps)
    columns = [] if whole_table else [c for c in r.column_list() if c not in r.schema.names]  # "student" is only a noun
    names = []  # what the plan may call the record the question names: as typed, or as the one label that matched
    if r.entity:
        names = [r.entity["value"]] + (r.entity["candidates"] if len(r.entity.get("candidates", [])) == 1 else [])
    return (all(fold(c) in said or c in objective for c in columns)
            and all(fold(str(value)) in said or column in grouped for _, column, value in r.values)
            and all(fold(str(f["value"])) in said for f in r.records)
            and (not r.entity or any(fold(str(n)) in said for n in names) or r.entity["column"] in grouped))


def _shows_shares(item: dict) -> bool:
    p = item["params"]
    return (item["operation"] in ("share", "crosstab", "compare_entity", "insights", "missingness", "value_counts")
            or bool(p.get("percent_contribution")) or p.get("barmode") == "percent" or p.get("chart_type") in ("pie", "donut", "missing"))


def unapplied(r: Reading, result: dict) -> bool:
    """Whether wording that changes the answer is missing from the plan, even though each word is familiar."""
    steps = steps_of(result)
    params = [s["params"] for s in steps]
    conditions = [f for p in params for key in ("filters", "part") for f in p.get(key, [])]
    dated = any(f["column"] in r.schema.dates for f in conditions)
    keys = [w.key for w in r.words]
    inside = {i for at, _ in r.columns for i in range(at, r.spans.get(at, at + 1))}  # words of column names

    def says(pattern: str) -> bool:
        return any(i not in inside and re.fullmatch(pattern, key) for i, key in enumerate(keys))

    if r.search(r"\b(?:top|bottom) \d+(?:\.\d+)? ?(?:%|percent|per ?cent)"):
        return True  # a share of a ranking is not supported
    if r.search(r"\b(?:top|bottom) (?:\d+|two|three|four|five|ten)\b") and not any("top_n" in p for p in params):
        return True
    if r.search(r"\b(?:last|this|previous|past|current|latest|first) (?:\d+ )?(?:day|week|month|quarter|year)s?\b") and not dated:
        return True
    if not (dated or any(p.get("interval") for p in params)):
        used = " ".join(fold(s) for s in strings(params) if s in r.schema.columns)  # "a month" with Monthly Spend
        if any(i not in inside and re.fullmatch(_TIME_WORDS, key) and re.match(r"day|dai|week|month|quarter|year|annual", key)[0] not in used
               for i, key in enumerate(keys)):
            return True  # "which month" asks for periods; totals over the whole table do not answer it
    if r.has("missing", "blank", "null", "empty") and not r.search(r"\b(?:exclud\w+|ignor\w+|skipping|dropping|without) (?:the )?(?:missing|blank|empty|null)\b"):
        if not (any(s["operation"] == "missingness" or s["params"].get("agg") == "count_missing"
                    or s["params"].get("chart_type") == "missing" or s["params"].get("include_missing") for s in steps)
                or any(f.get("op") in ("is_null", "not_null") for f in conditions)):
            return True
    if (says(_SHARE_WORD) or r.search(r"\bper cent\b")) and not any(_shows_shares(s) for s in steps):
        return True
    if says("difference") and all(s["operation"] in ("aggregate", "lookup_rows", "rank", "describe_column") for s in steps):
        return True
    if any(s["operation"] == "compare_entity" for s in steps):  # "is Maya above average?" is answered by comparing
        return False
    for i, key in enumerate(keys):  # "above the average", "higher than Endsem", "other than East" left unapplied
        before = keys[i - 1] if i else ""
        if not r.used[i] and (key in ("above", "below", "under", "exceeding")
                              or (key == "than" and before in ("greater", "more", "higher", "less", "fewer", "lower", "other"))):
            return True
    return False


def _missing_unit(r: Reading) -> str | None:
    """"Revenue per employee" in a file without employees: the figure needs a column that is not there."""
    known = _ROW_WORDS | {t for c in r.schema.columns for t in tokens(c)}
    keys = [w.key for w in r.words]
    for i, key in enumerate(keys):
        if key not in ("per", "each", "every"):
            continue
        j = i + 1
        while j < len(keys) and keys[j] in ("of", "the", "these", "those", "individual", "single", "different", "unique", "distinct"):
            j += 1
        if j >= len(keys) or r.used[j]:
            continue
        word = keys[j]
        if (word in KEYWORDS or word in ("cent", "other", "them", "type", "kind", "and") or re.search(r"\d", word)
                or re.fullmatch(_TIME_WORDS, word) or {word, word.rstrip("s"), re.sub(r"ies$", "y", word)} & known):
            continue
        return r.words[j].text
    return None


def _pointing_back(r: Reading) -> str | None:
    """The word ("them", "those") that refers to rows described in an earlier message, if there is one."""
    keys = [w.key for w in r.words]
    # Conditions, identifiers and names earlier in this message are what the word refers to instead.
    own = [at for at, _, _ in r.values] + [i for i in range(len(keys)) if comparator_at(keys, i)]
    for i, key in enumerate(keys):
        if key not in ("them", "those", "these", "their") or keys[i + 1:i + 2] in (["columns"], ["variables"], ["two"], ["charts"]):
            continue
        grouping = [at for at, c in r.columns if c in r.schema.categories + r.schema.names] if key == "their" else []
        if r.records or (r.entity and r.entity["at"] < i) or any(at < i for at in own + grouping):
            return None
        return key
    return None


def _carry_back(r: Reading, result: dict, memory: Memory) -> dict | None:
    """Apply the previous result's conditions to "those" rows. None when they cannot be restated as filters."""
    word, last = _pointing_back(r), memory.last
    if not word or not last:
        return result
    previous = last["params"]
    grouped = last["operation"] in ("group_aggregate", "value_counts", "bin_counts", "group_compare")
    if (last["operation"] in ("compare_entity", "rank", "outliers", "share") or previous.get("entity") or previous.get("having")
            or previous.get("filter_mode") == "any" or (word == "their" and (grouped or memory.focus in ("compare", "lookup")))):
        return None
    earlier = previous.get("filters")
    if not earlier:
        return result  # the previous result covered every row, as this plan already does
    steps = []
    for s in steps_of(result):
        own = s["params"].get("filters", [])
        if own and s["params"].get("filter_mode") == "any":
            return None
        steps.append(step(s["operation"], **{**s["params"], "filters": earlier + [f for f in own if f not in earlier]}))
    r.notes.append(f"Read “{word}” as the rows of the previous result and kept its conditions.")
    return plan(*steps)


def _unknown_value(question: str, column: str, word, df, overview: dict, memory: Memory) -> dict | None:
    """Offer the same question with each value the column really has."""
    choices = []
    for value in (str(v) for v in df[column].dropna().unique()[:4]):
        result = local_plan(question[:word.start] + value + question[word.end:], df, overview, memory)
        if result and result["type"] == "plan":
            choices.append((value, result))
    if not choices:
        return None
    return clarify(f"{column} has no value “{word.text}”. Which one do you mean?", [v for v, _ in choices], [p for _, p in choices])


# ---- several requests in one message --------------------------------------------------------------
_CLAUSES = re.compile(
    r"(?i)\s*(?:;|,?\s+and then\s|,?\s+and also\s|,\s*then\s|,?\s+and\s+(?=(?:show|give|list|find|plot|draw|chart|compare|count|check|"
    r"how|which|what|the correlation|an? (?:histogram|bar|pie|box|scatter|line|overview)|outliers)\b))\s*")
_BREAKDOWN = re.compile(r"(?i)how (?:is|are|does) (?:it|that|this|they|those) (?:split|broken down|distributed|divided|break down)"
                        r"(?: down)? (?:across|by|between|among) (.+?)[ ?.!]*")
_NARROWING = re.compile(r"(?i)(?:please )?(?:first,? )?(?:take|keep|use|consider|select|filter(?: to| for)?|"
                        r"restrict (?:it )?to|limit (?:it )?to|look(?:ing)? at)\b")


def _breakdown(clause: str, steps: list[dict], df, overview: dict) -> dict | None:
    """"... and how is it split across regions?": the leading group of the previous step, by another column."""
    match = _BREAKDOWN.fullmatch(clause)
    previous = steps[-1] if steps else None
    if not match or not previous or previous["operation"] != "group_aggregate" or not isinstance(previous["params"]["group_by"], str):
        return None
    r = Reading(match[1], Schema(df, overview))
    columns = r.column_list()
    if len(columns) != 1 or r.leftover():
        return None
    p = previous["params"]
    if "interval" in p or "target" not in p:  # a period or several measures cannot be restated as one filter and one measure
        return None
    leader = {"column": p["group_by"], "op": "eq", "value": f"$step{len(steps)}.top"}
    return step("group_aggregate", group_by=columns[0], target=p["target"], agg=p["agg"], filters=[*p.get("filters", []), leader])


def _narrowing(clause: str, df, overview: dict) -> list[dict]:
    """"Take only the students with Attendance above 90": a condition on the requests that follow."""
    if not _NARROWING.match(clause):
        return []
    r = Reading(clause, Schema(df, overview))
    r.consume_words("select", "filter", "restrict", "limit", "look", "looking", "first")
    where = restrict(r)
    return [] if where.problem or where.any_of or r.leftover() else where.filters()


def _compound(clauses: list[str], df, overview: dict, memory: Memory) -> dict | None:
    """One plan for several clauses, or nothing: answering only some of them would mislead."""
    steps, notes, carried, trial = [], [], [], memory.copy()
    for clause in clauses:
        if not steps and (conditions := _narrowing(clause, df, overview)):
            carried += conditions
            continue
        if extra := _breakdown(clause, steps, df, overview):
            planned = [extra]
        else:
            result = local_plan(clause, df, overview, trial)
            if not result or result["type"] != "plan":
                return None
            planned = steps_of(result)
            notes += result.get("notes", [])
            if carried:
                if any(p["params"].get("filter_mode") == "any" for p in planned):
                    return None
                planned = [step(p["operation"], **{**p["params"], "filters": [*carried, *p["params"].get("filters", [])]})
                           for p in planned]
        steps += planned
        trial.record(clause, planned, "")
    if not steps or len(steps) > MAX_STEPS:
        return None
    return {**plan(*steps), **({"notes": notes} if notes else {})}


def local_plan(question: str, df, overview: dict, memory: Memory) -> dict | None:
    low = " ".join(question.casefold().split()).strip(" ?!.")
    if direct := _meta(low) or _refuse(low):
        return direct
    schema = Schema(df, overview)
    reading = Reading(revise(question, memory), schema)
    reading.fix_keywords()
    if limited := _unsupported(reading.copy(), memory):
        return limited
    if unknown := reading.unknown_value():
        return _unknown_value(reading.text, *unknown, df, overview, memory)
    clauses = [c for c in _CLAUSES.split(reading.text) if c.strip(" ?.!")]
    if len(clauses) > 1:
        return _compound(clauses, df, overview, memory)
    if unit := _missing_unit(reading):
        return decline(f"This file has no column for “{unit}”, so nothing can be computed per {unit}. "
                       f"Its columns are: {', '.join(schema.columns[:12])}.")
    for build in _BUILDERS:
        # Each builder gets a fresh copy of the slots, so a rejected idea leaves nothing consumed.
        trial = reading.copy()
        result = build(trial, memory)
        if not result or trial.leftover():
            continue
        if result["type"] == "plan" and build is not _edit_previous:
            if not covers(trial, result) or unapplied(trial, result):
                continue
            if build not in _FOLLOW_UPS and not (result := _carry_back(trial, result, memory)):
                return None
        if trial.notes:
            result["notes"] = list(dict.fromkeys(trial.notes))
        if result["type"] == "plan" and (where := trial.restriction):
            if where.empty:
                return decline(where.empty)
            if where.assumed:  # a period relative to today: say how it was read and let the user decide
                return clarify(where.assumed, ["Yes, use that period", "No thanks"], [result, None], kind="offer")
        return result
    # Nothing matched. When the whole question was understood but its logic cannot be run, say so.
    probe = reading.copy()
    where = restrict(probe, thresholds=True)
    return decline(where.problem) if where.problem and not probe.leftover() else None
