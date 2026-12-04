"""Local planner: common questions and follow-ups become validated plans without any AI call.

Each builder recognises one kind of request from the slots in `reading.py`. A plan is only
returned when every meaningful word of the question has been accounted for; anything else is
left to the optional AI planner, so unfamiliar phrasing is never half-answered.
"""

from __future__ import annotations

import re

from . import bins as banding
from .entities import fold, is_slip
from .memory import Memory
from .plans import MAX_STEPS
from .profile import ADDITIVE_NAMES
from .reading import AGGREGATES, FILLER, KEYWORDS, Reading, Schema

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
_COMPARATORS = ((("between",), "between"), (("no", "more", "than"), "lte"), (("greater", "than"), "gt"),
                (("more", "than"), "gt"), (("higher", "than"), "gt"), (("less", "than"), "lt"), (("fewer", "than"), "lt"),
                (("lower", "than"), "lt"), (("at", "least"), "gte"), (("at", "most"), "lte"), (("equal", "to"), "eq"),
                (("above",), "gt"), (("over",), "gt"), (("exceeding",), "gt"), (("below",), "lt"), (("under",), "lt"),
                (("exactly",), "eq"), ((">=",), "gte"), (("<=",), "lte"), ((">",), "gt"), (("<",), "lt"), (("=",), "eq"))
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_INSIGHTS = r"\binsights?\b|\binteresting\b|\bkey findings?\b|\bexploratory\b|\beda\b|\banaly[sz]e (?:this|the|my) (?:data|dataset|file|table)\b"
_CAUSE_WORDS = r"\b(?:influences?|affects?|drives?|determines?|impacts?)\b"
_BAND_WORDS = r"\b(?:bands?|bins?|intervals?|buckets?)\b"
_COUNTING = r"\bhow many\b|\bcount\b|\bnumber of\b"
_DIFFERENCE = r"\b(?:differ|differs|differences?|differently)\b|\bsignificantly different\b"
_ASSOCIATED = r"\b(?:associated|related|linked|correlated|connected|factors?|distinguish(?:es)?|differentiates?)\b|" + _CAUSE_WORDS


# ---- plan shapes ----------------------------------------------------------------------------------
def step(operation: str, **params) -> dict:
    return {"operation": operation, "params": params}


def plan(*steps: dict) -> dict:
    return {"type": "plan", **steps[0]} if len(steps) == 1 else {"type": "plan", "steps": list(steps)}


def steps_of(value: dict) -> list[dict]:
    return value.get("steps") or [{"operation": value["operation"], "params": value["params"]}]


def clarify(message: str, options=(), plans=(), *, kind: str = "choice", template: dict | None = None) -> dict:
    return {"type": "clarify", "message": message, "options": list(options), "plans": list(plans), "kind": kind,
            "template": template}


def offer(message: str, label: str, alternative: dict) -> dict:
    """State a limitation up front and offer the closest supported analysis."""
    return clarify(f"{message} Shall I {label[0].lower()}{label[1:]} instead?", [label, "No thanks"], [alternative, None], kind="offer")


def decline(message: str) -> dict:
    return {"type": "decline", "message": message}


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
    r.late_names()
    numeric = r.column_list(schema.numeric)
    if r.entity and r.entity["column"] in schema.names:
        params = {"entity_column": r.entity["column"], "entity": r.entity["value"], **({"columns": numeric} if numeric else {})}
        return offer(limitation, "Compare the current record with the others", plan(step("compare_entity", **params)))
    measure = (numeric or [c for c in schema.numeric if ADDITIVE_NAMES.search(c)] or schema.numeric)
    if not measure:
        return decline(limitation)
    if forecast and schema.dates:
        spec = dict(chart_type="line", x=schema.dates[0], y=measure[0], agg="sum" if ADDITIVE_NAMES.search(measure[0]) else "mean")
        return offer(limitation, f"Show how {measure[0]} has changed over {schema.dates[0]}", plan(step("chart", **spec)))
    if causal and len(numeric) >= 2:
        return offer(limitation, f"Show how {numeric[0]} and {numeric[1]} vary together",
                     plan(step("correlation", columns=numeric[:2], method="pearson")))
    if why and len(schema.columns) > 1:
        return offer(limitation, f"Show what is associated with {measure[0]}", plan(step("associations", target=measure[0])))
    return offer(limitation, f"Show the distribution of {measure[0]}", plan(step("chart", chart_type="histogram", x=measure[0])))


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


def _comparator(keys: list[str], i: int) -> tuple[tuple, str] | None:
    return next(((words, op) for words, op in _COMPARATORS if tuple(keys[i:i + len(words)]) == words), None)


def _columns_after(r: Reading, keys: list[str], j: int, numeric: dict[int, str]) -> list[str]:
    """The measurements a condition names after its number: "above 20 in both Midsem and Endsem"."""
    if j + 1 >= len(keys) or keys[j + 1] not in ("in", "for", "on"):
        return []
    k = j + 2
    while k < len(keys) and keys[k] in ("both", "each", "all", "of", "the"):
        k += 1
    found = []
    while k in numeric:
        end = k + 1
        while end < len(keys) and r.used[end] and end not in numeric:  # the rest of a longer column name
            end += 1
        if found and any(_comparator(keys, m) for m in range(end, min(end + 3, len(keys)))):
            break  # "... and Quiz below 10" starts its own condition
        found.append(numeric[k])
        if end + 1 >= len(keys) or keys[end] not in ("and", "&"):
            break
        k = end + 1
    return found


