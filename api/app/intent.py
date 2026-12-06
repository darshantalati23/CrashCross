"""Local planner: common questions and follow-ups become validated plans without any AI call.

Each builder recognises one kind of request from the slots in `reading.py` and takes the rows it
is about from `conditions.py`. A plan is only returned when every meaningful word of the question
has been accounted for and applied; anything else is left to the optional AI planner, so
unfamiliar phrasing is never half-answered.
"""

from __future__ import annotations

import re

from . import bins as banding
from .context import pointer_without_result, resolve_period, use_earlier_result
from .conditions import ROW_NOUNS, comparator_at, comparisons, Condition, restrict, Restriction, yes_no_labels
from .entities import fold, tokens
from .filters import OpError, filter_rows
from .intent_charts import _bands, _chart, _default_agg, _follow_up_chart
from .intent_measure import _vague_measure
from .intent_compare import _COMPARE, _compare, _follow_up_compare
from .intent_slots import (
    _CHART_NOUNS, _COUNTING, NUMBER_WORDS, adding, _aggregates, _binning, _chart_type, _choose_column, _groups,
    inside_names, _labels, _measures, merge, numbered, _paired, split_columns, strings, top_count)
from .memory import Memory
from .plans import MAX_STEPS, clarify, decline, offer, plan, step, steps_of
from .reading import AGGREGATES, KEYWORDS, plurals, Reading, Schema

_TIME_WORDS = r"(?:day|week|month|quarter|year)s?|daily|weekly|monthly|quarterly|yearly|annually"
# Generic words for "a row". A noun such as "employee" only counts when a column is named after it.
_ROW_WORDS = {"row", "record", "entry", "observation", "line", "sample", "case", "one", "item", "sale", "transaction",
              "reading", "measurement", "response"}
_SUPERLATIVES = ("most", "least", "fewest", "more", "less", "fewer", "top", "bottom", "best", "worst", "rank", "ranked")
_INSIGHTS = r"\binsights?\b|\binteresting\b|\bkey findings?\b|\bexploratory\b|\beda\b|\banaly[sz]e (?:this|the|my) (?:data|dataset|file|table)\b"
_CAUSE_WORDS = r"\b(?:influences?|affects?|drives?|determines?|impacts?)\b"
_DIFFERENCE = r"\b(?:differ|differs|differences?|differently)\b|\bsignificantly different\b"
_RANKING = r"\b(?:highest|lowest|most|least|fewest|largest|smallest|biggest|best|worst|greatest|rank|ranked|peak|busiest|higher|lower)\b"
_ASSOCIATED = r"\b(?:associated|related|linked|correlated|connected|factors?|distinguish(?:es)?|differentiates?)\b|" + _CAUSE_WORDS
_SHARE_WORD = r"percent(?:age)?|proportion|fraction|share|%"
_SHARE_LINKS = {"are", "is", "was", "were", "have", "has", "had", "who", "that", "which", "would", "did", "do", "does",
                "come", "comes", "came"}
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
        return decline("The imported file is never edited, and I couldn't turn this into a cleaning step. Quality & Clean "
                       "previews changes to a working copy; a filter leaves rows out of one analysis.")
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
    # "Which reason for choosing the school …" asks about a column called reason; only an unread word asks why.
    reason = any(not r.used[i] and w.key == "reason" and [x.key for x in r.words[i + 1:i + 2]] == ["for"]
                 for i, w in enumerate(r.words))
    why = causal or reason or r.search(r"\bwhy\b|\bwhat caus\w+\b")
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
    measure = (numeric or [c for c in schema.numeric if schema.additive(c)] or schema.numeric)
    if not measure:
        return decline(limitation)
    if forecast and schema.dates:
        spec = dict(chart_type="line", x=schema.dates[0], y=measure[0], agg="sum" if schema.additive(measure[0]) else "mean")
        return offer(limitation, f"Show how {measure[0]} has changed over {schema.dates[0]}", plan(step("chart", **spec, **rows)))
    if causal and len(numeric) >= 2:
        return offer(limitation, f"Show how {numeric[0]} and {numeric[1]} vary together",
                     plan(step("correlation", columns=numeric[:2], method="pearson", **rows)))
    if why and len(schema.columns) > 1:
        return offer(limitation, f"Show what is associated with {measure[0]}", plan(step("associations", target=measure[0], **rows)))
    return offer(limitation, f"Show the distribution of {measure[0]}", plan(step("chart", chart_type="histogram", x=measure[0], **rows)))


def _row_words(schema: Schema) -> set[str]:
    """Words that mean rows in this file: the usual row nouns and the nouns its identifier and name columns use."""
    named = {tokens(c)[0] for c in schema.identifiers + schema.names if tokens(c)}
    documented = set(schema.language.get("rows") or ())
    return ROW_NOUNS | _ROW_WORDS | named | documented | {word + "s" for word in named | _ROW_WORDS}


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
    paired = _paired(r)
    groups = _groups(r, where, r.schema.categories) or paired[:1]
    if not groups and len(r.values) == 1:
        groups = [r.values[0][1]]
    if len(numeric) != 1 or len(groups) != 1:
        return None
    # One named value of the grouping column still means "compare it with the other groups"; two or more
    # name the groups to compare.
    return plan(step("group_compare", group_by=groups[0], target=numeric[0], **where.params(skip=set(groups) - set(paired))))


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
        agg = "sum" if r.has("most", "least") or r.schema.additive(measure) else "mean"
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


