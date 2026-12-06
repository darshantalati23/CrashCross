"""What a question restricts: the rows it asks about, read as explicit conditions.

`reading.py` finds the words (columns, category values, names, numbers). This module turns the
phrases around them into conditions: values and their negation, numeric bounds and ranges, date
periods, missing or present values, yes/no attributes, thresholds on group totals, and whether
conditions are joined by "and" or "or". Every planner path takes its filters from here, so a bound
or a negation is read the same way everywhere, and logic that cannot be expressed faithfully is
reported instead of dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from .reading import Reading

NUMBER = re.compile(r"-?\d+(?:\.\d+)?%?\+?")
# Longest phrases first, so "no more than" is never read as "more than".
_PREFIXES = tuple((tuple(phrase.split()), op) for phrase, op in (
    ("greater than or equal to", "gte"), ("more than or equal to", "gte"), ("less than or equal to", "lte"),
    ("no more than", "lte"), ("not more than", "lte"), ("no greater than", "lte"), ("no higher than", "lte"),
    ("no less than", "gte"), ("not less than", "gte"), ("no fewer than", "gte"), ("no lower than", "gte"),
    ("not exceeding", "lte"), ("not above", "lte"), ("not over", "lte"), ("not under", "gte"), ("not below", "gte"),
    ("a minimum of", "gte"), ("minimum of", "gte"), ("a maximum of", "lte"), ("maximum of", "lte"),
    ("at least", "gte"), ("at most", "lte"), ("up to", "lte"), ("greater than", "gt"), ("more than", "gt"),
    ("higher than", "gt"), ("larger than", "gt"), ("bigger than", "gt"), ("longer than", "gt"), ("older than", "gt"),
    ("less than", "lt"), ("fewer than", "lt"), ("lower than", "lt"), ("smaller than", "lt"), ("shorter than", "lt"),
    ("younger than", "lt"), ("equal to", "eq"), ("equals", "eq"), ("above", "gt"), ("over", "gt"), ("exceeding", "gt"),
    ("exceeds", "gt"), ("exceed", "gt"), ("below", "lt"), ("under", "lt"), ("exactly", "eq"), (">=", "gte"), ("<=", "lte"),
    (">", "gt"), ("<", "lt"), ("=", "eq")))
_SUFFIXES = (({"or"}, {"more", "higher", "above", "greater", "over", "longer", "better"}, "gte"),
             ({"or"}, {"less", "fewer", "lower", "below", "under", "shorter"}, "lte"),
             ({"and"}, {"above", "over", "higher", "up"}, "gte"), ({"and"}, {"below", "under", "lower"}, "lte"))
_NEGATORS = {"not", "without", "excluding", "exclude", "excludes", "except", "outside", "ignoring", "ignore", "omitting",
             "neither", "nor", "never", "arent", "isnt", "werent", "wasnt", "dont", "doesnt", "didnt"}
# Verbs that say a score equals the number that follows: "scored 27", "did not get 27".
_SCORING = {"scored", "score", "scores", "got", "get", "gets", "earned", "earn", "earns"}
_SKIPPED = {"the", "a", "an", "any", "in", "from", "for", "of", "at", "with", "is", "are", "was", "were", "be", "being"}
_UNRECORDED = ("unrecorded", "unknown", "unreported", "unspecified")  # other ways of saying a value is missing
_BLANK = ("missing", "blank", "empty", "null", *_UNRECORDED)
_ABSENT_AFTER = re.compile(r"(?:values? )?(?:(?:is|are|was|were) )?(?:(?:missing|blank|empty|null|unrecorded|unknown|unreported|"
                           r"unspecified)\b|not (?:been )?(?:recorded|known|reported|specified|given)\b)")
_REMOVED = re.compile(r"(?:(?:values?|ones|rows|entries) )?(?:(?:are|were|is|was) )?(?:excluded|removed|dropped|omitted|ignored|left out)\b")
_MONTHS = {name: number for number, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"), ("july", "jul"),
    ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"), ("december", "dec")), 1)
           for name in names}
_QUARTERS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "last": 4}
_UNITS = {"day": "D", "week": "W", "month": "M", "quarter": "Q", "year": "Y"}
# Nouns that mean "rows" in a threshold such as "regions with at least 60 orders".
ROW_NOUNS = {"rows", "records", "entries", "orders", "tickets", "transactions", "sales", "responses", "items", "cases",
             "observations", "readings", "samples", "students", "respondents", "employees", "people"}
_YES_NO = ({"yes", "no"}, {"true", "false"}, {"y", "n"})
_SYMBOLS = {"eq": "is", "ne": "is not", "gt": "above", "gte": "at least", "lt": "below", "lte": "at most",
            "is_null": "is missing", "not_null": "is present", "in": "is one of", "contains": "contains",
            "starts_with": "starts with"}


@dataclass
class Condition:
    column: str
    op: str
    value: object = None
    start: int = 0          # word positions of the phrase, used to find what an "or" joins
    end: int = 0
    negated: bool = False

    def filter(self) -> dict:
        return {"column": self.column, "op": self.op, **({} if self.op in ("is_null", "not_null") else {"value": self.value})}


@dataclass
class Restriction:
    conditions: list[Condition] = field(default_factory=list)
    outside: int = 0                # conditions that together mean "outside a range"
    having: list[dict] = field(default_factory=list)   # thresholds on a group's total, average or count
    any_of: bool = False
    problem: str | None = None      # logic that cannot be expressed faithfully
    empty: str | None = None        # a period in which the file has no rows
    assumed: str | None = None      # a relative period, read as the latest one in the file
    subjects: set[int] = field(default_factory=set)    # column mentions that belong to a condition

    def filters(self, skip: set = frozenset()) -> list[dict]:
        """Filters for a plan. `skip` names columns the plan groups by, whose listed values it shows anyway."""
        kept = [c for c in self.conditions if not (c.op == "eq" and c.column in skip and not self.any_of)]
        values: dict[str, list] = {}
        for c in kept:
            if c.op == "eq":
                values.setdefault(c.column, [])
                if c.value not in values[c.column]:
                    values[c.column].append(c.value)
        out, done = [], set()
        for c in kept:
            if c.op != "eq":
                out.append(c.filter())
            elif c.column not in done:
                done.add(c.column)
                found = values[c.column]
                out.append({"column": c.column, "op": "eq", "value": found[0]} if len(found) == 1
                           else {"column": c.column, "op": "in", "value": found})
        return out

    def params(self, skip: set = frozenset()) -> dict:
        found = self.filters(skip)
        if not found:
            return {}
        return {"filters": found, **({"filter_mode": "any"} if self.any_of and len(found) > 1 else {})}


def describe(filters: list[dict], mode: str = "all") -> str:
    """Conditions in words, for notes, findings and checks."""
    parts = []
    for f in filters:
        value = f.get("value")
        value = ", ".join(map(str, value)) if isinstance(value, list) else value
        parts.append(f"{f['column']} {_SYMBOLS.get(f['op'], f['op'])}" + ("" if f["op"] in ("is_null", "not_null") else f" {value}"))
    return (" or " if mode == "any" else " and ").join(parts)


def comparator_at(keys: list[str], i: int) -> tuple[int, str] | None:
    """(words used, operator) when a comparison phrase starts at word `i` and a number follows it."""
    for words, op in _PREFIXES:
        end = i + len(words)
        if tuple(keys[i:end]) == words and end < len(keys) and (keys[end] == "zero" or NUMBER.fullmatch(keys[end])):
            return len(words), op
    return None


_INVERSE = {"eq": "ne", "ne": "eq", "gt": "lte", "lte": "gt", "gte": "lt", "lt": "gte"}


def _left_out(found: Restriction, bounds: list[tuple[str, object]]) -> list[tuple[str, object]]:
    """"Not between 10 and 20" is below 10 or above 20: the two inverted ends are alternatives."""
    if len(bounds) > 1:
        found.any_of, found.outside = True, found.outside + len(bounds)
    return [(_INVERSE[op], value) for op, value in bounds]


def _number(key: str) -> float | int:
    value = 0.0 if key == "zero" else float(key.rstrip("%+"))
    return int(value) if value.is_integer() else value


def _mention_end(r: Reading, at: int) -> int:
    return r.spans.get(at, at + 1)


def _negation(r: Reading, at: int) -> int | None:
    """Where the words that leave out the phrase starting at `at` begin, if there are any."""
    keys = [w.key for w in r.words]
    k = at - 1
    # "is not = Active" and "not equal to Active" negate across the words that state the comparison.
    while k >= 0 and (keys[k] in _SKIPPED or keys[k] in _SCORING or keys[k] in ("=", "equal", "equals")
                      or keys[k] == "to" and k and keys[k - 1] == "equal"):
        k -= 1
    if k < 0:
        return None
    if keys[k] in _NEGATORS:
        return k - 1 if k and keys[k] in ("nor",) and keys[k - 1] == "neither" else k
    if k and keys[k - 1:k + 1] in (["other", "than"], ["apart", "from"], ["aside", "from"], ["leaving", "out"], ["left", "out"],
                                   ["leave", "out"]):
        return k - 1
    if keys[k] in ("apart", "aside"):
        return k
    if keys[k] == "out" and k and keys[k - 1] in ("leaving", "leave", "left", "ruled", "rule", "filter", "filtering"):
        return k - 1
    if keys[k] in ("include", "including", "counting") and k and keys[k - 1] in _NEGATORS:
        return k - 1
    if keys[k] == "but" and set(keys[:k]) & {"all", "every", "everyone", "everybody", "everything"}:
        return k
    return None


def _states_a_score(r: Reading, keys: list[str], i: int) -> bool:
    """Whether the number after a scoring verb is the score. "Got 27", "scored 27 in Quiz", "get 27 marks" are; "get 5 penguins
    with the largest mass" asks for five rows, so the number is not read as a value to match."""
    if keys[i - 1] in ("scored", "got", "earned"):
        return True
    after = keys[i + 1] if i + 1 < len(keys) else ""
    return after in ("", "marks", "mark", "points", "point", "pts", "in", "on", "for", "and", "or", "out") or any(
        at == i + 1 for at, _ in r.columns)