def _numeric_filters(r: Reading) -> list[dict]:
    """Conditions such as "scored above 20 in Project" or "Total between 40 and 60"."""
    keys = [w.key for w in r.words]
    numeric = [(at, c) for at, c in sorted(r.columns) if c in r.schema.numeric]
    filters, i = [], 0
    while i < len(keys):
        match = _comparator(keys, i)
        j = i + len(match[0]) if match else i
        if not match or r.used[i] or j >= len(keys) or not _NUMBER.fullmatch(keys[j]) or not numeric:
            i += 1
            continue
        low, high = float(keys[j]), None
        if match[1] == "between":
            if j + 2 >= len(keys) or keys[j + 1] != "and" or not _NUMBER.fullmatch(keys[j + 2]):
                i += 1
                continue
            high = float(keys[j + 2])
            j += 2
        columns = (_columns_after(r, keys, j, dict(numeric)) or [c for at, c in numeric if i - 4 <= at < i][-1:]
                   or [c for at, c in numeric if j < at <= j + 4][:1] or [numeric[-1][1]])
        for column in columns:
            if high is None:
                filters.append({"column": column, "op": match[1], "value": low})
            else:
                filters += [{"column": column, "op": "gte", "value": low}, {"column": column, "op": "lte", "value": high}]
        r.consume(i, j + 1)
        i = j + 1
    return filters


def _excluded(r: Reading, at: int) -> bool:
    """Whether the words before position `at` leave that label out: "excluding the East section"."""
    keys = [w.key for w in r.words]
    if at >= 2 and keys[at - 1] in ("and", "or", "nor") and any(i == at - 2 for i, _, _ in r.values):
        return _excluded(r, at - 2)  # "excluding East and North"
    k = at - 1
    while k >= 0 and keys[k] in ("the", "a", "an", "any", "in", "from", "for", "of"):
        k -= 1
    if k < 0:
        return False
    if keys[k] in ("excluding", "exclude", "except", "without", "not", "apart", "aside"):
        start = k
    elif keys[max(k - 1, 0):k + 1] == ["other", "than"]:
        start = k - 1
    elif keys[k] == "but" and set(keys[:k]) & {"all", "every", "everyone", "everybody"}:  # "all customers but Globex"
        start = k
    else:
        return False
    r.consume(start, at)
    return True


def _value_filters(r: Reading, skip: set[str] = frozenset()) -> list[dict]:
    """Filters from the category values named. `skip` drops columns the plan groups by, unless a value is left out."""
    grouped: dict[str, list] = {}
    left_out = []
    for at, column, value in r.values:
        if _excluded(r, at):
            left_out.append({"column": column, "op": "ne", "value": value})
        elif column not in skip and value not in grouped.setdefault(column, []):
            grouped[column].append(value)
    return [{"column": c, "op": "eq", "value": v[0]} if len(v) == 1 else {"column": c, "op": "in", "value": v}
            for c, v in grouped.items() if v] + left_out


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


def _entity_as_filter(r: Reading) -> list[dict]:
    """In a calculation, a named customer or product is a filter on the rows."""
    if not r.entity:
        return []
    op = "ne" if _excluded(r, r.entity["at"]) else "eq"
    return [{"column": r.entity["column"], "op": op, "value": r.entity["value"]}]


