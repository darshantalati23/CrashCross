"""Does a plan apply what the question asks? The check every AI-written plan must pass.

The local planner builds its plans from the question word by word, so its coverage checks are
enough. An AI plan gets the same checks and is also tested on the data: the rows it analyses must
be rows the question describes, it may not add conditions the question never stated, and a
requested ranking, threshold, summary or grouping must be present. Problems name columns, never
values, because a failed check is described back to the provider.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import pandas as pd

from .conditions import NUMBER, Condition, Restriction, restrict
from .entities import normalized, tokens
from .filters import OpError, filter_rows, resolve_filters
from .intent import FOLLOW_UP_OPENING, covers, lifted, revise, unapplied
from .intent_compare import comparison_requested
from .intent_slots import NUMBER_WORDS, adding, merge, strings, top_count
from .memory import Memory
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
    if not earlier or not FOLLOW_UP_OPENING.match(r.low) or (memory.last or {}).get("params", {}).get("filter_mode") == "any":
        return plan, False
    dropped = lifted(r, earlier)
    earlier = [f for f in earlier if f["column"] not in dropped]
    steps, kept = [], False
    for item in steps_of(plan):
        p = item["params"]
        grouped = set(strings([p.get(k) for k in _SHAPES]))
        carried = [f for f in earlier if f["column"] not in grouped]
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
    if f["op"] == "is_null" and params.get("agg") == "count_missing" and params.get("target") == f["column"]:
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
    plan = _as_written(plan, Reading(question, schema).uncertain)
    plan, kept = _keep_earlier_rows(Reading(question, schema), plan, memory)
    r = Reading(question, schema)
    r.fix_keywords()
    earlier = _earlier(memory)
    top = top_count(r)
    where = restrict(r, previous=earlier, thresholds=True)
    if refusal := where.problem or where.empty:
        return Review(plan, refusal=refusal)
    result = Review(plan, notes=["Kept the conditions of the previous result."] if kept else [])
    if where.assumed:
        result.notes.append(where.assumed)
    steps = steps_of(plan)
    params = [s["params"] for s in steps]
    problems = result.problems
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
    except (OpError, ValueError, TypeError, KeyError):
        pass  # an invalid filter is reported when its step runs
    if extra := _invented(r, where, steps, earlier):
        problems.append(f"adds conditions the question does not state ({', '.join(extra)})")
    for wanted in where.having:
        rule = {"op": wanted["op"], "value": wanted["value"]}
        if not any(p.get("having") == rule and wanted["group"] in strings(p.get("group_by")) for p in params):
            problems.append(f"does not apply the threshold on each {wanted['group']}")
    if top and not any(p.get("top_n") == top[1] for p in params):
        problems.append(f"does not keep the {top[1]} entries asked for")

    unused = {w.key for i, w in enumerate(r.words) if not r.used[i]}
    low = (top and top[0] == "bottom") or (unused & set(_LOWS) and not unused & set(_HIGHS))
    high = (top and top[0] == "top") or (unused & set(_HIGHS) and not unused & set(_LOWS))
    if low and not any(_ascending(s) for s in steps) and not any(s["operation"] in _SUMMARIES for s in steps):
        problems.append("does not look for the lowest values")
    if high and not low and all(_ascending(s) for s in steps):
        problems.append("orders from the lowest instead of the highest")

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
    split_by = {c for at, c in r.columns if c in r.schema.categories and at not in where.subjects and at
                and r.words[at - 1].key in ("by", "per", "each", "across", "every")}
    shown = {c for p in params for c in strings([p.get(k) for k in (*_SHAPES, "target")])}
    if missing := split_by - shown:
        problems.append(f"does not split the result by {', '.join(sorted(missing))}")
    if not covers(r, plan, listings=True):
        problems.append("leaves out a column or name the question mentions")
    elif unapplied(r, plan):
        problems.append("does not apply part of the question's wording")
    return result
