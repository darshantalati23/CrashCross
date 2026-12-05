"""Does an AI interpretation say what the evidence says?

A number that merely occurs somewhere in the results is not enough. It must belong to the group,
column and statistic the sentence attaches it to, a percentage must be a percentage, and words such
as "highest", "higher than", "above" or "negative" must be true of the rows named. The check is
deliberately strict: the computed findings are shown either way, so a withheld interpretation costs
little. It reads digits, the number words two to twelve and the comparisons listed below; it is a
filter on common mistakes, not a proof that every sentence is right.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

NUMBER = re.compile(r"(?<![A-Za-z_\d.])-?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?")
_FORBIDDEN = (
    (re.compile(r"\b(?:because|due to|caus(?:e|es|ed|ing|al)|leads? to|led to|results? in|therefore|proves?|"
                r"(?:will|would) (?:improve|increase|decrease|reduce))\b", re.I), "it claimed a cause or an effect"),
    # Test results are stated by the computed findings, not rephrased.
    (re.compile(r"significan|statistically", re.I), "it made a claim about statistical significance"),
    (re.compile(r"\b(?:twice|thrice|double[ds]?|triple[ds]?|half|halve[ds]?|"
                r"(?:\d+(?:\.\d+)?|two|three|four|five|ten)(?:[- ]?fold| times (?:as|more|less|higher|lower|larger|greater|the)))\b",
                re.I), "it derived a figure that was not computed"),
)
_NUMBER_WORDS = {word: str(n) for n, word in enumerate("two three four five six seven eight nine ten eleven twelve".split(), 2)}
# Spelled-out counts are checked too, except references back to part of a list ("the first two").
_SPELLED = re.compile(rf"(?<!first )(?<!last )(?<!other )(?<!top )(?<!-)\b(?:{'|'.join(_NUMBER_WORDS)})\b", re.I)

# Sentences are split into segments (one comparison each) and segments into clauses (one subject each).
_SENTENCE = re.compile(r"(?<=[.!?])(?<!vs\.)\s+")
_SEGMENT = re.compile(r";\s+|,\s+|\s+(?:while|whereas|but)\s+", re.I)
_CLAUSE = re.compile(r"\s+(?:and|versus|vs\.?|compared (?:with|to)|than|against)\s+", re.I)
_BETWEEN = re.compile(r"\bbetween\b(?!\s+groups\b)(?:(?![;]|[.,]\s).){0,60}?\band\b", re.I)  # "between A and B" is one subject
_JOINED = re.compile(r"(?<=·) and (?=·)", re.I)  # so is "A and B" when both are labels

_MORE = re.compile(r"\b(?:higher|greater|larger|bigger|more(?! than \d)|above|exceed(?:s|ed|ing)?|ahead of)\b", re.I)
_LESS = re.compile(r"\b(?:lower|smaller|less(?! than \d)|fewer(?! than \d)|below|behind|trail(?:s|ed|ing)?)\b", re.I)
_RANKED = re.compile(r"(?<!at )\b(?:(second|third|2nd|3rd)[ -])?(highest|largest|biggest|greatest|most|top(?! \d)|"
                     r"lowest|smallest|least|fewest|bottom(?! \d))\b", re.I)
_LOW_WORDS = ("lowest", "smallest", "least", "fewest", "bottom")
# A ranking or comparison of how many rows there are, rather than of the computed result.
_COUNTING = re.compile(r"\b(?:most|fewest|more|fewer|highest|lowest|largest|smallest)\s+(?:number of\s+)?(?:records?|rows|entries|count)\b"
                       r"|\b(?:most|least)\s+(?:frequent|common)\b", re.I)
_SCOPE = re.compile(r"(?:\b(?:among|across|out of|all|overall)\b[^\d]{0,20}|\d\s+of\s+(?:all\s+|the\s+)?)$", re.I)
_SPANNING = re.compile(r"\bfrom\b.*\bto\b|\bbetween\b|\brang(?:e|es|ed|ing)\b", re.I)  # speaks of several groups at once
_RANGE = re.compile(r"\brang(?:e|es|ed|ing)\b|\bspread\b", re.I)

# Words that name a statistic, and the statistic each evidence field holds.
_STAT_WORDS = {"mean": {"mean"}, "average": {"mean"}, "averages": {"mean"}, "averaged": {"mean"}, "averaging": {"mean"},
               "median": {"median"}, "total": {"sum", "count"}, "totals": {"sum", "count"}, "totalled": {"sum", "count"},
               "sum": {"sum"}, "count": {"count"}, "minimum": {"min"}, "maximum": {"max"}, "percentile": {"percentile"},
               "rank": {"rank"}, "ranked": {"rank"}, "deviation": {"std"}, "quartile": {"quartile"}, "difference": {"difference"},
               "correlation": {"correlation"}, "skew": {"skew"}}
_FIELD_STATS = {field: stat for stat, fields in {
    "mean": "mean reference_mean", "median": "median reference_median", "std": "std reference_std", "min": "min reference_min",
    "max": "max reference_max", "quartile": "q1 q3 reference_q1 reference_q3", "percentile": "percentile", "rank": "rank",
    "difference": "difference_from_mean", "correlation": "r", "effect": "epsilon_squared",
    "skew": "skew", "value": "target",
    "count": "count n rows valid reference_n rows_matched rows_searched cohort_rows rows_without_entity missing unique zeros "
             "iqr_outliers distinct_values shown groups tested_values columns_compared values_in_bands outside_range bands "
             "groups_meeting groups_total equal rank_population metric_missing results_shown results_total",
}.items() for field in fields.split()}
_METHOD_STATS = {"mean": "mean", "median": "median", "sum": "sum", "min": "min", "max": "max", "std": "std",
                 "count_rows": "count", "count_valid": "count", "count_distinct": "count", "count_missing": "count"}
_PERCENT_FIELDS = {"percent", "percent_of_total", "missing_percent"}
_GROUP_FIELDS = re.compile(r"group(?:_\d)?|value|band")      # row fields naming a group of rows
_COLUMN_FIELDS = re.compile(r"a|b|variable|column|metric")   # row fields naming a column
# Typographic characters providers like to substitute, which must not hide a label or a minus sign.
_PLAIN = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2212": "-", "\u00a0": " ", "\u202f": " ", "\u2009": " "})


@dataclass(frozen=True)
class Cell:
    """One number from the evidence and what it is a number of."""
    value: float
    field: str
    groups: frozenset[str] = frozenset()
    columns: frozenset[str] = frozenset()   # what was measured
    stats: frozenset[str] = frozenset()
    pair: bool = False                      # a figure relating two columns, which must both fit


def _listed(value) -> list[str]:
    return [str(v) for v in (value if isinstance(value, list) else [value]) if v not in (None, "", "rows")]


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _pattern(label: str) -> str:
    """A label as a whole word. A band may be written with either kind of closing bracket."""
    body = re.escape(label)
    if label[:1] in "[(" and label[-1:] in "])":
        body = r"[\[(]" + re.escape(label[1:-1]) + r"[\])]"
    return rf"(?<!\w){body}(?!\w)"


def _names_group(field: str, row: dict) -> bool:
    """Whether a row field names the group of rows its figures are about."""
    if not _GROUP_FIELDS.fullmatch(field):
        return False
    return field != "value" or isinstance(row[field], (str, bool)) or "count" in row  # a counted value is a label


class Evidence:
    """The evidence as cells, plus every label that can be named in prose."""

    def __init__(self, items: list[dict]):
        self.items = items
        self.cells: list[Cell] = []
        self.groups: dict[str, str] = {}    # lower-cased label -> label as written
        self.columns: dict[str, str] = {}
        self.splits: set[str] = set()       # grouping columns, which any figure of a grouped result may mention
        for item in items:
            self._read(item)

    def _label(self, store: dict, text: str) -> str:
        store[text.casefold()] = text
        return text.casefold()

    def _read(self, item: dict) -> None:
        facts, rows = item.get("facts") or {}, item.get("rows") or []
        metrics = [m.strip().partition(" ") for m in str(facts.get("metrics", "")).split(", ") if m.strip()]
        self.splits |= {self._label(self.columns, c) for c in _listed(facts.get("group_by"))}
        shared = frozenset(self._label(self.columns, c) for key in ("column", "target", "measure") for c in _listed(facts.get(key)))
        loose = {**{k: v for k, v in item.items() if k not in ("facts", "rows")}, **facts, "results_shown": len(rows)}
        for field, value in loose.items():
            if _is_number(value):
                self._add(value, field, frozenset(), shared, facts)
        for row in rows:
            labelled = {f for f, v in row.items() if v is not None and _names_group(f, row)}
            groups = {self._label(self.groups, str(row[f])) for f in labelled}
            columns = {self._label(self.columns, v) for f, v in row.items()
                       if _COLUMN_FIELDS.fullmatch(f) and isinstance(v, str) and v not in _METHOD_STATS}
            for label in groups:  # figures that are part of a label, such as a band's edges or a year
                for digits in NUMBER.findall(self.groups[label]):
                    self.cells.append(Cell(float(digits.replace(",", "")), "label", frozenset([label]), stats=frozenset(["label"])))
            for field, value in row.items():
                if _is_number(value) and field not in labelled:
                    measured, metric = set(), re.fullmatch(r"(?:value|valid|percent_of_total)(?:_(\d))?", field)
                    if metric and metrics:
                        index = min(int(metric[1] or 1), len(metrics)) - 1
                        if metrics[index][2]:
                            measured.add(self._label(self.columns, metrics[index][2]))
                    self._add(value, field, frozenset(groups), frozenset(columns | measured | shared), facts, row,
                              pair="a" in row or "variable" in row)

    def _add(self, value, field: str, groups: frozenset, columns: frozenset, facts: dict, row: dict | None = None,
             pair: bool = False) -> None:
        stat = _FIELD_STATS.get(field)
        if field.startswith("valid"):
            stat = "count"
        elif field in ("part", "whole"):
            stat = "count" if facts.get("measure") == "rows" else "sum"
        elif match := re.fullmatch(r"value(?:_(\d))?", field):
            methods = [m.split(" ")[0] for m in str(facts.get("metrics", "")).split(", ") if m]
            method = (row or {}).get("metric")  # an ungrouped aggregate names its method on the row
            if method not in _METHOD_STATS:
                index = int(match[1] or 1) - 1
                method = methods[index] if index < len(methods) else None
            stat = _METHOD_STATS.get(method)
        self.cells.append(Cell(float(value), field, groups, columns, frozenset([stat]) if stat else frozenset(), pair))

    def named(self, text: str, store: dict) -> list[str]:
        """Labels mentioned in the text, in order of appearance. Very short labels must match case."""
        found = []
        for key, label in store.items():
            flags = 0 if len(key) <= 2 else re.I
            if match := re.search(_pattern(label), text, flags):
                found.append((match.start(), key))
        return [key for _, key in sorted(found)]

    def masked(self, text: str) -> str:
        """The text with every label blanked, so words and digits inside names are not read as claims."""
        labels = [x for x in (*self.groups.values(), *self.columns.values()) if not NUMBER.fullmatch(x)]  # numbers stay checked
        for label in sorted(labels, key=len, reverse=True):
            flags = 0 if len(label) <= 2 else re.I
            text = re.sub(_pattern(label), lambda m: "·" * len(m[0]), text, flags=flags)
        return text


def _spans(pattern: re.Pattern, masked: str, start: int = 0, end: int | None = None) -> list[tuple[int, int]]:
    end = len(masked) if end is None else end
    cuts = [start]
    for match in pattern.finditer(masked, start, end):
        cuts += [match.start(), match.end()]
    cuts.append(end)
    return list(zip(cuts[::2], cuts[1::2]))


def _stats_near(clause: str, start: int, end: int) -> set[str]:
    """The statistic words belonging to one number: just before it (back to the previous number) or just after,
    without crossing punctuation or, going forward, the next label."""
    before = re.findall(r"[a-z]+", re.split(r"[\d:;()]", clause[:start])[-1].lower())[-4:]
    after = re.findall(r"[a-z]+", re.split(r"[\d:;,()·]", clause[end:])[0].lower())[:2]
    words = before + after
    return {stat for word in words for stat in _STAT_WORDS.get(word, ()) if not (word.startswith("total") and "percentile" in words)}


def _number_problem(match: re.Match, clause: str, groups: set, columns: set, evidence: Evidence, borrowed: bool) -> str | None:
    """Why one quoted number cannot be what the clause says it is. `borrowed` means the clause itself and
    the ones before it name no group, so a figure about all rows is as likely as one about a group."""
    quoted = match[0].rstrip(",")
    mantissa, _, exponent = quoted.replace(",", "").lower().partition("e")
    value = float(quoted.replace(",", ""))
    decimals = len(mantissa.partition(".")[2])
    slack = 0.5000001 * 10.0 ** (int(exponent or 0) - decimals)  # half the last digit written
    if not (decimals or exponent) and abs(value) < 10:
        slack = 1e-9  # "a correlation of 1" is not a rounding of 0.57
    cells = [c for c in evidence.cells if abs(abs(c.value) - abs(value)) <= slack and (value >= 0 or c.value < 0)]
    if not cells:
        return f"it quoted a number ({quoted}) that is not in the computed results"
    if re.match(r"\s*(?:%|percent\b|per cent\b)", clause[match.end():]):
        cells = [c for c in cells if c.field in _PERCENT_FIELDS]
        if not cells:
            return f"it presented {quoted} as a percentage, which the results do not"
    if groups:  # figures about a group must be that group's, unless introduced as the wider scope
        wider = borrowed or bool(_SCOPE.search(clause[:match.start()]))
        cells = [c for c in cells if c.groups & groups or not c.groups and (wider or c.field == "results_shown")]
    if measured := columns - evidence.splits:
        cells = [c for c in cells if not c.columns or (measured <= c.columns if c.pair else measured & c.columns)]
    if not cells:
        return f"it attached {quoted} to a group or column it does not belong to"
    if wanted := _stats_near(clause, match.start(), match.end()):
        cells = [c for c in cells if not c.stats or c.stats & wanted]
        if not cells:
            return f"it described {quoted} as a different statistic from the one computed"
    return None


def _row_labels(row: dict) -> set[str]:
    return {str(v).casefold() for k, v in row.items() if v is not None and _names_group(k, row)}


def _measure(row: dict, counting: bool) -> float | None:
    """The figure a ranking claim is about: the row's count if the sentence counts, else its result."""
    fields = ("n", "valid", "valid_1", "count") if counting else ()
    for field in (*fields, "value", "value_1", "percent", "count", "median", "mean"):
        if _is_number(row.get(field)):
            return float(row[field])
    return None


