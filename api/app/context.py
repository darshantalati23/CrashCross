"""Follow-ups that lean on an earlier answer: "that year", and "this" after a message that got no answer.

The conversation keeps two different things apart: the last answered result (`Memory.last`, `Memory.turns`) and the
latest message that was not answered (`Memory.unanswered`). A request that only makes sense through a pronoun must
not quietly attach to the older result when the message in between failed, because the person may mean the failed
request. It is answered only when the earlier result is named, and the answer says which result it used.
"""

from __future__ import annotations

import re

import pandas as pd

from .memory import Memory
from .plans import decline
from .reading import Reading, Schema

_THAT_PERIOD = re.compile(r"(?i)\b(?:that|the same|the above) (year|quarter|month)\b")
# Naming the earlier answered result makes the dependency explicit: "show the previous result as a bar chart".
_EARLIER_RESULT = re.compile(r"(?i)\b(?:the )?(?:previous|earlier|last|prior) (?:answered |successful )?"
                             r"(?:result|answer|table|analysis|calculation|figures?)\b")
# A request to present something: "show this as a line chart", "plot it", "make that a bar chart".
_PRESENTING = re.compile(r"(?i)^\W*(?:(?:and|now|then|ok|okay|please)\W+)*(?:show|plot|draw|chart|graph|display|visuali[sz]e|make|"
                         r"turn|convert|present|give|put)\b")
_POINTERS = ("this", "it", "that", "these", "those", "them")


def period_of_last(memory: Memory) -> tuple[str, str] | None:
    """(unit, text) for the calendar period the last answered step was restricted to, such as ("year", "2011")."""
    bounds: dict[str, dict[str, pd.Timestamp]] = {}
    for item in ((memory.last or {}).get("params") or {}).get("filters") or []:
        if item.get("op") in ("gte", "lt") and isinstance(item.get("value"), str):
            try:
                bounds.setdefault(item["column"], {})[item["op"]] = pd.Timestamp(item["value"])
            except ValueError:
                continue
    for pair in bounds.values():
        if len(pair) != 2:
            continue
        low, high = pair["gte"], pair["lt"]
        if low.day != 1:
            continue
        if low.month == 1 and high == low + pd.DateOffset(years=1):
            return "year", str(low.year)
        if high == low + pd.DateOffset(months=1):
            return "month", low.strftime("%B %Y")
        if low.month % 3 == 1 and high == low + pd.DateOffset(months=3):
            return "quarter", f"Q{(low.month - 1) // 3 + 1} {low.year}"
    return None


def resolve_period(question: str, memory: Memory) -> tuple[str, dict | None]:
    """Replace "that year" by the period the last answer was about, so every later reader sees an explicit period.

    Returns the question (rewritten when it could be) and a decline when "that year" has nothing to point at. A period
    is never guessed and never dropped: dropping it would silently widen the rows to every year in the file.
    """
    found = _THAT_PERIOD.search(question)
    if not found:
        return question, None
    if re.search(r"(?i)\b(?:which|what) (?:year|quarter|month)\b", question):
        # "Which year had the most, and which month in that year ...": the year is found by this very question.
        return question, decline(f"“{found[0]}” refers to a {found[1].lower()} that this question also asks for. Ask for the "
                                 f"{found[1].lower()} first, then ask the follow-up.")
    last = period_of_last(memory)
    if last and last[0] == found[1].lower():
        return question[:found.start()] + last[1] + question[found.end():], None
    return question, decline(f"“{found[0]}” needs an earlier answer for that {found[1].lower()}, and the last answer did not cover a "
                             f"single {found[1].lower()}. Name the {found[1].lower()} you mean, for example “in 2011”.")


_OFF_TOPIC = re.compile(r"(?i)\b(?:python|sql|code|script|e-?mail|download|install|excel macro)\b")


def is_off_topic(question: str, df, overview: dict) -> bool:
    """Whether a message that got no answer was plainly not a question about the data: it names nothing of this dataset
    and asks for something else (code, e-mail). After "Explain this in Python", "show this graphically" can only mean the
    last answered result. A failed data follow-up such as "only the busiest ones?" is not off topic, even though it names
    no column."""
    r = Reading(question, Schema(df, overview))
    return not (r.columns or r.values or r.entity or r.records) and bool(_OFF_TOPIC.search(question))


def use_earlier_result(question: str, memory: Memory) -> tuple[str, bool]:
    """When a later message went unanswered and this one names the last answered result ("the previous result"), read the
    name as "it" and say the dependency is explicit. Otherwise the question is unchanged."""
    if memory.unanswered and memory.turns and _EARLIER_RESULT.search(question):
        return _EARLIER_RESULT.sub("it", question), True
    return question, False


def pointer_without_result(r: Reading, memory: Memory, points_back: bool) -> dict | None:
    """A decline when a request depends on an earlier result ("them", "that", or "show this as a chart") but the message
    just before it was not answered, so it is unclear which request is meant."""
    if not memory.unanswered or memory.off_topic:
        return None  # an off-topic message in between leaves the last answered result as the only possible meaning
    word = next((w.key for w in r.words if w.key in _POINTERS), "that")
    own_subject = r.columns or r.values or r.entity or r.records
    presenting = _PRESENTING.match(r.text) and any(w.key in _POINTERS for w in r.words) and not own_subject
    if not (points_back or presenting):
        return None
    earlier = (f" The last answered result was “{memory.turns[-1]['question'][:100]}”. To continue from it, say so "
               "(for example “show the previous result as a line chart”)." if memory.turns else "")
    return decline(f"“{memory.unanswered[:100]}” was not answered, so I can't tell what “{word}” refers to.{earlier} "
                   "Otherwise ask for the analysis in full.")