# ---- missing and present values -----------------------------------------------------------------
def _says_recorded(words: list[str]) -> bool:
    """"a recorded", "a known", "valid": the words between "have" and a column that ask for rows where it has a value."""
    return bool(set(words) & {"recorded", "known", "valid"}) and set(words) <= {"a", "an", "any", "recorded", "known", "valid"}


def _missingness(r: Reading, found: Restriction) -> None:
    keys = [w.key for w in r.words]
    for i, key in enumerate(keys):  # "ignoring missing values": calculations already leave them out
        if not r.used[i] and key in ("ignoring", "excluding", "skipping", "without", "dropping", "ignore", "exclude"):
            k = i + 1 + (keys[i + 1:i + 2] == ["the"])
            if keys[k:k + 1] and keys[k] in ("missing", "blank", "empty", "null") and (
                    k + 1 == len(keys) or keys[k + 1] in ("values", "value", "ones", "entries", "data")):
                r.consume(i, min(k + 2, len(keys)))
    for at, column in list(r.columns):
        end, k = _mention_end(r, at), at - 1
        while k >= 0 and keys[k] in ("a", "an", "any", "recorded", "known", "valid", "value", "for", "the"):
            k -= 1
        before = keys[k] if k >= 0 else ""
        start, stop, op = None, end, None
        if before in ("no", "without", "lack", "lacks", "lacking", "missing", "blank", "empty", *_UNRECORDED):
            start, op = k, "is_null"
        elif tail := _ABSENT_AFTER.match(" ".join(keys[end:end + 4])):
            start, stop, op = at, end + len(tail[0].split()), "is_null"
        elif before in ("answer", "give", "record", "provide", "report", "fill") and k and keys[k - 1] in ("not", "didnt"):
            start, op = k - 2 if keys[k - 1] == "not" and keys[k - 2:k - 1] == ["did"] else k - 1, "is_null"
        elif k >= 0 and keys[k] in ("have", "has", "had", "with") and (keys[k + 1:at] in (["a"], ["an"]) and (
                end == len(keys) or keys[end] in ("recorded", "at")) or _says_recorded(keys[k + 1:at])):
            start, op = k, "not_null"  # "with a Total recorded", "have a recorded sex", "have a known sex"
        if op is None or all(r.used[start:at]) and start < at:
            continue
        if any(start <= i < stop and keys[i] in (*_BLANK, "not") for i, _, _ in r.values):
            continue  # "unknown" is a label in this file, so it is read as that label, not as a blank
        # "Sex unknown ones excluded", "missing sex removed": the rows that do have it.
        removed = op == "is_null" and _REMOVED.match(" ".join(keys[stop:stop + 5]))
        if removed:
            op, stop = "not_null", stop + len(removed[0].split())
        # "Excluding missing sex", "leaving out birds with unrecorded sex": likewise.
        negated = _negation(r, start)
        if (negated is None and start > 1 and keys[start - 1] in ("with", "whose") and not r.used[start - 2]
                and (keys[start - 2].endswith("s") or keys[start - 2] in (*ROW_NOUNS, "those", "anyone", "everyone", "people"))):
            negated = _negation(r, start - 2)
        if negated is not None:
            r.consume(negated, start)
            op = "not_null" if op == "is_null" else "is_null"
        r.consume(start, stop)
        found.conditions.append(Condition(column, op, None, start if negated is None else negated, stop,
                                          bool(removed) or negated is not None))
        found.subjects.add(at)