def _all_filters(r: Reading, skip: set[str] = frozenset()) -> list[dict]:
    r.late_names()
    return _value_filters(r, skip) + _numeric_filters(r) + r.records + _entity_as_filter(r)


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
    asked = _aggregates(r)
    if not (asked or r.search(_COUNTING + r"|\btable\b|\bfrequency\b")):
        return None
    binning = _binning(r)
    numeric = r.column_list(r.schema.numeric)
    if not binning or not numeric or len(numeric) > 2:
        return None
    params: dict = {"column": numeric[0], **binning}
    if len(numeric) == 2:
        if not asked:
            return None
        # "average Attendance per band of Total": the column named after the band word is the one cut up.
        word = next(i for i, w in enumerate(r.words) if re.fullmatch(_BAND_WORDS, w.key))
        banded = next((c for at, c in sorted(r.columns) if at > word and c in numeric), numeric[-1])
        params.update(column=banded, target=next(c for c in numeric if c != banded), agg=asked[0])
    groups = r.column_list(r.schema.categories)
    if groups:
        params["group_by"] = groups[0]
    filters = _value_filters(r, skip=set(groups[:1]))
    r.consume_words("frequency")
    return plan(step("bin_counts", **params, **({"filters": filters} if filters else {})))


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
    numeric, dates = r.column_list(schema.numeric), r.column_list(schema.dates)
    groups = r.column_list(schema.categories + [n for n in schema.names if n not in schema.categories])
    if not kind:
        if over_time and (dates or schema.dates):
            kind = "line"
        elif any(k in options for k in ("bins", "bin_width", "bin_edges")) or (distribution and numeric):
            kind = "histogram"
        elif distribution and groups:
            kind = "bar"
        elif generic:
            if r.has("this", "that", "it") and not (numeric or groups):
                return None
            kind = "scatter" if len(numeric) >= 2 else "bar" if groups else "histogram"
        else:
            return None
    if kind == "line" and numeric == [] and schema.dates == [] and not dates:
        return None
    spec: dict = {"chart_type": kind}
    interval = _time_interval(r)
    if kind == "heatmap":
        if len(numeric) >= 2:
            spec["columns"] = numeric[:15]
    elif kind == "missing":
        pass
    elif kind == "scatter":
        if len(numeric) < 2:
            return clarify("A scatter plot needs two numeric columns. Which two?", template=None) if numeric else None
        spec.update(x=numeric[0], y=numeric[1], color=groups[0] if groups else None)
    elif kind in ("histogram", "ecdf"):
        if not numeric and groups and kind == "histogram":
            spec.update(chart_type="bar", x=groups[0])
        elif not numeric:
            return _choose_column(f"Which column should the {kind} show?", schema.numeric,
                                  lambda c: plan(step("chart", **spec, x=c, **options)))
        else:
            spec.update(x=numeric[0], color=groups[0] if groups else None)
    elif kind in ("box", "violin"):
        if not numeric:
            return _choose_column(f"Which measurement should the {kind} plot show?", schema.numeric,
                                  lambda c: plan(step("chart", **spec, y=c, x=groups[0] if groups else None)))
        spec.update(y=numeric[0], x=groups[0] if groups else None)
    elif kind == "line":
        x = (dates or schema.dates[:1] or numeric[1:2])
        if not x:
            return None
        measures = [c for c in numeric if c != x[0]]
        spec.update(x=x[0], y=measures[0] if measures else None, color=groups[0] if groups else None, interval=interval)
        if measures and (asked := _aggregates(r)):
            spec["agg"] = asked[0]
    else:  # bar, pie, donut
        measures = numeric
        if groups:
            spec["x"] = groups[0]
            if kind == "bar" and len(groups) > 1:
                spec["color"] = groups[1]
            if measures:
                # A pie shows parts of a whole, so a measure is summed unless something else was asked.
                default = _default_agg(r, measures[0]) if kind == "bar" else (_aggregates(r) or ["sum"])[0]
                spec.update(y=measures[0], agg=default)
        elif measures:
            spec["x"] = measures[0]
        else:
            return _choose_column(f"Which column should the {kind} chart show?", schema.categories,
                                  lambda c: plan(step("chart", **spec, x=c, **options)))
    axes = _axes(r)
    if axes and kind in ("scatter", "line", "bar", "box", "violin"):
        if kind == "scatter" and len(axes) == 1:  # the other numeric column takes the other axis
            (axis, column), = axes.items()
            axes["y" if axis == "x" else "x"] = next((c for c in numeric if c != column), None)
        spec.update({axis: column for axis, column in axes.items() if column})
    top = re.search(r"\btop (\d{1,3})\b", r.low)
    if top:
        spec["top_n"] = int(top[1])
        r.consume_words(top[1])
    r.late_names()
    used = {spec.get("x"), spec.get("color")}
    filters = _value_filters(r, skip=used - {None}) + _numeric_filters(r) + _entity_as_filter(r)
    spec = {k: v for k, v in {**spec, **options}.items() if v is not None}
    return plan(step("chart", **spec, **({"filters": filters} if filters else {})))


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
        for key in ("bins", "bin_width", "bin_edges"):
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
    """The chart being discussed: the last one drawn, or one implied by the last grouped table."""
    if memory.last and memory.last["operation"] == "bin_counts":
        p = memory.last["params"]
        return {"chart_type": "histogram", "x": p["column"], "color": p.get("group_by"),
                **{k: p[k] for k in (*banding.KEYS, "filters") if k in p}}
    if memory.last and memory.last["operation"] in ("group_aggregate", "value_counts") and memory.query:
        p = memory.query["params"]
        if memory.query["operation"] == "value_counts":
            return {"chart_type": "bar", "x": p["column"]}
        keys = p["group_by"] if isinstance(p["group_by"], list) else [p["group_by"]]
        spec = {"chart_type": "line" if "interval" in p else "bar", "x": keys[0], "color": keys[1] if len(keys) > 1 else None,
                "y": p.get("target"), "agg": p.get("agg"), "interval": p.get("interval"), "filters": p.get("filters")}
        return {k: v for k, v in spec.items() if v}
    return dict(memory.chart) if memory.chart else None


