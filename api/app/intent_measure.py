"""Superlatives that name no measurement: "chunkiest penguin species", "which region is the strongest".

Several columns can answer such a question (mass, bill depth, flipper length) and each gives a different winner, so the
planner asks which one is meant instead of choosing. A word's usual meaning only orders the options: "chunkiest" lists
mass and size columns first, but the person still chooses. When the measurement is named ("heaviest by body mass") or
the question gives an aggregate on a named column, nothing is ambiguous and this module stays out of the way.
"""

from __future__ import annotations

import re

from .conditions import restrict
from .intent_slots import _COUNTING, _aggregates, _groups, _measures
from .memory import Memory
from .plans import clarify, plan, step
from .reading import Reading, Schema

# Superlative -> direction. "best" and "worst" are left to the provider path, where the verifier asks the same question.
_DESCENDING = {"chunkiest", "heaviest", "fattest", "bulkiest", "biggest", "tallest", "longest", "strongest", "fastest", "oldest",
               "widest", "deepest", "thickest", "priciest", "largest"}
_ASCENDING = {"lightest", "thinnest", "slimmest", "smallest", "shortest", "weakest", "slowest", "youngest", "cheapest", "narrowest"}
# Which column names a superlative usually points at. Only used to put the likeliest options first.
_HINTS = (
    ({"chunkiest", "heaviest", "fattest", "bulkiest", "biggest", "largest", "lightest", "thinnest", "slimmest", "smallest"},
     ("mass", "weight", "size", "girth", "bulk")),
    ({"tallest", "shortest"}, ("height", "tall")),
    ({"longest", "shortest"}, ("length", "long")),
    ({"strongest", "weakest"}, ("strength", "power", "force")),
    ({"fastest", "slowest"}, ("speed", "pace", "velocity")),
    ({"oldest", "youngest"}, ("age",)),
    ({"widest", "narrowest"}, ("width", "wide")),
    ({"deepest"}, ("depth",)),
    ({"thickest"}, ("thickness", "depth")),
    ({"priciest", "cheapest"}, ("price", "cost")),
)
MAX_OPTIONS = 4


def superlative(r: Reading) -> tuple[int, str, str] | None:
    """(word position, word, "desc" or "asc") for an unread superlative such as "chunkiest"."""
    for i, word in enumerate(r.words):
        if not r.used[i] and word.key in _DESCENDING | _ASCENDING:
            return i, word.key, "desc" if word.key in _DESCENDING else "asc"
    return None


def ordered_measures(schema: Schema, word: str, first: str | None = None) -> tuple[list[str], bool]:
    """Numeric columns for a menu, and whether the first was suggested: the one the caller offers, then those the word
    usually points at, then the rest."""
    hints = {hint for words, hinted in _HINTS if word in words for hint in hinted}
    numeric = [c for c in schema.numeric if c not in schema.identifiers]
    liked = [c for c in numeric if any(hint in c.casefold() for hint in hints)]
    columns = list(dict.fromkeys([*([first] if first in numeric else []), *liked, *numeric]))[:MAX_OPTIONS]
    return columns, bool(columns and (columns[0] == first or columns[0] in liked))


def ask_measure(word: str, group: str, order: str, columns: list[str], suggested: bool, agg: str = "mean",
                rows: dict | None = None) -> dict:
    """A choice of measurement. Each option runs the same grouping, ranking, aggregate and rows, with its own column.
    When the first option is a likely reading, a plain "yes" accepts it; nothing runs until the person answers."""
    plans = [plan(step("group_aggregate", group_by=group, target=c, agg=agg, order=order, top_n=1, **(rows or {}))) for c in columns]
    summary = {"mean": "average", "sum": "total", "median": "median"}.get(agg, agg)
    lead = (f"“{word}” could describe different measurements. I would use {columns[0]}; is that what you mean, or which other "
            if suggested else f"“{word}” could describe different measurements. Which ") + f"measurement should the {summary} per {group} use?"
    reply = clarify(lead, columns, plans, kind="measure")
    return {**reply, **({"suggested": 0} if suggested else {})}


def _vague_measure(r: Reading, memory: Memory) -> dict | None:
    """"Chunkiest penguin species": the ranked groups are named, the measurement is not."""
    found = superlative(r)
    if not found:
        return None
    where = restrict(r)
    groups = _groups(r, where, r.schema.categories)
    named = _measures(r, where)
    if where.problem or not groups or any(c in groups for c in named):
        return None
    # The prepared plans rank one grouping by one measurement. A count, a second grouping or a condition on the ranked
    # column ("Is Adelie the heaviest species?") would be dropped from them, so those questions are left unanswered.
    if r.search(_COUNTING) or r.has("size", "sample", "group") or len(groups) != 1 or any(c.column in groups for c in where.conditions):
        return None
    index, word, order = found
    # "rank the customers by average units, smallest first" is a sort order for a listing, not a question about a measurement.
    if r.has("rank", "ranked", "ranking", "sort", "sorted", "order", "list") or r.words[index + 1:index + 2] and r.words[index + 1].key == "first":
        return None
    asked = _aggregates(r)
    agg = asked[0] if asked and asked[0] in ("mean", "sum", "median") else "mean"
    r.consume(index, index + 1)
    if named:  # "heaviest by body mass": the measurement is stated, so it is simply ranked
        return plan(step("group_aggregate", group_by=groups[0], target=named[0], agg=agg, order=order, top_n=1, **where.params()))
    columns, suggested = ordered_measures(r.schema, word)
    if len(columns) < 2:
        return None
    return ask_measure(word, groups[0], order, columns, suggested, agg, where.params())


def is_vague(question: str) -> bool:
    """Whether the words hold a superlative of this kind, for callers that only have the text."""
    return bool(re.search(r"\b(?:" + "|".join(sorted(_DESCENDING | _ASCENDING)) + r")\b", question.casefold()))
