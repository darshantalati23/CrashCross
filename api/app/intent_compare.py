"""The local planner's comparisons of one record with others: new requests, replies that name the record and
follow-ups about the person or comparison already discussed."""

from __future__ import annotations

import re

from .conditions import restrict
from .entities import is_slip
from .intent_slots import _CHART_NOUNS, _MEASURE_WORDS, adding, _aggregates, _groups, merge
from .memory import Memory
from .plans import clarify, plan, step, steps_of
from .reading import KEYWORDS, Reading, Schema

_PEOPLE = ("he", "she", "him", "his", "her", "hers", "they", "them", "their")
_PEERS = ("classmates", "class", "peers", "peer", "rest", "others", "cohort", "everyone", "everybody")
_COMPARE = ("compare", "compared", "comparison", "comparing", "rank", "ranks", "ranked", "percentile", "relative",
            "perform", "performs", "performed", "performing", "performance", "doing", "stand", "standing", "fare",
            "improve", "improvement", "versus", "vs")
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


def _ask_who(r: Reading, people: bool, singular: bool) -> dict | None:
    """"How does she compare?" with nobody discussed yet."""
    # "their average Total" after a condition speaks of the rows just described, not of one person.
    rows = not singular and (_aggregates(r) or r.values or restrict(r.copy(), identities=False).conditions)
    if people and not rows and r.schema.names and (r.has(*_COMPARE) or r.column_list(r.schema.numeric)):
        r.late_names()
        if not r.entity and (template := _comparing(r, r.schema.names[0], "")):
            return clarify("Who do you mean? Type a name or an identifier.", kind="open", template=template)
    return None


def _recast_comparison(r: Reading, memory: Memory) -> dict | None:
    """Changes to the comparison just shown: draw it, narrow its reference group or measure it differently."""
    if not (memory.last and memory.last["operation"] == "compare_entity"):
        return None
    previous = memory.last["params"]

    def again(**changes) -> dict:
        return plan(step("compare_entity", **{**previous, **changes}))

    if re.fullmatch(r"(?:now )?(?:show|chart|plot|graph|visuali[sz]e) (?:this|that|it)(?: comparison)?(?: graphically| as a (?:bar )?(?:chart|graph|plot))?[ .?!]*|show (?:this|that|it) graphically", r.low):
        return again(visualize=True)
    if r.has("incomplete") and r.has("exclude", "excluding"):
        r.consume_words("exclude", "excluding", "assessments", "assessment", "scores")
        return again(complete_cases=r.schema.numeric[:20])
    if r.search(r"\btop quartile\b"):
        metrics = previous.get("columns") or r.schema.numeric
        totals = [c for c in metrics if "total" in c.casefold()]
        if len(metrics) == 1 or len(totals) == 1:
            return again(top_quartile_of=(totals or metrics)[0])
    if r.search(r"^(?:and |now )?(?:(?:only|just) )?(?:against|versus|vs|within|among|only|just)\b"):  # another cohort
        probe = r.copy()
        where = restrict(probe, identities=False)
        cohort = where.filters(skip={memory.entity["column"]})
        if cohort and not (where.problem or where.any_of):
            r.used, r.restriction = probe.used, where
            return again(filters=merge(previous.get("filters", []), cohort, adding(r)))
    return None


def _named_person(r: Reading) -> dict | None:
    """The person a follow-up names, as comparison parameters."""
    r.late_names()
    if r.entity and r.entity["column"] in r.schema.names:
        return {"entity_column": r.entity["column"], "entity": r.entity["value"]}
    return None


def _return_to(r: Reading, memory: Memory) -> dict | None:
    """"Back to Maya": the same comparison for someone discussed before."""
    returning = re.fullmatch(r"(?i)(?:and |now |ok(?:ay)?,? )?(?:go(?:ing)? )?back to (.+?)[ .?!]*", r.text)
    if not returning or memory.comparison is None:
        return None
    r.consume_words("go", "going", "back")
    who = _named_person(r)
    return plan(step("compare_entity", **memory.comparison, **who)) if who else None


def _same_for(r: Reading, memory: Memory) -> dict | None:
    """The same question about someone else: the comparison or the record listing shown last."""
    other = re.fullmatch(r"(?i)(?:and |now )?(?:do (?:the )?same(?: comparison)? for|same(?: comparison| thing)? for|how about|"
                         r"what about|and for|now for|and|also) (.+?)[ .?!]*", r.text)
    # "compare" stays the focus through an overview or chart in between: those do not change the subject.
    if not other or memory.focus not in ("compare", "lookup") or not (who := _named_person(r)):
        return None
    if memory.focus == "compare":
        return plan(step("compare_entity", **(memory.comparison or {}), **who))
    if memory.last and memory.last["operation"] == "lookup_rows":
        shown = {k: v for k, v in memory.last["params"].items() if k == "columns"}
        return plan(step("lookup_rows", **who, **shown))  # the typed name is resolved like any other
    return None


def _about_person(r: Reading, memory: Memory, people: bool) -> dict | None:
    """A question about "her", or a fragment naming another measure of the person being discussed."""
    comparing = memory.focus == "compare"
    metrics = r.column_list(r.schema.numeric)
    if not metrics and r.has("marks", "mark", "scores", "grades"):
        metrics = [c for c in r.schema.numeric if _MEASURE_WORDS.search(c)]
    about = people and (r.has(*_COMPARE) or r.has("do", "did", "about", "score", "scored", "get", "got") or metrics)
    fragment = (memory.focus in ("compare", "lookup") and metrics and not _aggregates(r)
                and re.match(r"(?:and|what about|how about|now|also|only|just|in)\b", r.low))
    if not (about or fragment) or r.entity:
        return None
    base = {"entity_column": memory.entity["column"], "entity": memory.entity["value"], "match": "eq",
            **({"target_filters": memory.entity["target_filters"]} if memory.entity.get("target_filters") else {}),
            **(memory.comparison or {})}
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


def _follow_up_compare(r: Reading, memory: Memory) -> dict | None:
    people = r.has(*_PEOPLE)
    singular = r.has("he", "she", "him", "his", "her", "hers")
    if r.has("they", "them", "their") and not singular and memory.focus in ("rows", "query"):
        return None  # after a list or a total, "their" means those rows, not the person discussed earlier
    if not memory.entity:
        return _ask_who(r, people, singular)
    return (_recast_comparison(r, memory) or _return_to(r, memory) or _same_for(r, memory)
            or _about_person(r, memory, people))
