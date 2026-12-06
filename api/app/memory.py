"""What one session's conversation remembers: a short transcript, what is being analysed, and any
open question.

The analytical state is kept apart from the transcript, so "how did he do in the project?" still
works after an unrelated question. Everything here lives in the session's memory only; it is
bounded, never shared between sessions, and dropped on reset or when a column it uses changes.
"""

from __future__ import annotations

import copy
import re
import secrets
from dataclasses import dataclass, field

import pandas as pd

from .entities import match_entity, tokens

MAX_TURNS = 8
MAX_REPEATS = 2  # unanswered clarifications before a default is taken

_ORDINALS = {"first": 0, "1st": 0, "1": 0, "second": 1, "2nd": 1, "2": 1, "third": 2, "3rd": 2, "3": 2,
             "fourth": 3, "4th": 3, "4": 3, "last": -1}
_YES = re.compile(r"(?:(?:yes|yeah|yep|sure|ok|okay|alright|fine)[ ,.!]*)?(?:please[ ,.!]*)?"
                  r"(?:(?:use|do|show|go with|that'?s?) ?(?:that|this|it|the (?:suggestion|alternative))?(?: (?:one|instead))?|"
                  r"go ahead|sounds good|correct|right|that one)?[ ,.!]*(?:please|instead)?[ ,.!]*")
_NO = re.compile(r"(?:no|nope|nah|cancel|never ?mind|stop|don'?t|neither|none)(?:[ ,.!]+(?:thanks|thank you|of (?:these|them)))?[ .!]*")
_PADDING = {"i", "mean", "meant", "the", "please", "use", "choose", "select", "pick", "go", "with", "one", "option", "number",
            "instead", "yes", "its", "it", "is", "that", "a", "an", "of", "record", "no", "in", "from"}
_SEXES = {"male": "m", "man": "m", "boy": "m", "female": "f", "woman": "f", "girl": "f"}


@dataclass
class Memory:
    turns: list[dict] = field(default_factory=list)  # bounded transcript, for planner context
    entity: dict | None = None      # {"column", "value", "target_filters"?}
    comparison: dict | None = None  # parameters of the last peer comparison, without the entity
    query: dict | None = None       # last table calculation: {"operation", "params"}
    chart: dict | None = None       # parameters of the last chart
    last: dict | None = None        # last executed step
    focus: str | None = None        # what a fragment such as "and in quiz?" refers to: compare, lookup, query or rows
    pending: dict | None = None     # open clarification
    unanswered: str = ""            # the latest message, if it got no answer: "that" or "them" may then mean it
    off_topic: bool = False         # that message named no column, value or record, so it was probably not about the data

    def copy(self) -> "Memory":
        return copy.deepcopy(self)

    def record(self, question: str, steps: list[dict], summary: str) -> None:
        """Update the analytical state after steps ran successfully."""
        self.unanswered, self.off_topic = "", False
        for step in steps:
            operation, params = step["operation"], step["params"]
            if operation == "compare_entity" or (operation == "lookup_rows" and params.get("entity")):
                self.entity = {"column": params["entity_column"], "value": params["entity"],
                               **({"target_filters": params["target_filters"]} if params.get("target_filters") else {})}
                self.focus = "compare" if operation == "compare_entity" else "lookup"
            elif operation == "lookup_rows":
                self.focus = "rows"  # a list of records: "them" now means the list
            if operation == "compare_entity":
                self.comparison = {k: v for k, v in params.items()
                                   if k not in ("entity_column", "entity", "match", "target_filters", "visualize", "focus")}
            elif operation == "chart":
                self.chart = dict(params)
            elif operation in ("aggregate", "group_aggregate", "value_counts", "rank", "correlation", "associations", "bin_counts", "group_compare", "share"):
                self.query = {"operation": operation, "params": dict(params)}
                self.focus = "query"
            self.last = {"operation": operation, "params": dict(params)}
        self.turns.append({"question": question[:500], "operations": [s["operation"] for s in steps], "summary": summary[:300]})
        del self.turns[:-MAX_TURNS]

    def skipped(self) -> str:
        """What to say with an answer that builds on an earlier one because the latest message got none."""
        earlier = f"“{self.turns[-1]['question'][:100]}”" if self.turns else "the earlier answer"
        return f"Your message “{self.unanswered[:100]}” was not answered, so it is not applied here; this builds on {earlier}."

    def point_at(self, column: str, value: str, target_filters: list[dict]) -> None:
        """One record was singled out (the top scorer, a record found by identifier): "his" now means it."""
        self.entity = {"column": column, "value": value, **({"target_filters": target_filters} if target_filters else {})}
        self.comparison, self.focus = None, "lookup"

    def forget_columns(self, columns: set[str]) -> None:
        """Drop state that depends on columns whose meaning changed."""
        def uses(value) -> bool:
            if isinstance(value, dict):
                return any(uses(v) for v in value.values())
            if isinstance(value, list):
                return any(uses(v) for v in value)
            return isinstance(value, str) and value in columns
        for name in ("entity", "comparison", "query", "chart", "last"):
            if uses(getattr(self, name)):
                setattr(self, name, None)
        if (self.focus == "query" and not self.query) or (self.focus in ("compare", "lookup") and not self.entity):
            self.focus = None
        self.pending = None

    def ask(self, question: str, reply: dict) -> dict:
        """Turn a planner clarification into an open question with an id."""
        self.pending = {"id": secrets.token_urlsafe(12), "question": question, "message": reply["message"],
                        "options": list(reply.get("options", []))[:4], "plans": list(reply.get("plans", []))[:4],
                        "kind": reply.get("kind", "choice"), "template": reply.get("template"), "suggested": reply.get("suggested"),
                        "repeats": 0}
        return self.pending


