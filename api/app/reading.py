"""Read a question against one dataset: which columns, category values, names and numbers it mentions.

Nothing here decides what to compute. `intent.py` combines the slots found here, and only trusts
its own answer when every meaningful word of the question has been accounted for.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from .profile import ADDITIVE_NAMES
from .entities import APPLY_CATEGORY, APPLY_NAME, fold, is_slip, match_column, match_entity, normalized, tokens

# Words that carry no analytical content on their own. Anything outside this list and the
# slots below stays "unexplained" and sends the question to the AI planner instead.
FILLER = set("""
a about again all also am an and any appropriate are around as at be been being both but by can chart charts could
data dataset did do does done each entire entry entries every file few figure for from get give given graph graphs
had has have he her here him his how i in into is it its itself just let like list look made make many me more
much my need now of off on only or other our out over overall per please plot plots record records report result results
row rows same see she should show shown so some table tell than that the their them then there these they this those
to too up upload uploaded us use used using value values very via was we were what which who whom whose will with
within would you your student students person people item items order orders customer customers entry observation
observations respondent respondents employee employees class classmates peers peer rest others cohort everyone everybody
relative compared compare comparing comparison versus vs against according terms term perform performs performed
performing performance doing stand stands standing fare fares score scores scored scoring marks mark grade grades got
get obtain obtained earn earns earned sold bought place placed contributed statistics statistic feel which appropriate
well good bad strong weak improve improvement where area areas rank ranks ranked ranking position percentile
find search display print view present detail details information info summary
transaction transactions sale sales response responses sample samples case cases ones everything take takes taken took spent
across among amongst ever recorded reading readings measurement measurements observed take taking consider keep
bring brings brought
actually anybody anyone somebody someone else came come comes whats hows whos showing shows strongly closely
""".split())

AGGREGATES = {
    "average": "mean", "avg": "mean", "mean": "mean", "median": "median", "sum": "sum", "total": "sum", "combined": "sum",
    "altogether": "sum",  # "how much did each section bring in altogether" is a total, never an average
    "minimum": "min", "min": "min", "smallest": "min", "lowest": "min", "maximum": "max", "max": "max", "largest": "max",
    "highest": "max", "greatest": "max", "std": "std", "stdev": "std", "deviation": "std",
}
# Words that steer the choice of analysis. They never need further explanation.
KEYWORDS = set(AGGREGATES) | set("""
standard count counts number valid distinct unique different missing blank null empty incomplete complete include
including top bottom best worst most least first last above below under greater less fewer between exactly equal least
higher lower coloured colored
histogram bar pie donut doughnut line trend trends scatter box boxplot violin ecdf cumulative heatmap distribution
distributions correlation correlations correlated correlate relationship relationships related association associations
associated factor factors outlier outliers anomaly anomalies unusual overview summarize summarise describe description
missingness columns column shape graphically visualise visualize visualisation visualization draw create generate
monthly weekly daily yearly quarterly annually month week day year quarter time changed change changes changing
bin bins interval intervals band bands bucket buckets range ranges width wide point points unit stacked stack grouped
group percent percentage percentages proportion fraction share trendline regression fit sorted sort ascending descending order colour color
title titled label labelled quartile instead split splits breakdown broken numeric categorical category
insight insights interesting findings finding explore analyse analyze analysis key important pattern patterns
distinguish distinguishes differ differs difference differences
""".split())
# Capitalised words that start a sentence or command rather than a name.
NOT_NAMES = FILLER | KEYWORDS | {"yes", "no", "ok", "okay", "email", "send", "predict", "forecast", "why", "write", "delete",
                                 "remove", "update", "merge", "explain", "run"}

_WORD = re.compile(r"[^\s,;:?!()\[\]\"“”=<>]+|>=|<=|[=<>]")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?%?")
_GENDER = (("m", "male"), ("male", "male"), ("f", "female"), ("female", "female"))
_SYNONYMS = {"male": "male", "males": "male", "men": "male", "boys": "male", "boy": "male",
             "female": "female", "females": "female", "women": "female", "girls": "female", "girl": "female"}
PERSON = re.compile(r"(?<![a-z])(name|student|employee|patient|person|member|author|player)s?(?![a-z])", re.I)
# Short words that change a question's logic. They only name a column or value when written out in full or beside it.
_LOGIC = {"no", "not", "yes"}
_COMPARISON_SYMBOLS = {"=", "<", ">", "<=", ">="}
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_UNEQUAL = re.compile(r"\s*(?:!=|<>|≠)\s*")


@dataclass
class Word:
    text: str   # as typed, without trailing punctuation or possessive
    key: str    # folded form used for matching
    start: int
    end: int


def split(text: str) -> list[Word]:
    words = []
    for match in _WORD.finditer(text):
        raw = match.group()
        if not re.fullmatch(r"[^\W\d_]\.", raw):   # "V." is an initial; other trailing full stops go
            raw = raw.rstrip(".'’") or raw
        raw = re.sub(r"['’](?:s|d|ll|m|re|ve)$", "", raw)   # "What's" and "I'd" read as "What" and "I"
        words.append(Word(raw, fold(raw).rstrip("."), match.start(), match.start() + len(raw)))
    return words


def plurals(column: str) -> tuple[str, ...]:
    """How a question may name the whole column: "regions", "classes", "cities"."""
    name = fold(column)
    return (name + "s", name + "es", *([name[:-1] + "ies"] if name.endswith("y") else []))


class Schema:
    """Column roles and the category values of one dataset."""

    def __init__(self, df: pd.DataFrame, ov: dict):
        self.df, self.ov = df, ov
        info = ov.get("column_info", [])
        self.columns = [c["name"] for c in info]
        kinds = ov.get("kinds", {})
        self.numeric = list(kinds.get("numeric", []))
        self.dates = list(kinds.get("datetime", []))
        self.identifiers = list(kinds.get("identifier", []))
        self.categories = [c["name"] for c in info if c["kind"] in ("categorical", "boolean") and c.get("unique", 0) <= 50]
        self.names = [c["name"] for c in info if c["kind"] in ("categorical", "text")
                      and (c.get("role") == "entity" or PERSON.search(c["name"]) or c.get("unique", 0) > 50)]
        # Wording documented with the dataset (public catalogue entries only): nouns that mean its rows and phrases that
        # name a measure. See api/app/public_data/catalogue.json. Uploaded files have none, so nothing is assumed for them.
        self.language: dict = ov.get("language") or {}
        self._values: dict | None = None
        self.found: dict = {}  # name searches already done; see Reading.find_name

    def additive(self, column: str) -> bool:
        """Whether a period's figure for this measure is a total: by its name, or because the dataset documents it so."""
        return bool(ADDITIVE_NAMES.search(column)) or column in (self.language.get("totals") or ())

    @property
    def values(self) -> dict[str, list[tuple[str, object]]]:
        """Folded category value -> [(column, original value)]. Built on first use."""
        if self._values is None:
            self._values = {}
            for column in self.categories:
                if column in self.names and PERSON.search(column):
                    continue
                distinct = self.df[column].dropna().unique()[:60]
                folded = [" ".join(tokens(str(v))) for v in distinct]
                gender = {f for f in folded} <= {key for key, _ in _GENDER}
                for value, key in zip(distinct, folded):
                    self._values.setdefault(key, []).append((column, value))
                    if gender and key in dict(_GENDER):
                        self._values.setdefault(dict(_GENDER)[key], []).append((column, value))
        return self._values