def _follow_up_chart(r: Reading, memory: Memory) -> dict | None:
    base = _previous_chart(memory)
    if not base:
        return None
    refers = bool(r.has("it", "that", "this", "instead") or r.search(r"\b(?:the|this|that|same) (?:chart|graph|plot)\b")
                  or re.match(r"(?:now|change|make|switch|turn|add|use|stack|group|split|sort|colou?r)\b", r.low))
    if not refers:
        return None
    kind = _chart_type(r)
    options = _chart_options(r)
    regroup = r.search(r"\b(?:group|split|colou?r|break)(?:ed)? (?:it |this |them |that )?(?:down )?by\b")
    columns = r.column_list()
    swap = r.has("instead") and columns
    # "plot it" after a grouped table draws that table.
    draw = (memory.last and memory.last["operation"] in ("group_aggregate", "value_counts", "bin_counts")
            and r.search(r"\b(?:plot|chart|graph|visuali[sz]e|draw) (?:it|this|that|them)\b"))
    if not (kind or options or regroup or swap or draw):
        return None
    r.consume_words("add", "switch", "convert", "turn", "change", "swap", "redraw", "replace", "keep")
    spec = _converted(base, kind) if kind else base
    if columns:
        if regroup:
            spec["color"] = columns[-1]
        elif r.column_list(r.schema.numeric):
            measure = r.column_list(r.schema.numeric)[0]
            spec["y" if spec["chart_type"] in ("box", "violin") or spec.get("y") else "x"] = measure
        else:
            spec["x"] = columns[0]
    if "barmode" in options and spec["chart_type"] != "bar":
        spec = _converted(spec, "bar")
    for key in ("bins", "bin_width", "bin_edges"):
        if any(k in options for k in ("bins", "bin_width", "bin_edges")):
            spec.pop(key, None)
    if any(k in options for k in ("bins", "bin_width", "bin_edges")) and spec["chart_type"] not in ("histogram", "bar", "pie", "donut"):
        spec = _converted(spec, "histogram")
    spec.update(options)
    filters = _value_filters(r, skip={spec.get("x"), spec.get("color")} - {None})
    if filters:
        spec["filters"] = filters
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
        elif r.schema.names and re.fullmatch(r"(?:[A-Z][\w.'’-]*\s*){1,5}", text) and text.split()[0].casefold() not in KEYWORDS | FILLER:
            target = {"entity_column": r.schema.names[0], "entity": text}  # unknown label: the search reports it
        else:
            return None
    return plan(step(template["operation"], **{**template["params"], **target})) if target else None


def _comparison_params(r: Reading, column: str, value: str) -> dict:
    params: dict = {"entity_column": column, "entity": value}
    metrics = r.column_list(r.schema.numeric)
    if not metrics and r.has("marks", "mark", "scores", "score", "grades", "grade"):
        metrics = [c for c in r.schema.numeric if _MEASURE_WORDS.search(c)]
    numeric_filters = _numeric_filters(r)
    if numeric_filters:
        metrics = [m for m in metrics if m not in {f["column"] for f in numeric_filters}]
    if metrics:
        params["columns"] = metrics[:20]
    cohort = _value_filters(r, skip={column}) + numeric_filters
    if cohort:
        params["filters"] = cohort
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


def _compare(r: Reading, memory: Memory) -> dict | None:
    stacked = r.search(r"\b(?:stacks?|measures?|sizes?) up\b")
    if stacked:
        r.consume_words("stack", "stacks", "measure", "measures", "size", "sizes")
    peers, doing = r.has(*_PEERS), r.has(*_COMPARE) or bool(stacked)
    if not (peers or doing) or not r.schema.names:
        return None
    r.late_names()
    if r.entity and r.entity["column"] in r.schema.names:
        return plan(step("compare_entity", **_comparison_params(r, r.entity["column"], r.entity["value"])))
    if r.records:  # a record named by identifier
        target = _record_target(r)
        if not target:
            return None
        params = _comparison_params(r, target["entity_column"], target["entity"])
        return plan(step("compare_entity", **params, target_filters=target["target_filters"]))
    named = re.match(r"(?i)(?:please )?compare (.+?)(?:['’]s [\w ]+?)? (?:with|to|against|versus|vs\.?) (?:the |his |her |their )?"
                     r"(?:rest|class|classmates|peers|others|other \w+|everyone|cohort|dataset)\b", r.text)
    if named and named[1][:1].isupper() and not r.has(*_PEOPLE):
        for i, word in enumerate(r.words):
            if named.start(1) <= word.start < named.end(1):
                r.used[i] = True
        return plan(step("compare_entity", **_comparison_params(r, r.schema.names[0], named[1])))
    return None


def _follow_up_compare(r: Reading, memory: Memory) -> dict | None:
    people = r.has(*_PEOPLE)
    if r.has("they", "them", "their") and not r.has("he", "she", "him", "his", "her", "hers") and memory.focus in ("rows", "query"):
        return None  # after a list or a total, "their" means those rows, not the person discussed earlier
    compared = bool(memory.last and memory.last["operation"] == "compare_entity")  # "this" is the comparison
    if not memory.entity:
        # "their average Total" after a condition speaks of the rows just described, not of one person.
        rows = not r.has("he", "she", "him", "his", "her", "hers") and (_aggregates(r) or r.values or _numeric_filters(r.copy()))
        if people and not rows and r.schema.names and (r.has(*_COMPARE) or r.column_list(r.schema.numeric)):
            r.late_names()
            if not r.entity:
                params = _comparison_params(r, r.schema.names[0], "")
                return clarify("Who do you mean? Type a name or an identifier.", kind="open",
                               template=plan(step("compare_entity", **params)))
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
            cohort = _value_filters(probe, skip={memory.entity["column"]}) + _numeric_filters(probe)
            if cohort:
                r.used = probe.used
                replaced = {f["column"] for f in cohort}
                kept = [f for f in previous.get("filters", []) if f["column"] not in replaced]
                return plan(step("compare_entity", **{**previous, "filters": kept + cohort}))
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
    params = {**base, **extra}
    if "columns" not in extra:
        params.pop("columns", None)
    if r.has("improve", "improvement", "weak", "weakest"):
        params.pop("columns", None)
    return plan(step("compare_entity", **params))