# ---- numeric comparisons and group thresholds ----------------------------------------------------
def comparisons(r: Reading) -> list[tuple[int, int, list[tuple[str, float]]]]:
    """(first word, word after the phrase, [(operator, number)]) for every numeric condition phrase."""
    keys = [w.key for w in r.words]
    found, i = [], 0
    while i < len(keys):
        if r.used[i]:
            i += 1
            continue
        spread = None
        if keys[i] in ("between", "from") or keys[i:i + 2] == ["in", "range"]:
            j = i + (3 if keys[i:i + 3] == ["in", "the", "range"] else 2 if keys[i:i + 2] == ["in", "range"] else 1)
            k = j + 1
            if keys[k:k + 2] == ["up", "to"]:
                k += 1
            if (j < len(keys) and NUMBER.fullmatch(keys[j]) and k + 1 < len(keys)
                    and keys[k] in ("and", "to", "-", "–", "through") and NUMBER.fullmatch(keys[k + 1])):
                end, exclusive = k + 2, keys[k + 2:k + 3] == ["exclusive"]
                end += keys[end:end + 1] in (["inclusive"], ["exclusive"])
                spread = (i, end, [("gt" if exclusive else "gte", _number(keys[j])), ("lt" if exclusive else "lte", _number(keys[k + 1]))])
        if spread is None and (match := comparator_at(keys, i)):
            j = i + match[0]
            spread = (i, j + 1, [(match[1], _number(keys[j]))])
        if spread is None and NUMBER.fullmatch(keys[i]):
            for joins, words, op in _SUFFIXES:
                if keys[i + 1:i + 2] and keys[i + 1] in joins and keys[i + 2:i + 3] and keys[i + 2] in words:
                    spread = (i, i + 3, [(op, _number(keys[i]))])
            if spread is None and (keys[i].endswith("+") or keys[i + 1:i + 2] == ["plus"]):
                spread = (i, i + 1 + (keys[i + 1:i + 2] == ["plus"]), [("gte", _number(keys[i]))])
            if spread is None and i and keys[i - 1] in _SCORING and not keys[i].endswith("%") and _states_a_score(r, keys, i):
                # The verb is part of the phrase so that "did not score 27" is negated like "not exactly 27". Like every
                # negation, it leaves out missing values: nobody who has no score "did not score 27".
                spread = (i - 1, i + 1, [("eq", _number(keys[i]))])
        if spread:
            found.append(spread)
            i = spread[1]
        else:
            i += 1
    return found


