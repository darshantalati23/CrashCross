"""Does a plan apply what the question asks? The check every AI-written plan must pass.

The local planner builds its plans from the question word by word, so its coverage checks are
enough. An AI plan gets the same checks and is also tested on the data: the rows it analyses must
be rows the question describes, it may not add conditions the question never stated, and a
requested ranking, threshold, summary or grouping must be present. Problems name columns, never
values, because a failed check is described back to the provider.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

import pandas as pd

from .context import resolve_period
from .conditions import NUMBER, Condition, Restriction, comparisons, describe, restrict
from .entities import normalized, tokens
from .filters import OpError, filter_rows, resolve_filters
from .intent import FOLLOW_UP_OPENING, calendar_order, covers, lifted, local_plan, ranked_direction, references_previous, revise, unapplied
from .intent_charts import category_split
from .intent_compare import comparison_requested
from .intent_measure import ask_measure, ordered_measures, superlative
from .intent_slots import NUMBER_WORDS, adding, merge, strings, top_count
from .memory import Memory
from .narrate import _METRICS
from .plans import plan as make_plan, step, steps_of
from .reading import AGGREGATES, FILLER, KEYWORDS, Reading, Schema

_SHAPES = ("group_by", "x", "color", "row", "col")  # parameters that split a result by a column
_LOWS = ("lowest", "smallest", "fewest", "least", "worst", "bottom", "minimum")
_HIGHS = ("highest", "largest", "biggest", "most", "greatest", "best", "top", "maximum")
# Operations that report several statistics at once, so a requested summary is among them.
_SUMMARIES = ("describe_column", "compare_entity", "group_compare", "correlation", "associations", "insights", "overview",
              "bin_counts", "outliers")


@dataclass
class Review:
    plan: dict                                         # the plan as it may run
    problems: list[str] = field(default_factory=list)  # faults in the plan, which the provider may correct
    refusal: str | None = None                         # why no plan could answer the question as written
    notes: list[str] = field(default_factory=list)     # assumptions to state with the answer
    confirm: str | None = None                         # what the user must agree to before the plan runs
    choose: dict | None = None                         # a question about which measurement was meant, with a plan per answer


def _well_formed(params: dict) -> bool:
    """Whether the lists read below have the expected shape. Execution validates everything else."""
    for key in ("filters", "part", "target_filters", "metrics"):
        items = params.get(key, [])
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            return False
        if key != "metrics" and not all(isinstance(item.get("column"), str) for item in items):
            return False
    return True


def _as_written(plan: dict, uncertain: list[tuple[str, str, str]]) -> dict:
    """Where the provider quietly corrected a doubtful spelling, put the typed words back, so that
    running the plan asks the user which label was meant. Exclusions are checked separately."""
    if not uncertain:
        return plan
    written = {(column, label.casefold()): typed for column, typed, label in uncertain}

    def restore(f: dict) -> dict:
        if f.get("op") not in ("eq", "in"):
            return f
        values = f["value"] if f["op"] == "in" and isinstance(f.get("value"), list) else [f.get("value")]
        values = [written.get((f.get("column"), str(v).casefold()), v) for v in values]
        return {**f, "value": values if f["op"] == "in" else values[0]}

    steps = [step(s["operation"], **{**s["params"], **{key: [restore(f) for f in s["params"][key]]
                                                      for key in ("filters", "part") if s["params"].get(key)}})
             for s in steps_of(plan)]
    return make_plan(*steps)


def _earlier(memory: Memory) -> list[dict]:
    return list((memory.last or {}).get("params", {}).get("filters", []))


def _keep_earlier_rows(r: Reading, plan: dict, memory: Memory) -> tuple[dict, bool]:
    """"And the median?" is about the same rows. Providers never see filter values, so they are added here."""
    earlier = _earlier(memory)
    explicit = references_previous(r)
    if not earlier or not (explicit or FOLLOW_UP_OPENING.match(r.low)) or (memory.last or {}).get("params", {}).get("filter_mode") == "any":
        return plan, False
    dropped = lifted(r, earlier)
    earlier = [f for f in earlier if f["column"] not in dropped]
    steps, kept = [], False
    for item in steps_of(plan):
        p = item["params"]
        grouped = set(strings([p.get(k) for k in _SHAPES]))
        carried = earlier if explicit else [f for f in earlier if f["column"] not in grouped]
        if not carried or p.get("filter_mode") == "any":
            steps.append(item)
            continue
        filters = merge(carried, p.get("filters", []), adding(r))
        kept = kept or filters != p.get("filters", [])
        steps.append(step(item["operation"], **{**p, "filters": filters}))
    return (make_plan(*steps), True) if kept else (plan, False)


def _mask(df: pd.DataFrame, overview: dict, filters: list[dict], mode: str = "all") -> pd.Series:
    """Which rows pass the filters, with labels resolved as execution would resolve them."""
    filters = [f for f in filters if "$step" not in str(f.get("value"))]
    resolved, _ = resolve_filters(df, overview, filters)
    return pd.Series(df.index.isin(filter_rows(df, resolved, mode).index), index=df.index)


def _needs_no_filter(f: dict, params: dict) -> bool:
    """Whether the plan answers a condition by its shape: a row per value, a missing count, or a target record."""
    if f["op"] in ("eq", "in") and f["column"] in strings([params.get(k) for k in _SHAPES]):
        return True
    if f["op"] == "is_null" and all(m.get("agg") == "count_missing" and m.get("target") == f["column"]
                                    for m in params.get("metrics") or [params]):
        return True
    if any(t["column"] == f["column"] for t in params.get("target_filters", [])):
        return True
    return bool(params.get("entity")) and params.get("entity_column") == f["column"]


def _rows_differ(where: Restriction, steps: list[dict], df, overview: dict) -> bool:
    """Whether the plan analyses rows outside what the question describes. Several steps are taken together,
    so "average for North and for South" may filter one region in each."""
    if not where.conditions:
        return False
    analysed = expected = pd.Series(False, index=df.index)
    mode = "any" if where.any_of else "all"
    for item in steps:
        p = item["params"]
        rows = _mask(df, overview, p.get("filters", []), p.get("filter_mode", "all"))
        if p.get("part"):
            rows &= _mask(df, overview, p["part"], p.get("part_mode", "all"))
        analysed = analysed | rows
        wanted = [f for f in where.filters() if not _needs_no_filter(f, p)]
        expected = expected | (_mask(df, overview, wanted, mode) if wanted else True)
    # A row list or count must cover its full population. Comparing masks alone would miss a strict
    # bound changed to an inclusive one when no uploaded row happens to equal the cutoff.
    exact = len(steps) == 1 and steps[0]["operation"] in ("lookup_rows", "aggregate", "rank")
    if exact:
        filters = steps[0]["params"].get("filters", [])
        for condition in where.conditions:
            if condition.op in {"gt", "gte", "lt", "lte"} and isinstance(condition.value, (int, float)):
                if condition.filter() not in filters:
                    return True
    return bool((analysed & ~expected).any() or ((where.any_of or exact) and (analysed != expected).any()))


def _finds_nothing(where: Restriction, params: list[dict], df, overview: dict) -> bool:
    """A filter written in the wrong code ("2011" where the column holds 0 and 1) leaves an empty result that
    looks like an answer. Only the question's own conditions may come up empty."""
    empty = any(p.get("filters") and not _mask(df, overview, p["filters"], p.get("filter_mode", "all")).any() for p in params)
    mode = "any" if where.any_of else "all"
    return empty and (not where.conditions or bool(_mask(df, overview, where.filters(), mode).any()))