# ---- tables ---------------------------------------------------------------------------------------
def _absent_columns(r: Reading) -> list[str]:
    """Columns said to be absent: "readings with no Humidity value", "rows without a Quiz"."""
    found = []
    for at, column in r.columns:
        k = at - 1
        while k >= 0 and r.words[k].key in ("a", "an", "any", "recorded"):
            k -= 1
        if k >= 0 and r.words[k].key in ("no", "without", "lack", "lacks", "lacking"):
            r.consume(k, k + 1)
            found.append(column)
    return found


def _missing(r: Reading, memory: Memory) -> dict | None:
    absent = _absent_columns(r)
    if not (absent or r.has("missing", "blank", "null", "empty", "missingness")) or r.has("exclude", "excluding"):
        return None
    if not r.column_list():
        if r.search(r"\bwhich columns?\b"):
            r.used = [True] * len(r.used)
        return plan(step("missingness"))
    counting = r.search(_COUNTING)
    if not (counting or r.has("show", "list", "find", "which")):
        return None
    filters = _all_filters(r)
    target = next((c for c in absent or r.column_list() if c not in {f["column"] for f in filters}), None)
    if not target:
        return None
    if counting:
        return plan(step("aggregate", agg="count_missing", target=target, **({"filters": filters} if filters else {})))
    return plan(step("lookup_rows", filters=[*filters, {"column": target, "op": "is_null"}]))


def _outliers(r: Reading, memory: Memory) -> dict | None:
    if not r.has("outlier", "outliers", "anomaly", "anomalies", "unusual"):
        return None
    numeric = r.column_list(r.schema.numeric)
    if numeric:
        filters = _all_filters(r)
        return plan(step("outliers", column=numeric[0], **({"filters": filters} if filters else {})))
    return _choose_column("Which measurement should I screen for outliers?", r.schema.numeric,
                          lambda c: plan(step("outliers", column=c)))


def _insights(r: Reading, memory: Memory) -> dict | None:
    """"What is interesting here?": the automatic analysis, with any columns named as its focus."""
    if not r.search(_INSIGHTS) or r.entity or r.records or r.has("outlier", "outliers", "missing"):
        return None
    depth = "detailed" if r.search(r"\b(?:detailed|deep|thorough|comprehensive|full|in.depth)\b") else "quick"
    r.consume_words("detailed", "deep", "thorough", "comprehensive", "full", "depth", "in-depth", "quick", "brief", "eda",
                    "exploratory", "tell", "run", "perform", "there", "here")
    filters = _value_filters(r)
    focus = [c for c in r.column_list() if c not in {f["column"] for f in filters}]
    return plan(step("insights", depth=depth, **({"objective": ", ".join(focus)} if focus else {}),
                     **({"filters": filters} if filters else {})))


def _associations(r: Reading, memory: Memory) -> dict | None:
    """"What goes with Total?": how every other column is associated with the one named."""
    if not r.search(_ASSOCIATED) or r.entity or r.records:
        return None
    filters = _value_filters(r)
    targets = [c for c in r.column_list() if c not in {f["column"] for f in filters}]
    if len(targets) != 1:
        return None
    if r.search(_CAUSE_WORDS):
        r.notes.append("EDAgent measures association; it cannot show what causes or drives a value.")
    r.consume_words("influence", "influences", "affect", "affects", "drive", "drives", "determine", "determines", "impact",
                    "impacts", "linked", "connected", "differentiate", "differentiates", "matter", "matters", "strongly",
                    "closely", "variables", "variable")
    return plan(step("associations", target=targets[0], **({"filters": filters} if filters else {})))


def _group_difference(r: Reading, memory: Memory) -> dict | None:
    """"Is there a difference in Total between sections?": group summaries with a test."""
    if not r.search(_DIFFERENCE) or r.entity or r.records:
        return None
    numeric = r.column_list(r.schema.numeric)
    groups = r.column_list(r.schema.categories)
    if not groups and len({value for _, _, value in r.values}) > 1:
        groups = [r.values[0][1]]
    if len(numeric) != 1 or len(groups) != 1:
        return None
    r.consume_words("significant", "significantly", "statistically", "there", "test", "gap", "do", "does")
    filters = _value_filters(r) + _numeric_filters(r)
    # One named value of the grouping column still means "compare it with the other groups".
    filters = [f for f in filters if not (f["column"] == groups[0] and f["op"] == "eq")]
    return plan(step("group_compare", group_by=groups[0], target=numeric[0], **({"filters": filters} if filters else {})))


def _relationship(r: Reading, memory: Memory) -> dict | None:
    together = r.search(r"\b(?:move|moves|vary|varies|go|goes|rise|rises|change|changes) together\b")
    if not (together or r.has("correlation", "correlations", "correlated", "correlate", "relationship", "relationships",
                              "related", "association")):
        return None
    if together:
        r.consume_words("move", "moves", "vary", "varies", "go", "goes", "rise", "rises", "together", "tend")
    method = "spearman" if r.has("spearman") else "pearson"
    r.consume_words("spearman", "pearson")
    filters = _all_filters(r)
    numeric = [c for c in r.column_list(r.schema.numeric) if c not in {f["column"] for f in filters}]
    extra = {"filters": filters} if filters else {}
    if len(numeric) >= 2:
        return plan(step("correlation", columns=numeric[:15], method=method, **extra))
    if not numeric:
        return plan(step("correlation", method=method, **extra))
    return None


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
    filters = _all_filters(r)
    numeric = [c for c in r.column_list(r.schema.numeric) if c not in {f["column"] for f in filters}]
    if numeric:
        agg, order = _ranked_groups(r, numeric[0], unit)
        measure = {"target": numeric[0]}
    elif r.has("most", "fewest", "least", "busiest", "many"):
        agg, order, measure = "count_rows", "asc" if r.has("fewest", "least") else None, {}
        r.consume_words("fewest", "busiest")
    else:
        return None
    dates = r.column_list(r.schema.dates) or r.schema.dates
    return plan(step("group_aggregate", group_by=dates[0], interval=unit, agg=agg, **measure,
                     **({"order": order} if order else {}), **({"filters": filters} if filters else {})))