def _subject(r: Reading, start: int, end: int) -> list[tuple[int, str]]:
    """The column mentions a numeric phrase applies to: "above 20 in both Midsem and Endsem", "Total above 60"."""
    keys = [w.key for w in r.words]
    numeric = {at: c for at, c in r.columns if c in r.schema.numeric}
    if keys[end:end + 1] and keys[end] in ("in", "for", "on"):
        k = end + 1
        while keys[k:k + 1] and keys[k] in ("both", "each", "all", "of", "the"):
            k += 1
        named = []
        while k in numeric:
            after = _mention_end(r, k)
            if named and any(comparator_at(keys, m) for m in range(after, min(after + 3, len(keys)))):
                break  # "... and Quiz below 10" starts its own condition
            named.append((k, numeric[k]))
            if keys[after:after + 1] not in (["and"], ["&"]):
                break
            k = after + 1
        if named:
            return named
    ordered = sorted(numeric.items())
    before = [(at, c) for at, c in ordered if start - 5 <= at < start]
    after = [(at, c) for at, c in ordered if end <= at <= end + 3]
    if before and (not after or start - _mention_end(r, before[-1][0]) <= after[0][0] - end):
        return before[-1:]
    return after[:1] or ordered[-1:]


def _thresholds(r: Reading, found: Restriction) -> None:
    """"Customers with total revenue above 500" restricts groups by their total, never single rows."""
    keys = [w.key for w in r.words]
    groups = [(at, c) for at, c in sorted(r.columns)
              if c in r.schema.categories + r.schema.names and r.schema.df[c].nunique() <= 0.9 * len(r.schema.df)]
    for start, end, bounds in comparisons(r):
        group = next(((at, c) for at, c in reversed(groups) if 0 < start - at <= 12), None)
        if not group or len(bounds) != 1:
            continue
        window = list(range(_mention_end(r, group[0]), start))
        links = [i for i in window if keys[i] in ("with", "whose", "having", "where", "have", "has", "had", "made", "make", "placed")]
        if not links:
            continue
        words = {"average": "mean", "avg": "mean", "mean": "mean", "total": "sum", "sum": "sum", "combined": "sum",
                 "median": "median", "maximum": "max", "minimum": "min"}
        said = next((i for i in window if keys[i] in words and not r.used[i]), None)
        noun = end if keys[end:end + 1] and keys[end] in ROW_NOUNS else None
        spec: dict = {"group": group[1], "op": bounds[0][0], "value": bounds[0][1]}
        if said is None and noun is not None:
            spec.update(agg="count_rows")
            r.consume(noun, noun + 1)
        elif said is not None:
            measures = [(at, c) for at, c in r.columns if c in r.schema.numeric and (said < at < start or end <= at <= end + 3)]
            if not measures:
                continue
            at, column = measures[0]
            spec.update(agg=words[keys[said]], target=column)
            r.consume(said, said + 1)
            r.columns.remove((at, column))
        else:
            continue
        for i in links + [i for i in window if keys[i] in ("number", "count", "of")]:
            r.consume(i, i + 1)
        r.consume(start, end)
        found.having.append(spec)