def _ranking_problem(clause: str, groups: list[str], evidence: Evidence) -> str | None:
    """"East had the highest total": true of at least one result listing East."""
    claims = [(m[1], m[2].lower()) for m in _RANKED.finditer(clause)]
    if len(groups) != 1 or not claims or len({word in _LOW_WORDS for _, word in claims}) != 1:
        return None
    ordinal, word = claims[0]
    low, position = word in _LOW_WORDS, {"second": 2, "2nd": 2, "third": 3, "3rd": 3}.get((ordinal or "").lower(), 1)
    counting, verdicts = bool(_COUNTING.search(clause)), []
    for item in evidence.items:
        rows = [r for r in item.get("rows") or [] if _measure(r, counting) is not None]
        if re.search(r"\bnon-?zero\b", clause, re.I):
            rows = [r for r in rows if _measure(r, counting) != 0]
        mine = [r for r in rows if groups[0] in _row_labels(r)]
        if not mine:
            continue
        if item.get("partial") and item.get("order") != ("ascending" if low else "descending"):
            verdicts.append(False)  # the other end of the ranking was not sent
            continue
        values = sorted((_measure(r, counting) for r in rows), reverse=not low)
        verdicts.append(position <= len(values) and _measure(mine[0], counting) == values[position - 1])
    if verdicts and not any(verdicts):
        return f"it ranked a group as {word} when the results do not"
    return None