def _count(r: Reading, memory: Memory) -> dict | None:
    if not r.search(r"\bhow many\b|\bcount\b|\bnumber of\b"):
        return None
    schema = r.schema
    columns = r.column_list()
    if r.has("distinct", "unique", "different") and columns:
        return plan(step("aggregate", agg="count_distinct", target=columns[0]))
    if r.has("valid") and columns:
        return plan(step("aggregate", agg="count_valid", target=columns[0]))
    filters = _all_filters(r)
    # "in each Section apart from East" still groups by Section; "in the East section" does not.
    groups = [c for c in r.column_list(schema.categories) if c not in {f["column"] for f in filters if f["op"] != "ne"}]
    if groups and r.search(r"\b(?:each|per|by|in every|every)\b"):
        return plan(step("group_aggregate", group_by=groups[0], agg="count_rows", **({"filters": filters} if filters else {})))
    # "how many customers" asks for different customers, never for the number of rows.
    asked = re.search(r"\bhow many (\w+)", r.low)
    kind = asked and next((c for c in columns if c in schema.categories + schema.names
                           and asked[1] in (fold(c) + "s", fold(c) + "es")), None)
    if kind:
        return None if filters else plan(step("aggregate", agg="count_distinct", target=kind))
    if not filters and columns and not r.search(r"\brows?\b|\brecords?\b"):
        return None
    return plan(step("aggregate", agg="count_rows", **({"filters": filters} if filters else {})))