def _bounds(r: Reading, found: Restriction, previous: list[dict]) -> None:
    earlier = [f["column"] for f in previous if f["column"] in r.schema.numeric]
    for start, end, bounds in comparisons(r):
        subjects = _subject(r, start, end)
        if not subjects and len(set(earlier)) == 1:  # "and below 15?" keeps the column of the last condition
            subjects = [(None, earlier[0])]
        if not subjects:
            continue  # left unexplained, so the question is not answered without it
        first = min([start, *(at for at, _ in subjects if at is not None and at < start)])
        negated = _negation(r, start)
        if negated is None and first < start:
            negated = _negation(r, first)  # "excluding Units over 30"
        if negated is not None:
            r.consume(negated, min(first, start) if negated < first else start)
        for at, column in subjects:
            for op, value in _left_out(found, bounds) if negated is not None else bounds:
                found.conditions.append(Condition(column, op, value, first, end, negated is not None))
            if at is not None:
                found.subjects.add(at)
        r.consume(start, end)


def _numbered_values(r: Reading, found: Restriction) -> None:
    """"For quality 5", "semester is 3": a whole-number code named with its value restricts the rows to it."""
    keys = [w.key for w in r.words]
    for at, column in list(r.columns):
        if column not in r.schema.numeric or at in found.subjects:
            continue
        end = _mention_end(r, at)
        linked = keys[end:end + 1] in (["is"], ["of"], ["="])
        number = end + linked
        if number >= len(keys) or r.used[number] or not re.fullmatch(r"-?\d+", keys[number]):
            continue
        if not linked and not (at and keys[at - 1] in ("for", "in", "of", "with", "where", "at", "is")):
            continue
        values = r.schema.df[column].dropna()
        # Only a column of few whole numbers is a code; "revenue of 500" in a wide measure stays unread.
        if not pd.api.types.is_integer_dtype(values) or not 0 < values.nunique() <= 100:
            continue
        negated = _negation(r, at)
        if negated is not None:
            r.consume(negated, at)
        found.conditions.append(Condition(column, "ne" if negated is not None else "eq", int(keys[number]),
                                          negated if negated is not None else at, number + 1, negated is not None))
        found.subjects.add(at)
        r.consume(end, number + 1)


# ---- date periods --------------------------------------------------------------------------------
def _period(keys: list[str], j: int) -> tuple[dict, int] | None:
    """A date, month, quarter or year written at word `j`: ({year, month, day, quarter}, next word)."""
    def year(k):
        return int(keys[k]) if keys[k:k + 1] and re.fullmatch(r"(?:19|20)\d\d", keys[k]) else None

    if j >= len(keys):
        return None
    if m := re.fullmatch(r"((?:19|20)\d\d)[-/](\d\d?)(?:[-/](\d\d?))?", keys[j]):
        return {"year": int(m[1]), "month": int(m[2]), **({"day": int(m[3])} if m[3] else {})}, j + 1
    quarter = re.fullmatch(r"q([1-4])", keys[j])
    if quarter or (keys[j] in _QUARTERS and keys[j + 1:j + 2] == ["quarter"]):
        number, k = (int(quarter[1]), j + 1) if quarter else (_QUARTERS[keys[j]], j + 2)
        k += keys[k:k + 1] in (["of"], ["in"])
        return {"quarter": number, "year": year(k)}, k + (year(k) is not None)
    if re.fullmatch(r"\d\d?(?:st|nd|rd|th)?", keys[j]) and keys[j + 1:j + 2] and keys[j + 1] in _MONTHS and year(j + 2):
        return {"year": year(j + 2), "month": _MONTHS[keys[j + 1]], "day": int(re.sub(r"\D", "", keys[j]))}, j + 3
    if keys[j] in _MONTHS:
        k = j + 1
        if keys[k:k + 1] and re.fullmatch(r"\d\d?(?:st|nd|rd|th)?", keys[k]) and year(k + 1):
            return {"year": year(k + 1), "month": _MONTHS[keys[j]], "day": int(re.sub(r"\D", "", keys[k]))}, k + 2
        k += keys[k:k + 1] == ["of"] and year(k + 1) is not None
        return {"month": _MONTHS[keys[j]], "year": year(k)}, k + (year(k) is not None)
    if year(j):
        return {"year": year(j), "bare": True}, j + 1
    return None