def _in_the_questions_words(plan: dict, where: Restriction, df: pd.DataFrame, overview: dict) -> dict:
    """A provider may state a condition through another column: "in 2012" as a year code of 1. When that
    selects exactly the rows the question describes, the question's own condition takes its place. The
    figures are the same, and follow-ups then build on what the user said."""
    if where.problem or where.empty or where.having or not where.conditions:
        return plan
    read = {c.column for c in where.conditions}
    steps, changed = [], False
    try:
        wanted = _mask(df, overview, where.filters(), "any" if where.any_of else "all")
        for item in steps_of(plan):
            p = item["params"]
            filters = p.get("filters", [])
            if (filters and not p.get("part") and "$step" not in str(filters) and any(f.get("column") not in read for f in filters)
                    and _mask(df, overview, filters, p.get("filter_mode", "all")).equals(wanted)):
                p = {**{k: v for k, v in p.items() if k not in ("filters", "filter_mode")}, **where.params()}
                changed = True
            steps.append(step(item["operation"], **p))
    except (OpError, ValueError, TypeError, KeyError):
        return plan  # an invalid filter is reported when its step runs
    return make_plan(*steps) if changed else plan


_FLAGS = ({"0", "1"}, {"yes", "no"}, {"true", "false"}, {"y", "n"})
_TRUTHS = {"1", "yes", "true", "y"}
# The two loosenings that read a meaning into a phrase (a yes/no property, a column the words do not name) accept
# only questions built from these words, from what the reading already explains, and from at most one more noun.
_PLAIN = frozenset("""a an the of in on for only during is are was were what whats how many much there do does did we i me show give
    tell find get list draw plot make can you please chart bar line histogram number count average avg mean median total sum
    minimum maximum min max lowest highest smallest largest typical daily day days row rows record records entry entries by per
    each which who and with has have got whose where""".split())