def _rank(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    numeric = r.column_list(schema.numeric)
    explicit = re.search(r"\b(top|bottom)\s+(\d{1,2})\b", r.low)
    single = r.search(r"\b(?:who|which (?:student|person|record|row|entry|item))\b") and r.search(r"\b(highest|lowest|most|least|best|worst|top|bottom|maximum|minimum)\b")
    if not (explicit or single) or not numeric:
        return None
    # A label that is almost unique ("Student Name") names individual rows, even if two people
    # share one. Ranking any other label means totalling its rows, which `_group` does.
    filtered = {column for _, column, _ in r.values}
    groups = [c for c in r.column_list(schema.categories + schema.names) if c not in filtered]
    if any(g not in schema.names or schema.df[g].nunique() <= 0.9 * len(schema.df) for g in groups):
        return None
    labels = (schema.names + schema.identifiers)[:4]
    if set(_aggregates(r)) & {"mean", "median", "std"}:
        return None  # "the average of the top 10" is a calculation over a ranking, which is not supported
    if explicit:
        r.consume_words(explicit[2])
        order, top_n = explicit[1], int(explicit[2])
    else:
        order, top_n = ("bottom" if r.has("lowest", "least", "worst", "bottom", "minimum") else "top"), 1
    filters = _all_filters(r)
    return plan(step("rank", column=numeric[0], columns=labels, order=order, top_n=top_n, **({"filters": filters} if filters else {})))


def _lookup(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    if _aggregates(r):
        return None
    asked = r.has("record", "records", "details", "detail", "show", "find", "what", "list", "get", "give", "display", "who", "which", "profile", "information")
    if not asked and not r.records:
        return None
    r.late_names()
    numeric_filters = _numeric_filters(r)
    columns = r.column_list()
    if r.entity and r.entity["column"] in schema.names and _excluded(r, r.entity["at"]):
        return plan(step("lookup_rows", filters=_value_filters(r) + numeric_filters + _entity_as_filter(r)))
    if r.entity and r.entity["column"] in schema.names:
        wanted = [c for c in columns if c != r.entity["column"]]
        filters = _value_filters(r, skip={r.entity["column"]}) + numeric_filters + r.records
        return plan(step("lookup_rows", entity_column=r.entity["column"], entity=r.entity["value"],
                         **({"columns": wanted} if wanted else {}), **({"filters": filters} if filters else {})))
    filters = _value_filters(r) + numeric_filters + r.records
    if not filters or not (r.records or r.has("show", "find", "list", "get", "give", "display", "which", "who")):
        return None
    shown = [c for c in dict.fromkeys(schema.names[:1] + columns) if c not in {f["column"] for f in r.records}]
    return plan(step("lookup_rows", filters=filters, **({"columns": shown} if columns else {})))


def _group(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    numeric = r.column_list(schema.numeric)
    groups = r.column_list(schema.categories + [n for n in schema.names if n not in schema.categories])
    paired = {c for _, c, _ in r.values if len({v for _, other, v in r.values if other == c}) > 1}
    if not groups and paired:
        groups = [next(iter(paired))]
    if not groups or not (numeric or _aggregates(r)):
        return None
    cue = r.search(r"\b(?:by|per|each|across|between|which|rank|compare|top|bottom|for every)\b")
    if not cue:
        return None
    if not numeric:
        return None
    extra: dict = {}
    top = re.search(r"\b(top|bottom) (\d{1,2})\b", r.low)
    if top:
        extra["top_n"] = int(top[2])
        r.consume_words(top[2])
    named = r.entity and r.entity["column"] not in groups  # "Revenue of Globex by Region": a name narrows the rows
    filters = (_value_filters(r, skip=set(groups) - paired) + _numeric_filters(r) + r.records
               + (_entity_as_filter(r) if named else []))
    if filters:
        extra["filters"] = filters
        # "among those with Attendance over 80, the average Total": the filtered column is not the measure.
        numeric = [c for c in numeric if c not in {f["column"] for f in filters}] or numeric
    agg, order = _ranked_groups(r, numeric[0], groups[0])
    if order:
        extra["order"] = order
    keys = groups[0] if len(groups) == 1 else groups[:3]
    if len(numeric) > 1:  # "average Midsem and Endsem by Section": every measure named, never just the first
        asked = _aggregates(r)
        metrics = [{"agg": a, "target": c} for c in numeric[:4] for a in (asked or [_default_agg(r, c)])[:3]]
        return plan(step("group_aggregate", group_by=keys, metrics=metrics, **extra))
    return plan(step("group_aggregate", group_by=keys, target=numeric[0], agg=agg, **extra))


def _aggregate(r: Reading, memory: Memory) -> dict | None:
    asked = _aggregates(r)
    columns = r.column_list()
    numeric = [c for c in columns if c in r.schema.numeric]
    if not asked or not numeric:
        return None
    filters = _all_filters(r)
    numeric = [c for c in numeric if c not in {f["column"] for f in filters}] or numeric
    extra = {"filters": filters} if filters else {}
    if r.search(r"\bexclud\w+ (?:the )?(?:missing|blank|empty|null|incomplete)\b"):  # averages and totals always do
        r.consume_words("exclude", "excluding")
    if len(asked) == 1 and len(numeric) == 1:
        return plan(step("aggregate", agg=asked[0], target=numeric[0], **extra))
    metrics = [{"agg": a, "target": c} for c in numeric[:4] for a in asked[:3]]
    return plan(step("aggregate", metrics=metrics, **extra))


def _describe(r: Reading, memory: Memory) -> dict | None:
    if not r.has("describe", "summarize", "summarise", "summary"):
        return None
    columns = r.column_list()
    if len(columns) != 1:
        return None
    filters = _all_filters(r, skip={columns[0]})
    return plan(step("describe_column", column=columns[0], **({"filters": filters} if filters else {})))


def _follow_up_query(r: Reading, memory: Memory) -> dict | None:
    """A fragment that changes one part of the previous calculation."""
    if not memory.query or memory.focus != "query":
        return None
    operation = memory.query["operation"]
    if operation not in ("aggregate", "group_aggregate", "associations", "bin_counts"):
        return None
    if not (re.match(r"(?:and|what about|how about|now|also|only|just|for|by|in)\b", r.low) or r.has("instead")):
        return None
    params = dict(memory.query["params"])
    if operation == "bin_counts":
        binning, columns = _binning(r), r.column_list(r.schema.numeric)
        if not (binning or columns):
            return None
        if binning:
            params = {k: v for k, v in params.items() if k not in banding.KEYS} | binning
        if columns:
            params["column"] = columns[0]
        return plan(step(operation, **params))
    if operation == "associations":
        columns = r.column_list()
        return plan(step(operation, **{**params, "target": columns[0]})) if len(columns) == 1 else None
    changed = False
    numeric, groups, asked = r.column_list(r.schema.numeric), r.column_list(r.schema.categories), _aggregates(r)
    filters = _value_filters(r) + _numeric_filters(r)
    if numeric and not any(f["column"] in numeric for f in filters):
        params.pop("metrics", None)
        params["target"], changed = numeric[0], True
        if params.get("agg") in (None, "count_rows"):
            params["agg"] = "mean"
    if groups and not filters and (operation == "group_aggregate" or (operation == "aggregate" and r.search(r"\b(?:by|per|each)\b"))):
        operation, params["group_by"], changed = "group_aggregate", groups[0], True
        params.pop("interval", None)
    if asked:
        params.pop("metrics", None)
        params["agg"], changed = asked[0], True
    if filters:
        replaced = {f["column"] for f in filters}
        params["filters"] = [f for f in params.get("filters", []) if f["column"] not in replaced] + filters
        changed = True
    return plan(step(operation, **params)) if changed else None


_BUILDERS = (_follow_up_chart, _bands, _chart, _compare, _follow_up_compare, _insights, _missing, _outliers, _associations,
             _group_difference, _relationship, _period, _count, _follow_up_query, _rank, _lookup, _group, _aggregate, _describe)
# These carry the previous request forward themselves; the others read a message on its own.
_FOLLOW_UPS = (_follow_up_chart, _follow_up_compare, _follow_up_query)


# ---- checks on a finished plan --------------------------------------------------------------------
def _strings(value) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [str(value)]


def _covers(r: Reading, result: dict) -> bool:
    """Whether every column, value, identifier and name the question mentions is part of the plan.

    A builder that reads two columns and computes with one would answer a different question.
    """
    steps = steps_of(result)
    params = [s["params"] for s in steps]
    said = set(_strings(params))
    objective = " ".join(str(p.get("objective", "")) for p in params)
    grouped = {c for p in params for key in ("group_by", "x", "color") if p.get(key) for c in _strings(p[key])}
    whole_table = any(s["operation"] in ("overview", "missingness") or s["params"].get("chart_type") == "missing" for s in steps)
    columns = [] if whole_table else [c for c in r.column_list() if c not in r.schema.names]  # "student" is only a noun
    return (all(c in said or c in objective for c in columns)
            and all(str(value) in said or column in grouped for _, column, value in r.values)
            and all(str(f["value"]) in said for f in r.records)
            and (not r.entity or str(r.entity["value"]) in said or r.entity["column"] in grouped))


def _ignores(r: Reading, result: dict) -> bool:
    """Whether a wording that changes the answer was not applied, even though each word is familiar."""
    steps = steps_of(result)
    params = [s["params"] for s in steps]
    conditions = [f for p in params for f in p.get("filters", [])]
    if r.search(r"\b(?:top|bottom) \d+(?:\.\d+)? ?(?:%|percent|per ?cent)") \
            or r.search(r"\b(?:last|this|previous|past|current|first) (?:day|week|month|quarter|year)s?\b"):
        return True  # a share of a ranking, or a period relative to today
    if r.search(r"\b(?:top|bottom) \d") and not any("top_n" in p for p in params):
        return True
    named = {at for at, _ in r.columns}
    if not any(p.get("interval") for p in params) and any(
            i not in named and re.fullmatch(r"(?:day|week|month|quarter|year)s?|daily|weekly|monthly|quarterly|yearly|annually", w.key)
            for i, w in enumerate(r.words)):
        return True  # "which month" asks for periods; totals over the whole table do not answer it
    if r.has("missing", "blank", "null", "empty") and not r.search(r"\bexclud\w+ (?:the )?(?:missing|blank|empty|null)\b"):
        if not (any(s["operation"] == "missingness" or s["params"].get("agg") == "count_missing"
                    or s["params"].get("chart_type") == "missing" or s["params"].get("include_missing") for s in steps)
                or any(f.get("op") == "is_null" for f in conditions)):
            return True
    if any(s["operation"] == "compare_entity" for s in steps):  # "is Maya above average?" is answered by comparing
        return False
    keys = [w.key for w in r.words]
    for i, key in enumerate(keys):  # "above the average", "higher than Endsem", "other than East" left unapplied
        before = keys[i - 1] if i else ""
        if not r.used[i] and (key in ("above", "below", "under", "exceeding")
                              or (key == "than" and before in ("greater", "more", "higher", "less", "fewer", "lower", "other"))):
            return True
    return False


def _pointing_back(r: Reading) -> str | None:
    """The word ("them", "those") that refers to rows described in an earlier message, if there is one."""
    keys = [w.key for w in r.words]
    # Conditions, identifiers and names earlier in this message are what the word refers to instead.
    own = [at for at, _, _ in r.values] + [i for i in range(len(keys)) if _comparator(keys, i)]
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
    if (last["operation"] in ("compare_entity", "rank", "outliers") or previous.get("entity") or previous.get("filter_mode") == "any"
            or (word == "their" and (grouped or memory.focus in ("compare", "lookup")))):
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
    leader ={"column": p["group_by"], "op": "eq", "value": f"$step{len(steps)}.top"}
    return step("group_aggregate", group_by=columns[0], target=p["target"], agg=p["agg"], filters=[*p.get("filters", []), leader])


_RESTRICTION = re.compile(r"(?i)(?:please )?(?:first,? )?(?:take|keep|use|consider|select|filter(?: to| for)?|"
                          r"restrict (?:it )?to|limit (?:it )?to|look(?:ing)? at)\b")


def _restriction(clause: str, df, overview: dict) -> list[dict]:
    """"Take only the students with Attendance above 90": a condition on the requests that follow."""
    if not _RESTRICTION.match(clause):
        return []
    r = Reading(clause, Schema(df, overview))
    r.consume_words("select", "filter", "restrict", "limit", "look", "looking", "first")
    filters = _all_filters(r)
    return [] if r.leftover() else filters


def _compound(clauses: list[str], df, overview: dict, memory: Memory) -> dict | None:
    """One plan for several clauses, or nothing: answering only some of them would mislead."""
    steps, notes, carried, trial = [], [], [], memory.copy()
    for clause in clauses:
        if not steps and (conditions := _restriction(clause, df, overview)):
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
    reading = Reading(question, schema)
    reading.fix_keywords()
    if limited := _unsupported(reading, memory):
        return limited
    if unknown := reading.unknown_value():
        return _unknown_value(reading.text, *unknown, df, overview, memory)
    clauses = [c for c in _CLAUSES.split(reading.text) if c.strip(" ?.!")]
    if len(clauses) > 1:
        return _compound(clauses, df, overview, memory)
    for build in _BUILDERS:
        # Each builder gets a fresh copy of the slots, so a rejected idea leaves nothing consumed.
        trial = reading.copy()
        result = build(trial, memory)
        if result:
            if result["type"] in ("plan", "clarify") and trial.leftover():
                continue
            if result["type"] == "plan":
                if not _covers(trial, result) or _ignores(trial, result):
                    continue
                if build not in _FOLLOW_UPS and not (result := _carry_back(trial, result, memory)):
                    return None
            if trial.notes:
                result["notes"] = list(dict.fromkeys(trial.notes))
            return result
    return None