def _span(when: dict) -> tuple[pd.Timestamp, pd.Timestamp, str]:
    """[start, end) and a label. Half-open, so times within the last day are included."""
    year = when["year"]
    if "quarter" in when:
        start = pd.Timestamp(year, 3 * when["quarter"] - 2, 1)
        return start, start + pd.DateOffset(months=3), f"Q{when['quarter']} {year}"
    if "day" in when:
        start = pd.Timestamp(year, when["month"], when["day"])
        return start, start + pd.DateOffset(days=1), str(start.date())
    if "month" in when:
        start = pd.Timestamp(year, when["month"], 1)
        return start, start + pd.DateOffset(months=1), start.strftime("%B %Y")
    return pd.Timestamp(year, 1, 1), pd.Timestamp(year + 1, 1, 1), str(year)


def _date_column(r: Reading) -> tuple[int | None, str | None]:
    named = [(at, c) for at, c in sorted(r.columns) if c in r.schema.dates]
    if named:
        return named[0]
    return (None, r.schema.dates[0]) if len(r.schema.dates) == 1 else (None, None)


def _periods(r: Reading, found: Restriction, previous: list[dict]) -> None:
    if not r.schema.dates:
        return
    keys = [w.key for w in r.words]
    subject, column = _date_column(r)
    fallback = next((str(f["value"]) for f in previous if f["column"] in r.schema.dates), None)

    def add(start_word, end_word, low, high, label):
        if column is None:
            found.problem = f"Which date column do you mean: {', '.join(r.schema.dates[:4])}?"
            return
        dates = r.schema.df[column].dropna()
        zone = getattr(dates.dtype, "tz", None)  # a period is read in the column's own time zone
        bounds = [(op, bound.tz_localize(zone) if zone and bound.tzinfo is None else bound)
                  for op, bound in (("gte", low), ("lt", high)) if bound is not None]
        inside = pd.Series(True, index=dates.index)
        for op, bound in bounds:
            inside &= dates >= bound if op == "gte" else dates < bound
        negated = _negation(r, start_word)
        if negated is not None:  # "except March": before it or after it
            r.consume(negated, start_word)
            inside, bounds = ~inside, _left_out(found, bounds)
        for op, bound in bounds:
            found.conditions.append(Condition(column, op, str(bound.date()), start_word, end_word, negated is not None))
        if len(dates) and not inside.any():
            found.empty = f"No rows fall in {label}: {column} runs from {dates.min().date()} to {dates.max().date()}."
        if subject is not None and 0 <= start_word - _mention_end(r, subject) <= 2:  # "Order Date after March"
            found.subjects.add(subject)
        r.consume(start_word, end_word)

    i = 0
    while i < len(keys):
        if r.used[i]:
            i += 1
            continue
        # "last month" depends on today's date; the latest period in the file is offered instead.
        if keys[i] in ("last", "previous", "past", "this", "current", "latest"):
            count = int(keys[i + 1]) if keys[i + 1:i + 2] and keys[i + 1].isdigit() else 1
            j = i + 1 + (keys[i + 1:i + 2] == [str(count)])
            unit = keys[j].rstrip("s") if j < len(keys) else ""
            if unit in _UNITS and column is not None and r.schema.df[column].notna().any():
                latest = r.schema.df[column].max().to_period(_UNITS[unit])
                low, high = (latest - (count - 1)).start_time, (latest + 1).start_time
                label = (f"{low.date()} to {(high - pd.Timedelta(days=1)).date()}" if count > 1 or unit in ("day", "week")
                         else low.strftime("%B %Y") if unit == "month" else f"Q{latest.quarter} {latest.year}" if unit == "quarter"
                         else str(latest.year))
                found.assumed = (f"“{r.span(i, j + 1)}” depends on today's date. The latest {column} in the file is "
                                 f"{r.schema.df[column].max().date()}, so did you mean {label}?")
                add(i, j + 1, low, high, label)
                i = j + 1
                continue
        qualifier, start = None, i
        if keys[i] in ("in", "during", "for", "since", "after", "before", "until", "till", "through", "between", "from", "of", "and", "about", "now"):
            qualifier, j = keys[i], i + 1
            j += keys[j:j + 1] == ["the"]
            j += 2 if keys[j:j + 2] == ["month", "of"] else 0
        else:
            j = i
        read = _period(keys, j)
        if not read or any(r.used[j:read[1]]):
            i += 1
            continue
        when, end = read
        follows = fallback and re.fullmatch(r"(?:and |(?:how|what) about )+(?:19|20)\d\d\W*", r.low)  # "how about 2012"
        if when.get("bare") and not follows and qualifier not in ("in", "during", "for", "since", "after", "before", "until", "till",
                                                                 "through", "between", "from"):
            i += 1
            continue
        measured = any(c in r.schema.numeric and _mention_end(r, at) == start for at, c in r.columns)
        if when.get("bare") and qualifier in ("between", "from") and measured:
            i += 1  # "revenue between 2000 and 3000" is a range of values, not of years
            continue
        if keys[j] == "may" and when.get("year") is None and qualifier not in ("in", "since", "after", "before", "during", "until"):
            i += 1
            continue
        second = None
        if qualifier in ("between", "from") or keys[end:end + 1] in (["to"], ["through"], ["until"]):
            if keys[end:end + 1] and keys[end] in ("and", "to", "through", "until", "-") and (other := _period(keys, end + 1)):
                second, end = other
        for part in (second, when):  # a missing year follows the other end of a range, an earlier condition or the data
            if part is None or part.get("year") is not None:
                continue
            if second and second.get("year"):
                part["year"] = second["year"]
            elif fallback:
                part["year"] = int(fallback[:4])
            elif column is not None:
                dates = r.schema.df[column].dropna()
                years = sorted(dates[dates.dt.month == part.get("month", 3 * part.get("quarter", 1) - 2)].dt.year.unique()) \
                    or sorted(dates.dt.year.unique())
                if len(years) != 1:
                    found.problem = f"Which year do you mean? {column} covers {', '.join(map(str, years[:6]))}."
                    return
                part["year"] = int(years[0])
        if when.get("year") is None:
            i += 1
            continue
        try:
            low, high, label = _span(when)
            if second:
                _, high, last = _span(second)
                label = f"{label} to {last}"
        except ValueError:
            i += 1  # not a real date, such as month 13
            continue
        if qualifier == "after":
            low, high, label = high, None, f"after {label}"
        elif qualifier == "before":
            low, high, label = None, low, f"before {label}"
        elif qualifier in ("until", "till", "through") and not second:
            low, label = None, f"up to {label}"
        elif qualifier == "since" or (not second and keys[end:end + 1] in (["onwards"], ["onward"])):
            high, label = None, f"{label} onwards"
            end += keys[end:end + 1] in (["onwards"], ["onward"])
        add(start if qualifier else j, end, low, high, label)
        i = end