# ---- grouping by numbers and dates ----------------------------------------------------------------
MAX_GROUPS = 50  # the most one grouped table lists


def _listed(r: Reading, key: str, ranked: bool) -> dict:
    """Numeric and date groups are listed in their own order, all of them, unless a ranking was asked for."""
    if ranked or not numbered(r.schema, key):
        return {}
    shown = int(r.schema.df[key].nunique(dropna=False))
    return {"order": "group", **({"top_n": min(shown, MAX_GROUPS)} if shown > 20 else {})}


def _too_many_groups(r: Reading, keys: list[str], metric: dict, rows: dict) -> dict | None:
    """A number or date with more values than one table lists: offer intervals instead of cutting it short unasked."""
    wide = next((k for k in keys if numbered(r.schema, k) and r.schema.df[k].nunique() > MAX_GROUPS), None)
    if not wide:
        return None
    distinct = f"{wide} has {r.schema.df[wide].nunique():,} distinct values, more than one table lists ({MAX_GROUPS})."
    if len(keys) > 1:
        return decline(f"{distinct} Group by it alone, or filter the rows first.")
    each = plan(step("group_aggregate", group_by=wide, order="group", top_n=MAX_GROUPS, **metric, **rows))
    if wide in r.schema.dates:
        choices = [(f"Group {wide} by {unit}", plan(step("group_aggregate", group_by=wide, interval=unit, **metric, **rows)))
                   for unit in ("month", "week")]
    elif "metrics" in metric:
        choices = []
    else:
        banded = {k: v for k, v in metric.items() if k == "target" or (k == "agg" and "target" in metric)}
        choices = [(f"Cut {wide} into 10 equal intervals", plan(step("bin_counts", column=wide, bins=10, **banded, **rows)))]
    choices.append((f"Show the first {MAX_GROUPS} values of {wide}", each))
    labels, plans = zip(*choices)
    return clarify(f"{distinct} How should I group it?", labels, plans)