# Words that deny what follows or set rows aside; and words that compare, or move away from the rows named.
_DENIES = re.compile(r"n['’]t\b|\b(?:not|no|never|non|nor|neither|without|unless|minus|save|barring|but|except\w*|exclud\w*|instead|apart|"
                     r"aside|besides|outside|skip\w*|remov\w*|drop\w*|avoid\w*|disregard\w*|ignor\w*|omit\w*|leaving|left|lack\w*|fail\w*|"
                     r"cannot|opposed|rather|havent|hasnt|hadnt|wont|cant|arent|isnt|werent|wasnt|dont|doesnt|didnt)\b")
_RELATES = re.compile(r"\b(?:than|versus|vs|compar\w*|differ\w*|between|higher|lower|more|less|fewer|gap|affect\w*|effect\w*|impact\w*|"
                      r"influenc\w*|depend\w*|before|after|since|until|preceding|following|other\w*|rest|else|everyone|all|or|status|"
                      r"categor\w*|types?)\b")


def _plainly(r: Reading, skip: set[int], spare: int) -> bool:
    """Whether the words outside `skip` are all accounted for, save up to `spare` nouns such as a measure's
    nickname ("rentals")."""
    extra = [w.key for i, w in enumerate(r.words) if i not in skip and not r.used[i] and w.key not in _PLAIN]
    return len(extra) <= spare and all(k.isalpha() and not _DENIES.search(k) and not _RELATES.search(k) for k in extra)


def _values(r: Reading, column: str) -> set[str]:
    return {str(v).strip().casefold().removesuffix(".0") for v in r.schema.df[column].dropna().unique()[:3]}


def _flag_asked(r: Reading, column: str) -> bool | None:
    """Whether the question asks for the rows with a yes/no property: True for "rentals on holidays" or "for
    smokers", False for "non-working days". Only that plain frame counts: the column named once, after "on",
    "during", "for" or "only" (or as "non-..."), in a question with nothing else to explain away. Names of two or
    three letters are left alone: they are rarely the words of such a phrase."""
    name = "".join(tokens(column)) if isinstance(column, str) else ""
    if len(name) < 4 or column not in r.schema.df:
        return None
    values = _values(r, column)
    if not values or not any(values <= pair for pair in _FLAGS):
        return None
    keys = [w.key for w in r.words]
    parts = ["".join(tokens(w.text)) for w in r.words]
    found = []  # (first word, word after, whether written as "non-...")
    i = 0
    while i < len(parts):
        for size in (1, 2):
            said = "".join(parts[i:i + size]).removesuffix("s")
            if said in (name, "non" + name):
                found.append((i, i + size, said != name))
                i += size - 1
                break
        i += 1
    if len(found) != 1:
        return None
    (start, end, denied), = found
    if not (denied or start and keys[start - 1] in ("on", "during", "for", "only")):
        return None
    if {*keys[max(start - 2, 1):start], *keys[end:end + 2]} & {"and", "or"}:  # "on holidays or weekends"
        return None
    measured = any(c != column and c in r.schema.numeric for _, c in r.columns)  # then no noun is left unexplained
    return not denied if _plainly(r, set(range(start, end)), 0 if measured else 1) else None