# ---- categories, yes/no attributes, names and identifiers ----------------------------------------
def _values(r: Reading, found: Restriction) -> None:
    negated: dict[int, int] = {}  # word position of a left-out value -> where its list started
    keys = [w.key for w in r.words]
    for at, column, value in sorted(r.values, key=lambda item: item[0]):
        start = _negation(r, at)
        if start is None:  # "excluding East and North", "neither North nor South"
            for back in (1, 2):
                if at - back in negated and (back == 1 or keys[at - 1] in ("and", "or", "nor", "&")) \
                        and any(i == at - back and c == column for i, c, _ in r.values):
                    start = negated[at - back]
        if start is not None:
            negated[at] = start
            r.consume(start, at)
            if at in r.guessed:  # an exclusion is never built on a guess: execution asks which label was meant
                typed, said = r.guessed[at]
                r.values[r.values.index((at, column, value))] = (at, column, typed)
                r.notes = [note for note in r.notes if note not in said]
                value = typed
        found.conditions.append(Condition(column, "ne" if start is not None else "eq", value,
                                          start if start is not None else at, _mention_end(r, at), start is not None))
        # "the East section", "Section East": that column word belongs to the condition; it is not a grouping.
        for position, name in r.columns:
            first = position if _mention_end(r, position) == at else at if _mention_end(r, at) == position else None
            if name == column and first is not None and (not first or keys[first - 1] not in ("by", "per", "each", "every", "across")):
                found.subjects.add(position)