def _count(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    ranked = r.search(r"\b(most|fewest|least)\b(?: number of)? (\w+)")
    ranked = ranked if ranked and ranked[2] in _row_words(schema) else None  # "which team has the most tickets"
    if not (r.search(_COUNTING) or ranked):
        return None
    top = top_count(r)
    where = restrict(r)
    split = split_columns(r, where)
    if where.problem or (set(_groups(r, where, schema.numeric)) - set(split) and _aggregates(r)):
        return None  # "the count and the average of ..." is a grouped table
    columns = _groups(r, where, schema.columns)
    rows = where.params()
    if r.has("distinct", "unique", "different") and columns:
        counted = [c for c in columns if c not in split] if split else columns
        if split and counted:
            return plan(step("group_aggregate", group_by=split[0], agg="count_distinct", target=counted[0],
                             **_listed(r, split[0], bool(ranked or top)), **rows))
        if counted:
            return plan(step("aggregate", agg="count_distinct", target=counted[0], **rows))
    if r.has("valid") and columns and not split:
        return plan(step("aggregate", agg="count_valid", target=columns[0], **rows))
    groups = list(dict.fromkeys(split + _groups(r, where, schema.categories))) if split else _groups(r, where, schema.categories)
    if groups and (split or r.search(r"\b(?:each|per|by|in every|every)\b") or ranked or top):
        order = {"order": "asc"} if (ranked and ranked[1] != "most") or (top and top[0] == "bottom") else {}
        limit = {"top_n": top[1]} if top else {}
        keys = groups[:3] if split and len(groups) > 1 else groups[0]
        if not (ranked or top):
            if wide := _too_many_groups(r, groups[:3] if split else groups[:1], {"agg": "count_rows"}, rows):
                return wide
            order = _listed(r, groups[0], False)
        return plan(step("group_aggregate", group_by=keys, agg="count_rows", **order, **limit, **rows))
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
    quantitatively_filtered = any(c.column in schema.numeric for c in where.conditions)
    shown = [c for c in dict.fromkeys(schema.names[:1] + columns) if c not in {f["column"] for f in r.records}]
    return plan(step("lookup_rows", **rows, **({"columns": shown} if columns else {}),
                     **({"include_structural": False} if quantitatively_filtered else {})))


_SCORE_TERMS = {"mark", "marks", "score", "scores", "grade", "grades"}


def _score_columns(r: Reading) -> list[str]:
    columns = r.schema.numeric
    # A named overall score takes precedence over individual assessments only in score-related wording.
    score_like = [c for c in columns if set(tokens(c)) & _SCORE_TERMS]
    totals = [c for c in columns if tokens(c) == ("total",) or
              (set(tokens(c)) & {"total", "overall", "final"} and c in score_like)]
    grades = any("student" in tokens(c) for c in r.schema.names)
    if r.has(*_SCORE_TERMS, "scored", "student", "students") or (r.has("got", "people") and grades):
        return totals or score_like or columns
    return columns


def _numeric_shorthand(r: Reading) -> dict | None:
    """A row question with a clear condition and an unstated measurement."""
    counting = bool(r.search(r"^how many(?: (?:rows|records|students|people))? (?:who |have |has )?(?:scored|got|are|above|below)\b"))
    listing = bool(r.search(r"^(?:who|(?:show|list)(?: me)? (?:the )?(?:students|people|rows|records|those))\b"))
    if not (counting or listing) or r.entity or r.records or r.column_list(r.schema.numeric) or _pointing_back(r):
        return None
    relative_mean = re.fullmatch(r"how many(?: (?:students|people|rows|records))?(?: (?:scored|are|were))? (above|below) (?:the )?average", r.low)
    if not (relative_mean or comparisons(r)):
        return None
    options = _score_columns(r)
    plans = {}
    for column in options[:4]:
        if relative_mean:
            op = "gt" if relative_mean[1] == "above" else "lt"
            # Recompute the cutoff when global filters change, using the same view for both steps.
            plans[column] = plan(step("aggregate", agg="mean", target=column),
                                 step("aggregate", agg="count_rows", filters=[{"column": column, "op": op, "value": "$step1.value"}]))
            continue
        trial = r.copy()
        where = restrict(trial, previous=[{"column": column}])
        if where.problem or where.assumed or where.empty or not where.conditions or trial.leftover():
            return None
        if counting:
            item = step("aggregate", agg="count_rows", **where.params())
        else:
            labels = list(dict.fromkeys([*r.schema.names[:1], *r.schema.identifiers[:3], column, *r.column_list()]))
            item = step("lookup_rows", columns=labels[:20], include_structural=False, **where.params())
        result = plan(item)
        if not covers(trial, result) or unapplied(trial, result):
            return None
        plans[column] = {**result, "notes": [f"Used “{column}” for the measurement in your question."]}
    if len(plans) == 1:
        return next(iter(plans.values()))
    return clarify("Which column should I use? You can also ask again with its full name.", plans, plans.values()) if plans else None


def _group(r: Reading, memory: Memory) -> dict | None:
    schema = r.schema
    top = top_count(r)
    where = restrict(r)
    if where.problem:
        return None
    paired = _paired(r)
    split = split_columns(r, where)
    # An explicit "by X" says what to group by; another label mentioned elsewhere is then not a grouping.
    groups = split or _groups(r, where, _labels(schema)) or paired[:1]
    numeric = [c for c in _measures(r, where) if c not in groups]
    cue = split or r.search(r"\b(?:by|per|each|across|between|which|rank|compare|top|bottom|for every)\b")
    if not (groups and numeric and (cue or top)):
        return None
    # "How does East compare by section?" shows every section; "by section for East" shows East.
    reference = r.has(*_COMPARE) or r.search(r"\b(?:other|others|rest)\b")
    extra: dict = where.params(skip=set(groups) - set(paired) if reference else set())
    if not top and split and r.search(r"^\s*(?:which|what)\b") and (direction := ranked_direction(r)):
        top = ("bottom" if direction == "asc" else "top", 1)
    if top:
        extra.update(top_n=top[1], order="asc" if top[0] == "bottom" else "desc")
    ranked = bool(top or r.search(_RANKING))
    agg, order = _ranked_groups(r, numeric[0], groups[0])
    if order:
        extra.setdefault("order", order)
    keys = groups[0] if len(groups) == 1 else groups[:3]
    asked = _aggregates(r)
    counted = r.search(r"\b(?:count|number) of (\w+)")
    counted = bool(counted and asked and counted[1] in _row_words(schema))  # "the number of tickets and average hours"
    counted = counted or bool(split and asked and r.search(_COUNTING))
    if len(numeric) > 1 or counted:  # every measure named, never just the first
        metrics = [{"agg": a, "target": c} for c in numeric[:4] for a in (asked or [_default_agg(r, c)])[:3]]
        metric = {"metrics": [{"agg": "count_rows"}] * counted + metrics}
    else:
        metric = {"target": numeric[0], "agg": agg}
    if not ranked:
        rows = {k: extra[k] for k in ("filters", "filter_mode") if k in extra}
        if wide := _too_many_groups(r, groups[:3], metric, rows):
            return wide
        extra.update(_listed(r, groups[0], False))
    return plan(step("group_aggregate", group_by=keys, **metric, **extra))


def _aggregate(r: Reading, memory: Memory) -> dict | None:
    if not r.column_list(r.schema.numeric):
        return None
    where = restrict(r)
    asked, numeric = _aggregates(r), _measures(r, where)
    if where.problem:
        return None
    if not asked:
        # "How much revenue came from Widget?", "units in March": an amount that adds up means its total.
        if not (len(numeric) == 1 and r.schema.additive(numeric[0]) and (where.conditions or r.search(r"\bhow much\b"))
                and not r.search(r"\b(?:which|who|show|list|find|each|per|by)\b|\bwhat (?!(?:were|was|is|are)\b)")):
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


def ranked_direction(r: Reading) -> str | None:
    # An explicit direction settles subjective wording such as "worst (highest)".
    words = {word.key for i, word in enumerate(r.words) if not r.used[i]}
    high = bool(words & {"highest", "largest", "greatest"})
    low = bool(words & {"lowest", "smallest", "fewest"})
    if high == low:
        return None
    return "desc" if high else "asc"


def references_previous(r: Reading) -> bool:
    return bool(_pointing_back(r) or _closing_that(r) or r.search(r"\b(?:break|split) (?:that|it) down\b"))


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


def _rerank(params: dict, numeric: list[str], top: tuple[str, int] | None, sorting: str | None) -> bool:
    """Change which column a ranking orders, how many rows it keeps or from which end."""
    if numeric:
        params["column"] = numeric[0]
    if top:
        params.update(order=top[0], top_n=top[1])
    elif sorting:
        params["order"] = "bottom" if sorting == "asc" else "top"
    return bool(numeric or top or sorting)


def _recalculate(r: Reading, operation: str, params: dict, numeric: list[str], groups: list[str], asked: list[str],
                 top: tuple[str, int] | None, sorting: str | None) -> tuple[str, bool] | None:
    """Change the measure, grouping, aggregation or order of a calculation: the operation that now applies and
    whether anything changed, or None when the change does not fit this calculation."""
    changed = False
    if numeric:
        params.pop("metrics", None)
        params["target"], changed = numeric[0], True
        if params.get("agg") in (None, "count_rows"):
            params["agg"] = "mean"
    if groups and (operation == "group_aggregate" or r.search(r"\b(?:by|per|each)\b")):
        operation, params["group_by"], changed = "group_aggregate", groups[0], True
        params.pop("interval", None)
        if params.get("order") == "group":  # the order of the previous grouping column's own values
            del params["order"]
            params.pop("top_n", None)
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
    return operation, changed


def _refilter(r: Reading, operation: str, params: dict, where: Restriction, dropped: set[str]) -> bool | None:
    """Apply a follow-up's conditions to the calculation: whether anything changed, or None when they cannot combine."""
    new = where.filters()
    if not (new or dropped):
        return False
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
    return True


def _listed_follow_up(r: Reading, memory: Memory) -> dict | None:
    last = memory.last
    if not last or last["operation"] != "lookup_rows" or memory.unanswered:
        return None
    params = last["params"]
    if params.get("entity") or not params.get("filters"):
        return None
    if r.low in ("next page", "show next page", "show the next page"):
        r.consume_words("next", "page")
        offset = params.get("offset", 0) + params.get("limit", 50)
        return plan(step("lookup_rows", **{**params, "offset": offset}))
    sorting = r.search(r"^sort (?:them|those|these|the (?:rows|records)) by\b")
    asked = _aggregates(r) if r.has("their") and r.low.startswith("what ") else []
    if not sorting and not asked:
        return None
    numeric = r.column_list(r.schema.numeric)
    if not numeric:
        # An unnamed statistic refers to the measurement that defined the previous population.
        numeric = list(dict.fromkeys(f["column"] for f in params["filters"] if f["column"] in r.schema.numeric))
    if len(numeric) != 1 or r.values or r.records or r.entity:
        return None
    column = numeric[0]
    if sorting:
        r.consume_words("sort", "ascending", "descending", "first")
        r.consume_words(*_SCORE_TERMS)
        return plan(step("lookup_rows", **{**params, "sort_by": column, "sort_desc": bool(r.search(_DESCENDING)), "offset": 0}))
    filters = {k: params[k] for k in ("filters", "filter_mode") if k in params}
    metrics = [{"target": column, "agg": agg} for agg in asked]
    r.notes.append("Kept the conditions of the previous result.")
    return plan(step("aggregate", **(metrics[0] if len(metrics) == 1 else {"metrics": metrics}), **filters))


def _follow_up_query(r: Reading, memory: Memory) -> dict | None:
    """A fragment that changes one part of the previous calculation and keeps the rest."""
    if not memory.query or memory.focus != "query" or (memory.last or {}).get("operation") == "chart":
        return None
    operation = memory.query["operation"]
    if operation not in ("aggregate", "group_aggregate", "associations", "bin_counts", "rank", "share"):
        return None
    if operation == "group_aggregate" and _pointing_back(r) == "their":
        return None  # "their average" could refer to the leading group or everyone in the grouped result
    regrouped = False
    sorting = "asc" if r.search(_ASCENDING) else "desc" if r.search(_DESCENDING) else None
    short = len(r.words) <= 7 and (sorting or r.has("instead", "only", "ones"))
    related = references_previous(r)
    if not (FOLLOW_UP_OPENING.match(r.low) or short or related):
        return None
    params = dict(memory.query["params"])
    if len(params.get("metrics") or []) == 1:  # an AI plan may write one summary as a list; it changes the same way
        params.update(params.pop("metrics")[0])
    if operation == "associations":
        columns = r.column_list()
        return plan(step(operation, **{**params, "target": columns[0]})) if len(columns) == 1 else None
    changed = False
    binning = _binning(r) if operation == "bin_counts" else {}
    if binning:
        params = {k: v for k, v in params.items() if k not in banding.KEYS} | binning
        changed = True
    top = top_count(r)
    if not top and related and operation == "group_aggregate" and r.search(r"^\s*which\b"):
        if direction := ranked_direction(r):
            top = ("bottom" if direction == "asc" else "top", 1)
            r.consume_words("highest", "largest", "greatest", "lowest", "smallest", "fewest")
    if related and r.search(r"\b(?:break|split) (?:that|it) down\b"):
        r.consume_words("break", "down")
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
    # "And by quality?" regroups. After a ranking, or when the number is a wide measurement beside a table
    # that is already grouped, "by units instead" swaps the measurement.
    ranked = "top_n" in params and params.get("order") != "group"
    split = [c for c in split_columns(r, where, fragment=True)
             if c not in r.schema.numeric or operation == "aggregate" or (not ranked and r.schema.df[c].nunique() <= 20)]
    numeric = [c for c in _groups(r, where, r.schema.numeric) if c not in split]
    groups = list(dict.fromkeys(split + _groups(r, where, r.schema.categories)))
    asked = _aggregates(r)
    if operation == "bin_counts":
        if numeric:
            params["column"], changed = numeric[0], True
    elif operation == "rank":
        if groups or asked:
            return None
        changed = _rerank(params, numeric, top, sorting) or changed
    elif operation == "share":
        if numeric or groups or asked or top or sorting:
            return None
    else:
        edited = _recalculate(r, operation, params, numeric, groups, asked, top, sorting)
        if edited is None:
            return None
        operation, changed = edited[0], edited[1] or changed
        regrouped = operation == "group_aggregate" and groups and params.get("group_by") == groups[0]
    filtered = _refilter(r, operation, params, where, dropped)
    if filtered is None or not (filtered or changed):
        return None
    if operation == "group_aggregate" and regrouped and not (top or sorting):
        metric = {k: params[k] for k in ("target", "agg", "metrics") if k in params}
        rows = {k: params[k] for k in ("filters", "filter_mode") if params.get(k)}
        if wide := _too_many_groups(r, [params["group_by"]], metric, rows):
            return wide
        params.update(_listed(r, params["group_by"], False))
    return plan(step(operation, **{k: v for k, v in params.items() if v != []}))


# Order matters: more specific readings of a question are tried first.
_BUILDERS = (_edit_previous, _listed_follow_up, _follow_up_chart, _threshold, _share, _bands, _vague_measure, _chart, _compare, _follow_up_compare, _insights, _missing, _outliers,
             _associations, _group_difference, _relationship, _period, _count, _follow_up_query, _rank, _lookup, _group,
             _aggregate, _describe)
# These carry the previous request forward themselves; the others read a message on its own.
_FOLLOW_UPS = (_listed_follow_up, _follow_up_chart, _follow_up_compare, _follow_up_query)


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


_ONE = ("he", "she", "him", "his", "her", "hers", "its")  # words that refer to one thing
_CHART_PARTS = ("colour", "color", "title", "bars", "bins", "axis", "axes", "labels", "scale", "legend", "width", "order")
_COUNT_AGGREGATES = ("count", "count_rows", "count_missing", "nunique")
_TOTAL_THRESHOLD = (r"\b(?:more|less|fewer|greater|higher|lower|over|under|above|below)(?: than)? [£$€]?[\d.,]+[kKmM]? "
                    r"(?:in total|total|overall|combined|altogether)\b")


def _abbreviates(short: str, word: str) -> bool:
    """"ord" and "cnt" for "order" and "count": the same first letter, then its letters in order."""
    letters = iter(word)
    return short[:1] == word[:1] and all(letter in letters for letter in short)


def _wrong_count(r: Reading, steps: list[dict]) -> bool:
    """A question that counts something and a plan that lists, sums or counts something else instead."""
    params = [s["params"] for s in steps]
    keys = [w.key for w in r.words]
    inside = inside_names(r)
    asks = r.search(r"\bhow many\b|\bnumber of\b")
    if asks and not (r.entity or r.records) and all(s["operation"] == "lookup_rows" and not s["params"].get("entity") for s in steps):
        return True  # a list of rows does not say how many there are
    counted = any(p.get("agg") in _COUNT_AGGREGATES or any(m.get("agg") in _COUNT_AGGREGATES for m in p.get("metrics", []))
                  for p in params)
    for i, key in enumerate(keys):
        noun = i + 1 if key == "many" and keys[i - 1:i] == ["how"] else i + 2 if keys[i:i + 2] == ["number", "of"] else None
        if (noun and noun < len(keys) and noun not in inside and keys[noun] in _row_words(r.schema) and not counted
                and all(s["operation"] in ("aggregate", "group_aggregate") for s in steps)):
            return True  # "the number of orders, their total revenue" answered with the revenue alone
        if keys[i + 1:i + 2] == ["count"]:  # "order count" in a file with an ord_cnt column means that column
            for column in r.schema.numeric:
                parts = tokens(column)
                if len(parts) == 2 and _abbreviates(parts[0], key) and _abbreviates(parts[1], "count") and column not in strings(params):
                    return True
    return False


def _unresolved_one(r: Reading, steps: list[dict]) -> bool:
    """"his", "she" or "its" with a plan that is not about any one record or leading group."""
    keys = [w.key for w in r.words]
    refers = any(key in _ONE and not (key == "its" and keys[i + 1:i + 2] and keys[i + 1] in _CHART_PARTS)
                 for i, key in enumerate(keys))
    if not refers or r.entity or r.records:
        return False
    return not any("entity" in s["params"] or "$step" in str(s["params"])
                   or any(f.get("column") in r.schema.identifiers for f in s["params"].get("filters", [])) for s in steps)


def _ungrouped(r: Reading, steps: list[dict]) -> bool:
    """"Average X by Y" answered without a row per Y (as two separate averages, say), Y being a number or a date."""
    wanted = [c for c in split_columns(r.copy(), r.restriction or Restriction()) if numbered(r.schema, c)]

    def splits(item: dict, column: str) -> bool:
        p = item["params"]
        shapes = [p.get(k) for k in ("group_by", "x", "color", "row", "col")]
        return column in strings(shapes + [p.get("column")] * (item["operation"] == "bin_counts"))

    return any(not any(splits(item, column) for item in steps) for column in wanted)


_ACROSS_DAYS = r"\b(?:moving|rolling|running|cumulative|change\w*|increase\w*|decrease\w*|grow\w*|grew|trailing|window|day[- ]to[- ]day)\b"
_WHICH_DAY = r"\b(?:which|what) days?\b|\bthe days? (?:with|that|when|where)\b"


def _rows_are_days(r: Reading) -> bool:
    """Whether the table holds one row for each day, so that "average daily rentals" is an average of rows."""
    for column in r.schema.dates[:3]:
        dates = r.schema.df[column].dropna()
        if len(dates) > 1 and dates.is_unique and (dates == dates.dt.normalize()).all() \
                and dates.sort_values().diff().median().days == 1:  # one row per month is not daily
            return True
    return False


def _keeps_days(item: dict, dates: list[str]) -> bool:
    """Whether a step's figures are still figures of single days: listed or ranked rows, a value per date, or a
    mean, median or extreme over days. A total or a count over many days is a different quantity."""
    operation, p = item["operation"], item["params"]
    if operation in ("rank", "lookup_rows"):
        return True
    aggs = {m.get("agg") for m in p.get("metrics") or [p] if isinstance(m, dict)}
    if operation not in ("aggregate", "group_aggregate", "chart") or aggs & {"count", "count_rows", "count_valid"}:
        return False
    per_date = p.get("x") in dates if operation == "chart" else bool(set(strings(p.get("group_by"))) & set(dates))
    rows_drawn = operation == "chart" and p.get("chart_type") in ("histogram", "box", "scatter")
    return per_date or rows_drawn or aggs <= {"mean", "median", "min", "max"}


def _daily_is_the_row(r: Reading, steps: list[dict]) -> bool:
    """Whether "day" and "daily" in the question are already answered by what one row of the table is."""
    if not _rows_are_days(r) or r.search(_ACROSS_DAYS):
        return False
    if r.search(_WHICH_DAY) and not all(item["operation"] in ("rank", "lookup_rows") for item in steps):
        return False  # a figure alone does not say which day
    return all(_keeps_days(item, r.schema.dates) for item in steps)


def _means_one_row(r: Reading, i: int) -> bool:
    """"Daily", "per day", "non-working days": the ways of saying "day" that mean no more than a row. "7 day",
    "busiest day" and "the day on which" ask for something else."""
    word, before = r.words[i].key, r.words[i - 1].key if i else ""
    if word == "days":
        return before.startswith("non") or any(at < i <= r.spans.get(at, at + 1) for at, _ in r.columns)
    return word == "daily" or word == "day" and before in ("per", "a", "each")


_PERIODS = {"month": "month", "months": "month", "monthly": "month", "quarter": "quarter", "quarters": "quarter",
            "quarterly": "quarter", "year": "year", "years": "year", "yearly": "year", "annually": "year"}


def _grouped_by_period(r: Reading, steps: list[dict], word: str) -> bool:
    """"Which month" answered by grouping a column such as "mnth" that holds the month. A month or quarter
    column alone mixes years, so it also needs a year column beside it, or rows dated within one year."""
    unit = _PERIODS.get(word)
    if not unit or word.endswith("ly") and r.has("average", "avg", "mean", "median", "typical"):
        return False  # "average monthly sales" averages month totals, not the rows within each month
    for item in steps:
        p = item["params"]
        columns = [c for c in strings([p.get("group_by"), p.get("x"), p.get("color")]) if c in r.schema.columns]
        holds = {name for c in columns if len(c) >= 2 for name in (unit, "year") if _abbreviates(fold(c), name)}
        if unit not in holds:
            continue
        if "year" in holds:
            return True
        if not r.schema.dates:
            return False  # nothing shows that the months belong to one year
        try:
            rows = filter_rows(r.schema.df, p.get("filters", []), p.get("filter_mode", "all"))
        except OpError:
            return False
        return all(rows[c].dt.year.nunique() <= 1 for c in r.schema.dates)
    return False


_GROUPING_ADVERBS = {"daily": "day", "weekly": "week", "monthly": "month", "quarterly": "quarter", "yearly": "year", "annually": "year"}


def _period_grouping(r: Reading, keys: list[str], inside: set[int]) -> str | None:
    """The unit of "monthly", "per week" or "by year": the question asks for one figure for each period."""
    for i, key in enumerate(keys):  # "average daily rentals by month" groups by month; "daily" describes what is averaged
        if (i not in inside and key in ("per", "each", "every", "by") and keys[i + 1:i + 2] and re.fullmatch(r"(?:day|week|month|quarter|year)s?", keys[i + 1])
                and keys[i + 2:i + 3] not in (["of"], ["type"], ["types"], ["name"], ["number"])):  # "per day of the week" is no period
            return keys[i + 1].rstrip("s")
    for i, key in enumerate(keys):  # "average daily rentals" averages days; it does not ask for one figure per day
        if i not in inside and key in _GROUPING_ADVERBS and not (i and keys[i - 1] in ("average", "avg", "mean", "median", "typical")):
            return _GROUPING_ADVERBS[key]
    return None


def _groups_by_period(r: Reading, steps: list[dict], unit: str, params: list[dict]) -> bool:
    """Whether some step groups by that unit: an interval of it on a date column, or a column holding it (mnth)."""
    if any(p.get("interval") == unit for p in params):
        return True
    if unit == "day" and (_daily_is_the_row(r, steps) or any(p.get("x") in r.schema.dates or set(strings(p.get("group_by"))) & set(r.schema.dates)
                                                             for p in params)):
        return True
    return _grouped_by_period(r, steps, unit + "ly" if unit != "day" else "daily")


def calendar_order(r: Reading, result: dict) -> dict:
    """"Monthly rentals" lists the months in calendar order. A provider's grouped table is otherwise ranked by value, so
    the order is set on the steps that group by the period asked for; only the order of the rows changes."""
    unit = _period_grouping(r, [w.key for w in r.words], inside_names(r))
    if not unit:
        return result
    steps = [step(s["operation"], **({**s["params"], "order": "group"} if s["operation"] == "group_aggregate" and "order" not in s["params"]
                                      and _groups_by_period(r, [s], unit, [s["params"]]) else s["params"])) for s in steps_of(result)]
    return plan(*steps)


def unapplied(r: Reading, result: dict) -> bool:
    """Whether wording that changes the answer is missing from the plan, even though each word is familiar."""
    steps = steps_of(result)
    params = [s["params"] for s in steps]
    conditions = [f for p in params for key in ("filters", "part") for f in p.get(key, [])]
    dated = any(f["column"] in r.schema.dates for f in conditions)
    keys = [w.key for w in r.words]
    inside = inside_names(r)

    def says(pattern: str) -> bool:
        return any(i not in inside and re.fullmatch(pattern, key) for i, key in enumerate(keys))

    if _unresolved_one(r, steps) or _wrong_count(r, steps) or _ungrouped(r, steps):
        return True
    if r.search(_TOTAL_THRESHOLD) and not any("having" in p for p in params):
        return True  # a threshold on a total applies to groups, not to single rows
    if says("cumulative") and (says("time|dates?|" + _TIME_WORDS) or any(c in r.schema.dates for c in r.column_list())):
        return True  # running totals over time are not computed
    if says("combined|altogether|pooled") and any(p.get("color") or isinstance(p.get("group_by"), list) for p in params):
        return True  # asked to keep together what the plan splits
    if r.search(r"\b(?:top|bottom) \d+(?:\.\d+)? ?(?:%|percent|per ?cent)"):
        return True  # a share of a ranking is not supported
    if r.search(r"\b(?:top|bottom) (?:\d+|two|three|four|five|ten)\b") and not any("top_n" in p for p in params):
        return True
    if r.search(r"\b(?:last|this|previous|past|current|latest|first) (?:\d+ )?(?:day|week|month|quarter|year)s?\b") and not dated:
        return True
    if (said := _period_grouping(r, keys, inside)) and not _groups_by_period(r, steps, said, params):
        return True  # "monthly" asks for one figure per month; a date filter alone, or another grouping, does not give it
    if not (dated or any(p.get("interval") for p in params)):
        used = " ".join(fold(s) for s in strings(params) if s in r.schema.columns)  # "a month" with Monthly Spend
        per_row = _daily_is_the_row(r, steps)
        if any(i not in inside and re.fullmatch(_TIME_WORDS, key) and not (per_row and _means_one_row(r, i))
               and re.match(r"day|dai|week|month|quarter|year|annual", key)[0] not in used
               and not _grouped_by_period(r, steps, key)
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
                or all(re.fullmatch(_TIME_WORDS, part) for part in word.split("-"))  # "per year-month" is a period
                or {word, word.rstrip("s"), re.sub(r"ies$", "y", word)} & known):
            continue
        return r.words[j].text
    return None


_RELATIVE = ("who", "with", "whose", "that", "which", "having", "in", "from", "not", "without", "aged", "scoring")


def _pointing_back(r: Reading) -> str | None:
    """The word ("them", "those") that refers to rows described in an earlier message, if there is one."""
    keys = [w.key for w in r.words]
    # Conditions, identifiers and names earlier in this message are what the word refers to instead.
    own = [at for at, _, _ in r.values] + [i for i in range(len(keys)) if comparator_at(keys, i)]
    for i, key in enumerate(keys):
        if key not in ("them", "those", "these", "their") or keys[i + 1:i + 2] in (["columns"], ["variables"], ["two"], ["charts"]):
            continue
        if key in ("those", "these") and keys[i + 1:i + 2] and keys[i + 1] in _RELATIVE:
            continue  # "those who scored above 50" describes the rows itself
        grouping = [at for at, c in r.columns if c in r.schema.categories + r.schema.names] if key == "their" else []
        if r.records or (r.entity and r.entity["at"] < i) or any(at < i for at in own + grouping):
            return None
        return key
    return None


def _carry_back(r: Reading, result: dict, memory: Memory) -> dict | None:
    """Apply the previous result's conditions to "those" rows. None when they cannot be restated as filters."""
    word, last = _pointing_back(r), memory.last
    if not word:
        return result
    if not last:
        return None  # nothing earlier for the word to mean
    if last["operation"] == "narrowing":
        return result  # the clause before already says which rows; they are added to every request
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
        # One level only: a rewritten question that still names an unknown value is simply not offered.
        result = local_plan(question[:word.start] + value + question[word.end:], df, overview, memory, offer_values=False)
        if result and result["type"] == "plan":
            choices.append((value, result))
    if not choices:
        return None
    return clarify(f"{column} has no value “{word.text}”. Which one do you mean?", [v for v, _ in choices], [p for _, p in choices])


# ---- several requests in one message --------------------------------------------------------------
_CLAUSES = re.compile(
    r"(?i)\s*(?:;|,?\s+and then\s|,?\s+and also\s|,\s*then\s|,?\s+and\s+(?=(?:show|give|list|find|plot|draw|chart|compare|count|check|"
    r"how|which|what|the correlation|an? (?:histogram|bar|pie|box|scatter|line|overview)|outliers)\b))\s*")
_RANKED = re.compile(r"(?i)\b(?:highest|most|largest|biggest|best|greatest|top|lowest|least|smallest|fewest|worst|bottom)\b")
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


def _about_leader(clause: str, asked: str, steps: list[dict], df, overview: dict) -> list[dict] | None:
    """"... has the highest average Total, and what is its average Midsem?": the second request is about the group
    the first one found."""
    previous = steps[-1] if steps else None
    if (not re.search(r"(?i)\bits\b", clause) or not _RANKED.search(asked) or not previous
            or previous["operation"] != "group_aggregate" or not isinstance(previous["params"]["group_by"], str)
            or "interval" in previous["params"]):
        return None
    result = local_plan(re.sub(r"(?i)\bits\b", "the", clause), df, overview, Memory())
    if not result or result["type"] != "plan":
        return None
    kept = previous["params"].get("filters", [])
    leader = {"column": previous["params"]["group_by"], "op": "eq", "value": f"$step{len(steps)}.top"}
    return [step(p["operation"], **{**p["params"], "filters": [*kept, *(f for f in p["params"].get("filters", []) if f not in kept), leader]})
            for p in steps_of(result)]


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
    for asked, clause in zip(["", *clauses], clauses):
        if not steps and (conditions := _narrowing(clause, df, overview)):
            carried += conditions
            trial.last = {"operation": "narrowing", "params": {"filters": carried}}
            continue
        if extra := _breakdown(clause, steps, df, overview):
            planned = [extra]
        elif led := _about_leader(clause, asked, steps, df, overview):
            planned = led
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


def _closing_that(r: Reading) -> str | None:
    """"How many is that?" or "split that one by season": a "that" with nothing in the message to refer to."""
    keys = [w.key for w in r.words]
    pointing = keys[-1:] == ["that"] or any(keys[i:i + 2] == ["that", "one"] for i in range(len(keys)))
    return "that" if pointing and not (r.entity or r.records or r.values) else None


def local_plan(question: str, df, overview: dict, memory: Memory, *, offer_values: bool = True) -> dict | None:
    low = " ".join(question.casefold().split()).strip(" ?!.")
    if direct := _meta(low) or _refuse(low):
        return direct
    schema = Schema(df, overview)
    revised = revise(question, memory)
    # "that year" becomes the year the last answer covered (or a question), so a period is never silently dropped.
    revised, missing_period = resolve_period(revised, memory)
    if missing_period:
        return missing_period
    revised, explicit = use_earlier_result(revised, memory)
    # "Who …? List them" asks for the same result twice, not two analyses.
    if re.match(r"(?i)^\s*who\b", revised):
        revised = re.sub(r"(?i)[?,.]\s*(?:please )?list them[.!?]*\s*$", "", revised)
    reading = Reading(revised, schema)
    reading.fix_keywords()
    if not explicit and (stale := pointer_without_result(reading, memory, references_previous(reading))):
        return stale
    if limited := _unsupported(reading.copy(), memory):
        return limited
    if unknown := reading.unknown_value():
        return _unknown_value(reading.text, *unknown, df, overview, memory) if offer_values else None
    clauses = [c for c in _CLAUSES.split(reading.text) if c.strip(" ?.!")]
    if len(clauses) > 1:
        return _compound(clauses, df, overview, memory)
    if unit := _missing_unit(reading):
        refusal = decline(f"This file has no column for “{unit}”, so nothing can be computed per {unit}. "
                          f"Its columns are: {', '.join(schema.columns[:12])}.")
        return {**refusal, "unit": unit}  # with AI allowed, a column may still be proposed for the user to confirm
    if shorthand := _numeric_shorthand(reading):
        return shorthand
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
        if memory.unanswered and memory.turns and result["type"] == "plan" and (build in _FOLLOW_UPS or build is _edit_previous):
            trial.notes.insert(0, memory.skipped())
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