def _touches(params: dict, column: str) -> bool:
    """Whether a step filters or splits by a column."""
    filtered = [f.get("column") for key in ("filters", "part") for f in params.get(key, [])]
    return column in filtered or column in strings([params.get(k) for k in _SHAPES])


def _states_flag(r: Reading, f: dict) -> bool:
    """A filter on a yes/no column that says what the question says: the right side of it, not its opposite."""
    asked = _flag_asked(r, f.get("column"))
    if asked is None or f.get("op") not in ("eq", "ne"):
        return False
    value, values = str(f.get("value")).strip().casefold().removesuffix(".0"), _values(r, f["column"])
    if value not in values or f["op"] == "ne" and len(values) != 2:  # "is not 5" would keep every row
        return False
    return (value in _TRUTHS) == (asked if f["op"] == "eq" else not asked)


def _invented(r: Reading, where: Restriction, steps: list[dict], earlier: list[dict]) -> list[str]:
    """Columns the plan filters on a value, and records it analyses, that the question never states."""
    numbers = {float(w.key.rstrip("%+")) for w in r.words if NUMBER.fullmatch(w.key)}
    numbers |= {float(NUMBER_WORDS[w.key]) for w in r.words if w.key in NUMBER_WORDS}
    if r.has("zero"):
        numbers.add(0.0)
    words = {t for w in r.words for t in tokens(w.text)}
    read = {c.column for c in where.conditions}
    known = {str(v) for _, _, v in r.values} | {str(f["value"]) for f in r.records} | ({str(r.entity["value"])} if r.entity else set())

    def stated(f: dict, value) -> bool:
        if isinstance(value, bool):
            return f["column"] in r.column_list()
        if isinstance(value, (int, float)):
            return float(value) in numbers
        text = str(value)
        return "$step" in text or text in known or bool(tokens(text)) and set(tokens(text)) <= words

    found = []
    for item in steps:
        for f in [*item["params"].get("filters", []), *item["params"].get("part", [])]:
            either = item["params"].get("filter_mode") == "any" and len(item["params"].get("filters", [])) > 1
            if _states_flag(r, f) and not either:
                continue
            if _flag_asked(r, f.get("column")) is not None:  # the other side, even if an earlier answer used it
                found.append(f["column"])
                continue
            if f in earlier:
                continue
            if f.get("op") in ("is_null", "not_null"):
                ok = f.get("column") in read or r.has("missing", "blank", "empty", "null")
            elif f.get("column") in r.schema.dates:
                ok = f.get("column") in read  # dates are written in many ways; the period must have been read
            else:
                values = f.get("value") if f.get("op") == "in" and isinstance(f.get("value"), list) else [f.get("value")]
                ok = f.get("column") in read or all(stated(f, v) for v in values)
            if not ok:
                found.append(str(f.get("column")))
        if (name := item["params"].get("entity")) and not stated({"column": item["params"].get("entity_column")}, str(name)):
            found.append("a record")
        if (rule := item["params"].get("having")) and isinstance(rule, dict) and not stated({}, rule.get("value")):
            found.append("a group threshold")
    return list(dict.fromkeys(found))


def _ascending(item: dict) -> bool:
    p = item["params"]
    aggs = [p.get("agg"), *(m.get("agg") for m in p.get("metrics", []) if isinstance(m, dict))]
    return (p.get("order") in ("asc", "bottom") or p.get("sort") == "ascending"
            or bool(p.get("sort_by")) and not p.get("sort_desc") or "min" in aggs)