def yes_no_labels(r: Reading, column: str) -> dict[bool, object] | None:
    """{True: label, False: label} for a column that answers yes or no."""
    if column not in r.schema.categories:
        return None
    labels = {str(v).strip().casefold(): v for v in r.schema.df[column].dropna().unique()[:3]}
    pair = next((p for p in _YES_NO if labels and set(labels) <= p), None)
    if not pair:
        return None
    return {truth: next((labels[k] for k in labels if (k in ("yes", "true", "y")) == truth),
                        {True: "Yes", False: "No"}[truth]) for truth in (True, False)}


def _attributes(r: Reading, found: Restriction) -> None:
    """"Reopened tickets", "who would recommend": naming a yes/no column asks for its yes rows."""
    keys = [w.key for w in r.words]
    for at, column in r.columns:
        labels = yes_no_labels(r, column)
        if not labels or any(c == column for _, c, _ in r.values) or at in found.subjects:
            continue
        end = _mention_end(r, at)
        before, after = keys[at - 1] if at else "", keys[end] if end < len(keys) else ""
        if before in ("by", "per", "each", "across", "of", "between", "and", "with"):
            continue
        start = _negation(r, at)
        if start is None and not (before in ("were", "was", "are", "been", "who", "that", "would", "did", "get", "got", "the", "only")
                                  or after in ROW_NOUNS | {"ones", "one"}):
            continue
        if start is not None:
            r.consume(start, at)
        found.conditions.append(Condition(column, "eq", labels[start is None], start if start is not None else at, end, start is not None))
        found.subjects.add(at)


def _identities(r: Reading, found: Restriction) -> None:
    for at, record in zip(r.record_positions, r.records):
        start = _negation(r, at)
        found.conditions.append(Condition(record["column"], "ne" if start is not None else "eq", record["value"], at, at + 1))
        if start is not None:
            r.consume(start, at)
    if r.entity:
        at = r.entity["at"]
        start = _negation(r, at)
        if start is not None:
            r.consume(start, at)
        found.conditions.append(Condition(r.entity["column"], "ne" if start is not None else "eq", r.entity["value"],
                                          at, at + len(r.entity.get("typed", "").split() or [""]), start is not None))


def _combine(r: Reading, found: Restriction) -> None:
    """Decide how the conditions are joined. "North or East" is one column; "North or above 70" is not."""
    keys = [w.key for w in r.words]
    ordered = sorted(found.conditions, key=lambda c: (c.start, c.end))
    split: list[tuple[Condition, Condition]] = []
    for k, key in enumerate(keys):
        if key == "either":
            r.consume(k, k + 1)
        if key not in ("or", "nor") or any(c.start <= k < c.end for c in ordered):
            continue
        left = [c for c in ordered if c.end <= k and k - c.end <= 3]
        right = [c for c in ordered if c.start > k and c.start - k <= 4]
        if not left or not right:
            continue
        a, b = max(left, key=lambda c: c.end), min(right, key=lambda c: c.start)
        r.consume(k, k + 1)
        if a.negated and b.negated or a.column == b.column and a.op == b.op == "eq":
            continue  # "not North or South" leaves both out; "North or East" is one list of values
        split.append((a, b))
    if found.outside and len(found.conditions) > found.outside:
        found.problem = "A left-out range cannot be combined with other conditions in one analysis."
    if not split:
        return
    joined = {id(c) for pair in split for c in pair}
    # Several values of one column count as one alternative: "East or West, or above 500".
    columns = {c.column for pair in split for c in pair if c.op == "eq"}
    others = [c for c in ordered if id(c) not in joined and not (c.op == "eq" and c.column in columns)]
    if others:
        found.problem = "This mixes “and” with “or”, which a single analysis cannot express."
    found.any_of = True


def restrict(r: Reading, *, previous: list[dict] | None = None, thresholds: bool = False, identities: bool = True) -> Restriction:
    """Read every restriction in the question and consume its words.

    `previous` supplies the column or year a follow-up leaves unsaid. Thresholds on groups are only
    accepted by callers that apply them; for everyone else they are a problem, never a row filter.
    A caller that treats the named record as its target passes `identities=False`.
    """
    found = Restriction()
    previous = previous or []
    _thresholds(r, found)
    if found.having and not thresholds:
        found.problem = "A threshold on group totals needs a grouped analysis."
    _missingness(r, found)
    _periods(r, found, previous)
    _bounds(r, found, previous)
    _numbered_values(r, found)
    r.late_names()
    _attributes(r, found)
    _values(r, found)
    if identities:
        _identities(r, found)
    _combine(r, found)
    r.restriction = found
    return found