def interpret_reply(pending: dict, text: str) -> tuple[str, int | None]:
    """Which option of the open question a typed message names.

    Returns ("choose", index), ("cancel", None), ("unclear", None) when it agrees without saying
    which option, or ("other", None) when it is not an answer to the question.
    """
    reply = " ".join(text.casefold().split()).strip(" .!")
    options = pending["options"]
    if not reply:
        return "other", None
    if _NO.fullmatch(reply):
        return "cancel", None
    ordinal = re.fullmatch(r"(?:(?:yes|use|choose|pick|go with|select)[ ,]+)?(?:the )?(?:option |number |#)?"
                           r"(first|second|third|fourth|last|1st|2nd|3rd|4th|[1-4])(?: (?:one|option|choice|record))?(?: instead| please)?", reply)
    if ordinal and options:
        index = _ORDINALS[ordinal[1]]
        index = len(options) - 1 if index == -1 else index
        if 0 <= index < len(options):
            return "choose", index
    if _YES.fullmatch(reply):
        if pending["kind"] == "measure":  # a bare "yes" accepts the measurement the question proposed, and only that one
            return ("choose", pending["suggested"]) if pending.get("suggested") is not None else ("unclear", None)
        actionable = [i for i, plan in enumerate(pending["plans"]) if plan]
        if actionable and (pending["kind"] == "offer" or len(actionable) == 1):
            return "choose", actionable[0]
        return "unclear", None
    return _by_label(options, reply)


def _by_label(options: list[str], reply: str) -> tuple[str, int | None]:
    """Match the reply to exactly one option by the words it names."""
    words = [w for w in tokens(reply) if w not in _PADDING]
    if not words or not options:
        return "other", None
    labelled = [tokens(option) for option in options]

    def states(label: list[str], word: str) -> bool:  # "the male one" names the option marked "Gender M"
        letter = _SEXES.get(word)
        return word in label or any(a in ("gender", "sex") and b == letter for a, b in zip(label, label[1:]))

    hits = [i for i, label in enumerate(labelled) if all(states(label, w) for w in words)]
    if not hits:
        hits = [i for i, label in enumerate(labelled) if all(any(part.startswith(w) and len(w) >= 3 for part in label) for w in words)]
    if not hits:
        _, found = match_entity(pd.Series(options, dtype=object), " ".join(words), discovering=True)  # only offered options
        hits = [i for i, option in enumerate(options) if option in found["candidates"]] if found["status"] == "matched" else []
    if len(hits) == 1:
        return "choose", hits[0]
    return ("unclear", None) if hits else ("other", None)