def _unsettled(where: Restriction, df: pd.DataFrame, overview: dict) -> list[Condition]:
    """Exclusions of a label the upload does not contain. Which label was meant is the user's decision."""
    table = overview.get("whole", df)  # the whole upload, under global filters
    return [c for c in where.conditions
            if c.op == "ne" and isinstance(c.value, str) and c.column in table
            and not normalized(pd.Series(table[c.column].dropna().unique(), dtype=object)).isin(normalized(pd.Series([c.value]))).any()]


def _excludes(f: dict, condition: Condition) -> bool:
    return f.get("column") == condition.column and f.get("op") == "ne" and str(f.get("value")).casefold() == condition.value.casefold()


def _one_of_several(r: Reading, steps: list[dict]) -> str | None:
    """"Average acidity" in a file with fixed and volatile acidity: a plan that picks one has guessed."""
    used = set(strings([s["params"] for s in steps]))
    for i, word in enumerate(r.words):
        if r.used[i] or len(word.key) < 4 or word.key in FILLER | KEYWORDS:
            continue
        sharing = [c for c in r.schema.numeric if word.key in tokens(c)]
        if len(sharing) > 1 and len(used & set(sharing)) == 1:
            return f"“{word.text}” could mean {', '.join(sharing[:5])}. Name the column you mean."
    return None