def _comparison_problem(segment: str, masked: str, groups: list[str], columns: list[str], evidence: Evidence) -> str | None:
    """"East is higher than West" and "above the average", checked against the rows they are about."""
    more, less = bool(_MORE.search(masked)), bool(_LESS.search(masked))
    if more == less:
        return None
    wrong = f"it said one figure was {'higher' if more else 'lower'} than another when it is not"
    if len(groups) == 2:
        divider = re.search(r"\bthan\b", masked, re.I) or (_MORE if more else _LESS).search(masked)
        first, second = (segment.casefold().find(g) for g in groups)
        if not first < divider.start() < second:  # "East was higher than West", not "East and West were above 50"
            return None
        counting, verdicts = bool(_COUNTING.search(segment)), []
        for item in evidence.items:
            pair = [next((_measure(r, counting) for r in item.get("rows") or [] if g in _row_labels(r)), None) for g in groups]
            if None not in pair:
                verdicts.append(pair[0] > pair[1] if more else pair[0] < pair[1])
        return wrong if verdicts and not any(verdicts) else None
    if not re.search(r"\b(?:mean|average|median)\b", masked, re.I):
        return None
    if not columns and re.search(r"\b(?:measurements|metrics|columns|scores)\b", masked, re.I):
        return None  # a count of measurements, which the number check covers
    reference = "reference_median" if re.search(r"\bmedian\b", masked, re.I) else "reference_mean"
    for item in evidence.items:
        rows = [r for r in item.get("rows") or [] if _is_number(r.get("target")) and _is_number(r.get(reference))]
        about = [r for r in rows if str(r.get("metric", "")).casefold() in columns] or rows
        if any(not (r["target"] > r[reference] if more else r["target"] < r[reference]) for r in about):
            return wrong
    return None