class Reading:
    """The slots found in a question. Each word is consumed at most once."""

    def __init__(self, text: str, schema: Schema):
        # "!=" and "<>" are negations; split into words they would otherwise read as "=" or "above".
        self.text, self.schema = _UNEQUAL.sub(" not = ", _THOUSANDS.sub("", text.strip())), schema
        self.words = split(self.text)
        self.used = [False] * len(self.words)
        self.columns: list[tuple[int, str]] = []
        self.values: list[tuple[int, str, object]] = []
        self.spans: dict[int, int] = {}     # where a column or value mention starts -> the word after it
        self.entity: dict | None = None     # {"column", "value", "status", "at"}
        self.records: list[dict] = []       # exact identifier filters
        self.record_positions: list[int] = []
        self.restriction = None             # set by conditions.restrict
        self.notes: list[str] = []
        self.guessed: dict[int, tuple[str, list[str]]] = {}  # value read approximately: typed text and its notes
        self.uncertain: list[tuple[str, str, str]] = []  # (column, typed text, likely label) awaiting confirmation
        self.low = " ".join(w.key for w in self.words)
        self._row_nouns()
        self._documented_wording()
        self._columns(multiword=True)
        self._identifiers()
        self._names(strict=True)
        self._columns(multiword=False)
        self._aggregate_words()
        self._category_values()
        self._documented_rows()

    def copy(self) -> "Reading":
        """An independent set of consumption marks over the same words and schema."""
        clone = object.__new__(Reading)
        clone.__dict__ = {**self.__dict__, "used": list(self.used), "columns": list(self.columns), "values": list(self.values),
                          "spans": dict(self.spans), "records": list(self.records),
                          "record_positions": list(self.record_positions), "notes": list(self.notes),
                          "entity": dict(self.entity) if self.entity else None}
        return clone

    # ---- helpers ------------------------------------------------------------------------------
    def has(self, *keys: str) -> bool:
        return any(w.key in keys for w in self.words)

    def search(self, pattern: str) -> re.Match | None:
        return re.search(pattern, self.low)

    def span(self, i: int, j: int) -> str:
        return self.text[self.words[i].start:self.words[j - 1].end]

    def consume(self, i: int, j: int) -> None:
        self.used[i:j] = [True] * (j - i)

    def consume_words(self, *texts: str) -> None:
        for i, word in enumerate(self.words):
            if not self.used[i] and word.key in texts:
                self.used[i] = True

    def column_list(self, kind: list[str] | None = None) -> list[str]:
        found = [c for _, c in sorted(self.columns) if kind is None or c in kind]
        return list(dict.fromkeys(found))

    def leftover(self) -> list[str]:
        """Words nothing has explained."""
        return [w.text for i, w in enumerate(self.words)
                if not self.used[i] and w.key and w.key not in FILLER and w.key not in KEYWORDS
                and w.text not in ("=", "<", ">", "<=", ">=", "-", "–", "&", "%", "vs.")]

    # ---- slot finding -------------------------------------------------------------------------
    def _documented_wording(self) -> None:
        """Phrases the dataset's documentation gives for a measure, such as "bicycle rentals" for the daily total.

        A phrase directly after another column's own word ("casual rentals") is that column's noun, not the documented
        measure, so the phrase is only consumed there. Longer phrases are tried first.
        """
        phrases = sorted(((p.split(), column) for column, names in (self.schema.language.get("measures") or {}).items()
                          if column in self.schema.columns for p in names), key=lambda item: -len(item[0]))
        for words, column in phrases:
            n = len(words)
            for i in range(len(self.words) - n + 1):
                if any(self.used[i:i + n]) or [w.key for w in self.words[i:i + n]] != words:
                    continue
                qualifier = self.words[i - 1].key if i else ""
                if any(qualifier in tokens(other) for other in self.schema.columns if other != column):
                    self.consume(i, i + n)  # "casual rentals" names the casual column, which is read on its own
                    continue
                self.columns.append((i, column))
                self.spans[i] = i + n
                self.consume(i, i + n)

    def _documented_rows(self) -> None:
        """Nouns the dataset's documentation uses for its rows ("penguins"), once nothing else has claimed them."""
        nouns = set(self.schema.language.get("rows") or ())
        for i, word in enumerate(self.words):
            if not self.used[i] and word.key in nouns:
                self.used[i] = True

    def _row_nouns(self) -> None:
        """In a file with an "Order ID" column, "orders" means the rows, not the column of identifiers."""
        heads = {tokens(c)[0] + "s" for c in self.schema.identifiers
                 if len(tokens(c)) > 1 and tokens(c)[-1] in ("id", "no", "number", "code")}
        for i, word in enumerate(self.words):
            if word.key in heads:
                self.used[i] = True

    def _columns(self, *, multiword: bool) -> None:
        columns = self.schema.columns
        sizes = range(min(5, len(self.words)), 1, -1) if multiword else (1,)
        for n in sizes:
            for i in range(len(self.words) - n + 1):
                part = self.words[i:i + n]
                if any(self.used[i:i + n]) or re.search(r"[,;:?!]", self.span(i, i + n)):
                    continue
                if n == 1 and self._starts_value(i):
                    continue  # "Section 2" is one label, even though "Section" is also the column
                keys = [w.key for w in part]
                column, corrected = match_column(self.span(i, i + n), columns)
                # "customers" or "cities" names the whole column of labels, just in the plural.
                labelled = self.schema.categories + self.schema.names
                whole = next((c for c in labelled if keys[0] in plurals(c)), None) if n == 1 else None
                if not column and whole:
                    column, corrected = whole, False
                if not column:
                    continue
                # Tokenised column matching ignores punctuation. Keep operators adjacent to a
                # heading available to the condition reader ("Total > 28").
                if _COMPARISON_SYMBOLS.intersection(keys) and fold(self.span(i, i + n)) != fold(column):
                    continue
                typed, named = tokens(self.span(i, i + n)), tokens(column)
                plural = column == whole
                exact = typed == named or plural
                if not exact:
                    # Partial names and corrected spellings must not swallow ordinary words,
                    # and "named" is a verb form rather than a slip for a "Name" column. Words
                    # typed correctly ("unit" in "Unit Prise") do not count against a correction.
                    slips = [k for k, word in zip(keys, typed) if word not in named] if len(typed) == n else keys
                    if corrected and (any(len(k) < 4 or k in FILLER | KEYWORDS for k in slips)
                                      or (n == 1 and keys[0] in (fold(column) + "d", fold(column) + "ed"))):
                        continue
                    if n == 1 and keys[0] in FILLER | KEYWORDS | _LOGIC and keys[0] not in ("marks", "mark", "student"):
                        continue
                    # "Wines with alcohol above 13" names rows, not the "diluted wines" column that holds the word.
                    follows = self.words[i + 1].key if n == 1 and i + 1 < len(self.words) else ""
                    if follows in ("with", "that", "who", "whose", "having", "split") and len(named) > 1 and keys[0].endswith("s"):
                        self.consume(i, i + 1)
                        continue
                    if n > 1 and all(k in FILLER | KEYWORDS for k in keys):
                        continue
                elif n == 1 and keys[0] in ("a", "i", "in", "of", "the", "is", "or", "by"):
                    continue
                if n == 1 and keys[0] in ("higher", "lower") and self._compares(i):
                    continue
                self.columns.append((i, column))
                self.spans[i] = i + n
                self.consume(i, i + n)
                if corrected:
                    self.notes.append(f'Read "{self.span(i, i + n)}" as the column "{column}".')

    def _starts_value(self, i: int) -> bool:
        """Whether a category label of two or three words begins here."""
        return any(i + n <= len(self.words) and " ".join(t for w in self.words[i:i + n] for t in tokens(w.text)) in self.schema.values
                   for n in (3, 2))

    def _aggregate_words(self) -> None:
        """In "total Quiz" the first word asks for a sum, even when a column is also called Total."""
        for at, column in list(self.columns):
            if self.words[at].key not in ("total", "sum", "average", "mean") or column.casefold() != self.words[at].key:
                continue
            if any(i == at + 1 and c in self.schema.numeric for i, c in self.columns) \
                    and not self.text[self.words[at].end:self.words[at + 1].start].strip():
                self.columns.remove((at, column))
                self.used[at] = False

    def _identifiers(self) -> None:
        """Tokens containing digits that name a record, compared exactly and never corrected."""
        if not self.schema.identifiers:
            return
        known = None
        for i, word in enumerate(self.words):
            if self.used[i] or not re.search(r"\d", word.key) or (_NUMBER.fullmatch(word.key) and len(word.key) < 5):
                continue
            named = next((c for at, c in self.columns if c in self.schema.identifiers and at >= i - 2 and at < i), None)
            if known is None:
                known = {c: set(normalized(self.schema.df[c].astype("string").dropna())) for c in self.schema.identifiers[:4]}
            column = named or next((c for c, values in known.items() if word.key in values), None)
            if not column and not _NUMBER.fullmatch(word.key) and re.search(r"[a-z]", word.key):
                shape = re.sub(r"\d", "9", word.key)
                column = next((c for c, values in known.items() if any(re.sub(r"\d", "9", v) == shape for v in list(values)[:50])), None)
            if column:
                self.records.append({"column": column, "op": "eq", "value": word.text})
                self.record_positions.append(i)
                self.consume(i, i + 1)

    def _name_spans(self, strict: bool) -> list[tuple[int, int]]:
        """Runs of words that could be a person's or item's name, longest first."""
        def capital(i):
            w = self.words[i]
            return w.text[:1].isupper() and (w.key not in NOT_NAMES or re.fullmatch(r"[^\W\d_]\.", w.text)
                                             or (len(w.text) == 1 and w.text not in ("A", "I")))
        tests = [capital] if strict else [capital, lambda i: self.words[i].key not in FILLER and self.words[i].key not in KEYWORDS]
        spans = []
        for test in tests:
            i = 0
            while i < len(self.words):
                j = i
                while j < len(self.words) and not self.used[j] and test(j) and not re.search(r"\d", self.words[j].key):
                    j += 1
                if j > i:
                    # "Maya Student" style runs keep a generic capitalised word only inside a name.
                    spans.append((i, j))
                i = max(j, i + 1)
        return sorted(dict.fromkeys(spans), key=lambda s: s[0] - s[1])

    def _names(self, *, strict: bool) -> None:
        """Resolve a name. The strict pass runs early and only accepts word-for-word matches."""
        if self.entity or not self.schema.names:
            return
        for i, j in self._name_spans(strict):
            if any(self.used[i:j]) or (strict and j - i < 2):
                continue
            found = self.find_name(self.span(i, j))
            if not found or (strict and found["method"].startswith("fuzzy")):
                continue
            self.entity = {**found, "at": i, "typed": self.span(i, j)}
            self.consume(i, j)
            return

    def find_name(self, phrase: str, columns: list[str] | None = None) -> dict | None:
        """The best record name for a phrase. Remembered: one question tries the same phrase many times."""
        wanted = tuple((columns or self.schema.names)[:4])
        if (phrase, wanted) not in self.schema.found:
            self.schema.found[phrase, wanted] = self._match_name(phrase, wanted)
        return self.schema.found[phrase, wanted]

    def _match_name(self, phrase: str, columns: tuple[str, ...]) -> dict | None:
        order = {"matched": 0, "ambiguous": 1, "suggestions": 2}
        best = None
        for column in columns:
            if column not in self.schema.df:
                continue
            _, found = match_entity(self.schema.df[column], phrase, apply_at=APPLY_NAME)
            if found["status"] in order and (best is None or order[found["status"]] < order[best["status"]]):
                best = {"column": column, "status": found["status"], "method": found["method"],
                        "candidates": found["candidates"], "value": phrase}
        return best

    def late_names(self) -> None:
        """Looser pass (single words, spelling slips) once the question is known to be about a record."""
        self._names(strict=False)

    def _compares(self, at: int) -> bool:
        """"Higher or lower", "higher than": a comparison, not a column called "higher". Never after "by"."""
        keys = [w.key for w in self.words]
        before, after = keys[max(at - 2, 0):at], keys[at + 1:at + 3]
        if before[-1:] == ["by"]:
            return False
        pair = ("higher", "lower")
        return after[:1] == ["than"] or after[:1] == ["or"] and after[1:] != [] and after[1] in pair \
            or before[-1:] == ["or"] and len(before) == 2 and before[0] in pair

    def _category_values(self) -> None:
        values = self.schema.values
        if not values:
            return
        for n in (3, 2, 1):
            for i in range(len(self.words) - n + 1):
                if any(self.used[i:i + n]):
                    continue
                if any(w.key in _COMPARISON_SYMBOLS for w in self.words[i:i + n]):
                    continue
                key = " ".join(t for w in self.words[i:i + n] for t in tokens(w.text))
                near = {c for at, c in self.columns if i - 3 <= at <= i + n + 1}
                hit = values.get(key) or values.get(_SYNONYMS.get(key, "")) or (key.endswith("s") and values.get(key[:-1])) or None
                if hit and (len(key) == 1 or key in FILLER | KEYWORDS | _LOGIC):
                    # "A" or "No" is only a value when its column is named next to it.
                    hit = [h for h in hit if h[0] in near] or None
                    if not hit and len(key) == 1 and self.words[i].text.isupper() and key not in ("a", "i"):
                        hit = values.get(key)
                guessed = None
                if not hit and n <= 2 and len(key) >= 4 and not any(w in FILLER | KEYWORDS for w in key.split()):
                    said = len(self.notes)
                    hit, confident = self._misspelled_value(key, self.span(i, i + n))
                    guessed = hit and confident and (self.span(i, i + n), self.notes[said:])
                if not hit:
                    continue
                column, value = next((h for h in hit if h[0] in near), hit[0])
                if guessed:
                    self.guessed[i] = guessed
                self.values.append((i, column, value))
                self.spans[i] = i + n
                self.consume(i, i + n)

    def unknown_value(self) -> tuple[str, Word] | None:
        """A code written after a category column that the column does not contain ("Section Z").

        Words such as "A" are otherwise filler, so without this check the condition would be
        dropped and the whole table summarised instead.
        """
        for at, column in self.columns:
            k = at + 1
            if column in self.schema.categories and k < len(self.words) and not self.used[k]                     and re.fullmatch(r"[A-Z0-9]{1,3}", self.words[k].text):
                return column, self.words[k]
        return None

    def _misspelled_value(self, key: str, typed: str) -> tuple[list | None, bool]:
        """Category values a misspelt word could mean, and whether the correction is certain enough to
        apply. An uncertain one keeps the typed text, so that running the plan asks which label was meant."""
        found, doubtful = [], []
        for column in self.schema.categories:
            if column not in self.schema.df or (column in self.schema.names and PERSON.search(column)):
                continue
            distinct = pd.Series(self.schema.df[column].dropna().unique(), dtype=object)
            if len(distinct) > 50:
                continue
            _, result = match_entity(distinct, key, apply_at=APPLY_CATEGORY)
            if result["status"] == "matched" and (result["method"] == "fuzzy_corrected" or result["method"] == "contiguous_tokens"):
                value = result["candidates"][0]
                found.append((column, value))
                self.notes.append(f'Matched “{key}” to the {column} value “{value}”.')
            elif result["status"] == "suggestions" and len(result["candidates"]) == 1:
                doubtful.append((column, typed))
                self.uncertain.append((column, typed, str(result["candidates"][0])))
        return (found, True) if found else (doubtful or None, False)

    def fix_keywords(self) -> None:
        """Read misspelt summary words ("mena", "avrage") as the statistic they intend."""
        for i, word in enumerate(self.words):
            if self.used[i] or len(word.key) < 4 or word.key in FILLER | KEYWORDS:
                continue
            for term in ("average", "median", "mean", "maximum", "minimum"):
                if is_slip(word.key, term):
                    word.key = term
                    self.low = " ".join(w.key for w in self.words)
                    break