def review(question: str, plan: dict, df, overview: dict, memory: Memory) -> Review:
    """Check one AI plan against the question that asked for it."""
    if not all(_well_formed(item["params"]) for item in steps_of(plan)):
        return Review(plan, ["has filters or metrics in an unsupported shape"])
    schema, question = Schema(df, overview), revise(question, memory)
    # "that year" is the period the last answer covered. Resolving it first lets a plan that expresses the same year in
    # another column (a year code, say) be compared by the rows it selects, instead of being refused for "extra" filters.
    question, gap = resolve_period(question, memory)
    if gap:
        return Review(plan, refusal=gap["message"])
    plan = _as_written(plan, Reading(question, schema).uncertain)
    earlier = _earlier(memory)

    def read() -> tuple[Reading, tuple | None, Restriction]:
        reading = Reading(question, schema)
        reading.fix_keywords()
        count = top_count(reading)
        return reading, count, restrict(reading, previous=earlier, thresholds=True)

    plan = _in_the_questions_words(plan, read()[2], df, overview)  # before earlier rows are added to it
    plan, kept = _keep_earlier_rows(Reading(question, schema), plan, memory)
    r, top, where = read()
    if refusal := where.problem or where.empty:
        return Review(plan, refusal=refusal)
    result = Review(plan, notes=["Kept the conditions of the previous result."] if kept else [])
    if where.assumed:
        result.notes.append(where.assumed)
    steps = steps_of(plan)
    params = [s["params"] for s in steps]
    problems = result.problems
    if references_previous(r) and memory.last:
        # For a follow-up the local reader can resolve, a provider may express the same operation
        # with different defaults, but it may not change the chosen measure, grouping or population.
        expected = local_plan(question, df, overview, memory, offer_values=False)
        if expected and expected["type"] == "plan":
            desired = steps_of(expected)
            keys = ("group_by", "chart_type", "x", "y", "color", "target", "agg", "metrics", "part", "target_filters",
                    "interval", "top_n", "order", "sort")
            if len(desired) != len(steps) or any(
                want["operation"] != got["operation"]
                or any(want["params"][k] != got["params"].get(k) for k in keys if k in want["params"])
                or not all(f in got["params"].get("filters", []) for f in want["params"].get("filters", []))
                for want, got in zip(desired, steps)
            ):
                problems.append("changes the previous calculation beyond what the follow-up asks")
    if unnamed := _one_of_several(r, steps):
        return Review(plan, refusal=unnamed)
    if comparison_requested(question) and not any(s["operation"] == "compare_entity" for s in steps):
        problems.append("only looks the record up, without a reference distribution to compare it with")
    # An unsettled exclusion must be repeated as written, so that running the plan asks which label was meant;
    # a plan that guesses, or turns it into "is", could analyse the opposite rows. The other conditions are then
    # compared on the data as usual.
    unsettled = _unsettled(where, df, overview)
    for condition in unsettled:
        if not all(any(_excludes(f, condition) for f in p.get("filters", []))
                   and not any(f.get("column") == condition.column and f.get("op") in ("eq", "in") for f in p.get("filters", []))
                   for p in params):
            problems.append(f"does not exclude the value of {condition.column} exactly as the question writes it")
    compared = [{**s, "params": {**s["params"], "filters": [f for f in s["params"].get("filters", [])
                                                         if not any(_excludes(f, c) for c in unsettled)]}} for s in steps]
    try:
        if _rows_differ(replace(where, conditions=[c for c in where.conditions if c not in unsettled]), compared, df, overview):
            columns = ", ".join(dict.fromkeys(c.column for c in where.conditions))
            problems.append(f"does not apply the question's conditions on {columns}")
        if _finds_nothing(where, params, df, overview):
            problems.append("filters on values that match no rows, although the question's own wording does not")
    except (OpError, ValueError, TypeError, KeyError):
        pass  # an invalid filter is reported when its step runs
    if ignored := [c for c in schema.columns if _flag_asked(r, c) is not None and not any(_touches(p, c) for p in params)]:
        problems.append(f"leaves out the question's condition on {', '.join(ignored)}")
    if extra := _invented(r, where, steps, earlier):
        problems.append(f"adds conditions the question does not state ({', '.join(extra)})")
    for wanted in where.having:
        rule = {"op": wanted["op"], "value": wanted["value"]}
        if not any(p.get("having") == rule and wanted["group"] in strings(p.get("group_by")) for p in params):
            problems.append(f"does not apply the threshold on each {wanted['group']}")
    if top and not any(p.get("top_n") == top[1] for p in params):
        problems.append(f"does not keep the {top[1]} entries asked for")

    unused = {w.key for i, w in enumerate(r.words) if not r.used[i]}
    direction = ranked_direction(r)
    low = (top and top[0] == "bottom") or direction == "asc" or (not direction and unused & set(_LOWS) and not unused & set(_HIGHS))
    high = (top and top[0] == "top") or direction == "desc" or (not direction and unused & set(_HIGHS) and not unused & set(_LOWS))
    if low and not any(_ascending(s) for s in steps) and not any(s["operation"] in _SUMMARIES for s in steps):
        problems.append("does not look for the lowest values")
    if high and not low and all(_ascending(s) for s in steps):
        problems.append("orders from the lowest instead of the highest")
    if ((found := superlative(r)) and not r.column_list(schema.numeric) and not references_previous(r)
            and not r.search(r"\bhow many\b|\bcount\b|\bnumber of\b") and not r.has("size", "sample", "group")):
        # "Chunkiest species" names no measurement. The provider's pick is offered first, never run unasked.
        ranked = next((p for p in params if isinstance(p.get("group_by"), str) and p.get("target") in schema.numeric), None)
        if ranked:
            columns, suggested = ordered_measures(schema, found[1], ranked["target"])
            return Review(plan, choose=ask_measure(found[1], ranked["group_by"], found[2], columns, suggested, ranked.get("agg") or "mean",
                                                   {"filters": ranked["filters"]} if ranked.get("filters") else None))
    if r.search(r"^\s*which\b") and not r.column_list(schema.numeric) and not references_previous(r):
        vague = next((word for word in r.leftover() if word.isalpha() and word.lower().endswith("est")), None)
        if vague and any(s["operation"] in ("rank", "group_aggregate") and s["params"].get("target") in schema.numeric for s in steps):
            return Review(plan, refusal=f"Which measurement should “{vague}” use? Name a column such as {', '.join(schema.numeric[:4])}.")

    if (category := category_split(r)) and r.has("pie", "donut", "doughnut") and not any(
        p.get("chart_type") in ("pie", "donut") and p.get("x") == category
        and not p.get("y") and p.get("agg") in (None, "count", "count_rows") for p in params
    ):
        problems.append(f"does not chart the number of records in each {category}")

    aggs = {a for p in params for a in [p.get("agg"), *(m.get("agg") for m in p.get("metrics", []) if isinstance(m, dict))] if a}
    counting = bool(r.search(r"\bhow many\b|\bcount\b|\bnumber of\b"))
    if r.search(r"\blist (?:them|the (?:matching )?rows|the (?:matching )?records)\b") and not any(
            s["operation"] in ("lookup_rows", "rank") for s in steps):
        problems.append("does not list the requested records")
    if unused & {"draw", "plot", "graph", "chart", "visualise", "visualize"} and not any(
            s["operation"] == "chart" or s["params"].get("visualize") for s in steps):
        problems.append("does not produce the requested chart")
    for word in unused:
        summary = AGGREGATES.get(word)
        if summary not in ("mean", "median", "sum", "std") or summary in aggs or any(s["operation"] in _SUMMARIES for s in steps):
            continue
        chart_default = summary in ("mean", "sum") and any(s["operation"] == "chart" and not s["params"].get("agg") for s in steps)
        if not (chart_default or summary == "sum" and counting and any(a.startswith("count") for a in aggs)):
            problems.append(f"does not compute the {word}")
    if wrong := _averaged_total(r, steps):
        problems.append(wrong)
    split_by = {c for at, c in r.columns if c in r.schema.categories and at not in where.subjects and at
                and r.words[at - 1].key in ("by", "per", "each", "across", "every")}
    shown = {c for p in params for c in strings([p.get(k) for k in (*_SHAPES, "target")])}
    if missing := split_by - shown:
        problems.append(f"does not split the result by {', '.join(sorted(missing))}")
    if not covers(r, plan, listings=True):
        problems.append("leaves out a column or name the question mentions")
    elif unapplied(r, plan):
        problems.append(_WORDING)
    if problems == [_WORDING] and (asked := _unnamed_comparison(r, result.plan)):
        result.problems, result.confirm = [], asked
    if not result.problems:
        result.plan = calendar_order(r, result.plan)
    return result