def effect_size(epsilon_squared: float) -> str:
    """The word for an ε² effect, used by the computed findings and checked in an interpretation."""
    return "large" if epsilon_squared >= .26 else "moderate" if epsilon_squared >= .08 else "small"


def _effect_problem(masked: str, evidence: Evidence) -> str | None:
    said = re.search(r"\b(large|moderate|medium|small)\s+effect", masked, re.I)
    sizes = [item["facts"]["epsilon_squared"] for item in evidence.items if _is_number((item.get("facts") or {}).get("epsilon_squared"))]
    if said and sizes and said[1].lower().replace("medium", "moderate") not in map(effect_size, sizes):
        return f"it called an effect {said[1].lower()} when it is not"
    return None


def _association_problem(masked: str, columns: list[str], evidence: Evidence) -> str | None:
    """The sign and strength words used for a correlation or association."""
    sign = re.search(r"\b(positive|negative)(?:ly)?\b", masked, re.I)
    strength = re.search(r"\b(strong|moderate|weak)(?:ly)?\b", masked, re.I)
    extreme = re.search(r"\b(strongest|weakest)\b", masked, re.I)
    if not (sign or strength or extreme):
        return None
    pairs = [(r, {str(v).casefold() for v in (r.get("a"), r.get("b"), r.get("variable"), (item.get("facts") or {}).get("target")) if v})
             for item in evidence.items for r in item.get("rows") or [] if "r" in r or "strength" in r]
    named = set(columns) - evidence.splits
    fitting = [r for r, pair in pairs if named <= pair]
    about = fitting or [r for r, _ in pairs]
    if extreme and len(named) > 0 and len(fitting) == 1 and _is_extreme(fitting[0], extreme[1].lower(), evidence) is False:
        return f"it called an association the {extreme[1].lower()} when it is not"
    if sign and (signed := [r for r in about if _is_number(r.get("r"))]):
        if not any((r["r"] < 0) == (sign[1].lower() == "negative") for r in signed):
            return f"it called an association {sign[1].lower()} when it is not"
    if strength and about:
        said = strength[1].lower()
        fits = lambda r: (r["strength"] == said if r.get("strength") else
                          not (said == "strong" and abs(r["r"]) < .4 or said == "weak" and abs(r["r"]) >= .7))
        if all(r.get("strength") or _is_number(r.get("r")) for r in about) and not any(map(fits, about)):
            return f"it called an association {said} when it is not"
    return None