_WORDING = "does not apply part of the question's wording"


def _averaged_total(r: Reading, steps: list[dict]) -> str | None:
    """A measure that adds up (rentals, units) reported as a mean, when the question names no average: "monthly rentals"
    asks for each month's total, not for the average day. The plan is refused with the reason so it can be corrected."""
    # Only for measures the dataset documents as totals; "per day", "typical" and "on average" ask for a mean on purpose.
    if any(w.key in AGGREGATES for w in r.words) or r.search(r"\bper (?:day|row|record|entry)\b|\bon average\b|\btypical|\busual|\bnormal"):
        return None
    totals = r.schema.language.get("totals") or ()
    for item in steps:
        p = item["params"]
        chart = item["operation"] == "chart"
        if chart and p.get("chart_type") not in ("bar", "line"):
            continue  # a scatter, box or histogram draws the values themselves; nothing is averaged
        for metric in p.get("metrics") or [p]:
            if not isinstance(metric, dict):
                continue
            column = metric.get("target") or (p.get("y") if chart else None)
            # A chart without "agg" averages only when it groups: bars, or a line with an interval.
            summary = metric.get("agg") or ("mean" if chart and (p.get("chart_type") == "bar" or p.get("interval")) else None)
            if column in totals and summary in ("mean", "median"):
                return f"averages {column}, which adds up, although the question names no average (a total per period was asked)"
    return None


def _unnamed_comparison(r: Reading, plan: dict) -> str | None:
    """The question to put when a plan's only fault is a comparison whose column the words do not name ("a
    final grade above 15" for G3). The number and direction are the user's; the column is the provider's
    reading, so the user decides. None when anything else is left unexplained."""
    trial = r.copy()
    filters = [f for s in steps_of(plan) for f in s["params"].get("filters", [])]
    phrases = comparisons(trial)
    for start, end, bounds in phrases:
        if not all(any(f.get("op") == op and f.get("value") == value and f.get("column") in r.schema.numeric for f in filters)
                   for op, value in bounds):
            return None
        trial.consume(start, end)
    if not phrases or unapplied(trial, plan) or not covers(trial, plan, listings=True):
        return None
    keys = [w.key for w in r.words]
    skip: set[int] = set()
    for start, end, _ in phrases:  # "with a final grade above 15": the unnamed column sits between "with" and the number
        j = start - 1
        while j >= 0 and start - j <= 5 and keys[j] not in _HAVING:
            j -= 1
        if j < 0 or keys[j] not in _HAVING:
            return None
        skip.update(range(j + 1, end))
    if not _plainly(r, skip, 1) or not (described := offerable(r.text, plan)):
        return None
    start, end, _ = phrases[0]
    return f"Your words do not name the column meant by “{r.span(start, end)}”. Should I {described}?"


_HAVING = ("with", "has", "have", "whose", "where", "got")


def offerable(question: str, plan: dict) -> str | None:
    """The plan as a sentence to agree to, or None when "yes" could not be an informed answer: the question
    denies something, which a glance at the offer would not check, or a part of the plan has no wording."""
    if _DENIES.search(question.lower()):
        return None
    sentences = [_in_words(item["operation"], item["params"]) for item in steps_of(plan)]
    return ", then ".join(sentences) if all(sentences) else None


def _figure(metric: dict) -> str | None:
    agg, target = metric.get("agg"), metric.get("target")
    if metric.keys() - {"agg", "target"} or agg not in _METRICS and agg != "count_rows":
        return None
    return "number of rows" if agg == "count_rows" else f"{_METRICS[agg]} of {target}" if target else None


def _in_words(operation: str, params: dict) -> str | None:
    """One step as a short instruction. Every parameter must find its way into it."""
    left = dict(params)
    take = left.pop
    filters, mode = take("filters", None), take("filter_mode", "all")
    where = f" where {describe(filters, mode)}" if filters else ""
    if operation == "lookup_rows":
        columns, by, down, limit = take("columns", None), take("sort_by", None), take("sort_desc", False), take("limit", None)
        text = "list the records" + (f" showing {', '.join(strings(columns))}" if columns else "") + where
        text += f", sorted by {by}{' from the largest' if down else ''}" if by else ""
        text += f", at most {limit} shown" if limit else ""
    elif operation in ("aggregate", "group_aggregate"):
        metrics = take("metrics", None) or [{k: take(k) for k in ("agg", "target") if k in left}]
        figures = [_figure(m) for m in metrics]
        if not all(figures):
            return None
        text = f"compute the {' and '.join(figures)}"
        if operation == "group_aggregate":
            keys, order, top = take("group_by", None), take("order", "desc"), take("top_n", None)
            if order not in ("asc", "desc"):
                return None
            text += f" for each {', '.join(strings(keys))}" + where
            end = "lowest" if order == "asc" else "highest"
            text += f", keeping only the {top} {end}" if top else ", lowest first" if order == "asc" else ""
        else:
            text += where
    elif operation == "chart":
        kind, x, y, color = take("chart_type", None), take("x", None), take("y", None), take("color", None)
        agg, top, sort = take("agg", None), take("top_n", None), take("sort", None)
        take("title", None)
        if y and not agg and kind not in ("scatter", "box", "violin", "histogram"):
            return None  # the figure drawn would depend on a default the sentence does not name
        shown = _figure({"agg": agg, "target": y}) if agg and agg != "count" else "number of rows" if agg else y
        if agg and not shown:
            return None
        text = f"draw a {kind} chart of {f'{shown} by {x}' if shown and x else shown or x}"
        text += (f", split by {color}" if color else "") + where
        text += f", keeping only {top}" if top else ""
        text += ", smallest first" if sort == "ascending" else ""
    else:
        return None
    return None if left else text