def _is_extreme(row: dict, word: str, evidence: Evidence) -> bool | None:
    """Whether one association really is the strongest (or weakest) of its result; None if that cannot be told."""
    for item in evidence.items:
        rows = [r for r in item.get("rows") or [] if r.get("built_in") != "yes"]
        if row not in rows or item.get("partial") and word == "weakest":
            continue
        if all(_is_number(r.get("r")) for r in rows):
            rows = sorted(rows, key=lambda r: -abs(r["r"]))
        return rows.index(row) == (0 if word == "strongest" else len(rows) - 1)  # associations arrive strongest first
    return None


def _sentence_problem(sentence: str, evidence: Evidence) -> str | None:
    masked = evidence.masked(sentence)
    masked = _JOINED.sub("  &  ", _BETWEEN.sub(lambda m: re.sub(r"(?i)\band\b", " & ", m[0]), masked))
    whole = {store: evidence.named(sentence, getattr(evidence, store)) for store in ("groups", "columns")}
    earlier = {"groups": [], "columns": []}  # a clause without its own subject continues the previous one
    for start, end in _spans(_SEGMENT, masked):
        segment, blank = sentence[start:end], masked[start:end]
        columns = evidence.named(segment, evidence.columns) or earlier["columns"]
        found = (_comparison_problem(segment, blank, evidence.named(segment, evidence.groups), columns, evidence)
                 or _association_problem(blank, columns, evidence) or _effect_problem(blank, evidence))
        if found:
            return found
        for low, high in _spans(_CLAUSE, masked, start, end):
            clause, blank = sentence[low:high], masked[low:high]
            here = {store: evidence.named(clause, getattr(evidence, store)) for store in ("groups", "columns")}
            if found := _ranking_problem(blank, here["groups"], evidence):
                return found
            about = {store: set(here[store] or earlier[store] or whole[store]) for store in here}
            if not here["groups"] and _SPANNING.search(blank):
                about["groups"] = set()
            borrowed = not (here["groups"] or earlier["groups"])
            earlier = {store: here[store] or earlier[store] for store in here}
            digits = _SPELLED.sub(lambda m: _NUMBER_WORDS[m[0].lower()], blank)
            for match in NUMBER.finditer(digits):
                if found := _number_problem(match, digits, about["groups"], about["columns"], evidence, borrowed):
                    return found
    return None


def problem_with(text: str, evidence_json: str) -> str | None:
    """Why an interpretation of this evidence must be withheld, or None."""
    evidence = Evidence(json.loads(evidence_json))
    text = re.sub(r"(?<!\S)\u2013(?=\d)", "-", text.translate(_PLAIN))  # a dash used as a minus sign
    plain = re.sub(r"ITEM_\d+", "", evidence.masked(text))
    for pattern, reason in _FORBIDDEN:
        if pattern.search(plain):
            return reason
    if _RANGE.search(plain) and any(item.get("partial") for item in evidence.items):
        return "it described a range over results of which only some were sent"
    return next(filter(None, (_sentence_problem(s, evidence) for s in _SENTENCE.split(text))), None)
