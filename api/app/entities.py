"""Resolve typed names, values and column names against what an uploaded table actually contains.

One engine serves row search, global and chart filters, chat plans and clarification replies, so
a spelling means the same thing everywhere. Stages run from most to least trustworthy: exact, same
words (ignoring case, accents and punctuation), words in order, initials, words in any order, then
approximate spelling. An approximate match is only ever applied when one label is clearly ahead and
the difference looks like a typing slip (a missing, extra, doubled or swapped letter) that leaves
every word's first letter alone: "early" is not a slip for "yearly". A changed letter ("Patil" for
"Patel") may be a different real person, so it is only suggested.

A slip looks the same as another real word ("county" and "country"), so where the match decides
which rows are analysed it is applied only when the rest of the label confirms it ("Vishsh Shah").
A lone corrected word is offered for confirmation. A row search, which only shows what it found,
passes `discovering=True` and may show the single likely label, saying so.

Words containing digits carry identity ("Section 2", "21CS013"): they must be typed exactly and
are never corrected, although the longer descriptive words beside them may be. A sign or decimal
point belongs to its number ("-5", "0.5"), and short words beside a number are usually units, so
they are never respelled ("mg" is not "mcg").
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

import numpy as np
import pandas as pd

from .util import clean

TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
# The words of a label, keeping a signed or decimal number whole: "0.5 mg" holds no "5".
_LABEL_TOKEN = re.compile(r"(?<![\w.])-\d+(?:\.\d+)*|\d+(?:\.\d+)+|[^\W_]+")
_DIGITS = re.compile(r"-?\d+(?:\.\d+)*")
_ROMAN = frozenset("ii iii iv vi vii viii ix xi xii".split())  # numbers written in letters
_ACCENTS = re.compile(r"[̀-ͯ]")  # Latin diacritics only; other scripts keep their marks
_APOSTROPHE = re.compile(r"(?<=\w)['’](?=\w)")
MAX_FUZZY_LABELS = 10_000
SUGGEST = 0.80       # weakest score still worth offering as a suggestion
APPLY_NAME = 0.90    # score needed to correct a person-like name without asking
APPLY_CATEGORY = 0.80  # short category lists ("Nroth" -> "North") leave little room for confusion
MARGIN = 0.08        # lead over the next candidate needed to correct without asking
MIN_FUZZY_LETTERS = 4  # shorter input resembles too many labels by chance
MAX_FUZZY_TEXT = 80    # longer input is not a label; comparing it letter by letter would hold a worker for seconds
FREE_TEXT_WORDS = 8    # typical labels longer than this are descriptions: searched for words, never respelled
MAX_CANDIDATES = 8


def normalized(series: pd.Series) -> pd.Series:
    return series.astype("string").str.normalize("NFKC").str.casefold().str.replace(r"\s+", " ", regex=True).str.strip()


def fold(text: str) -> str:
    """Casefold and drop Latin accents and in-word apostrophes: "José D'Souza" -> "jose dsouza"."""
    plain = _ACCENTS.sub("", unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", str(text))))
    return unicodedata.normalize("NFC", _APOSTROPHE.sub("", plain)).casefold()


def tokens(value: str) -> tuple[str, ...]:
    return tuple(TOKEN.findall(fold(value)))


def label_tokens(value: str) -> tuple[str, ...]:
    text = fold(value)  # the signed-number pattern is slower, so it is used only where it can matter
    return tuple((_LABEL_TOKEN if "." in text or "-" in text else TOKEN).findall(text))


def ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _squeeze(word: str) -> str:
    return re.sub(r"(.)\1+", r"\1", word)


def is_slip(typed: str, word: str) -> bool:
    """True when the two differ only by a doubled, missing or extra letter, or one swapped pair."""
    if typed == word or _squeeze(typed) == _squeeze(word):
        return True
    short, long = sorted((typed, word), key=len)
    if len(long) - len(short) == 1:
        return any(long[:i] + long[i + 1:] == short for i in range(len(long)))
    if len(typed) != len(word):
        return False
    differ = [i for i, (a, b) in enumerate(zip(typed, word)) if a != b]
    return len(differ) == 2 and differ[1] == differ[0] + 1 and typed[differ[0]:differ[1] + 1] == word[differ[0]:differ[1] + 1][::-1]


def _numbers(words) -> list[str]:
    return _DIGITS.findall(" ".join(words))


def _letters(words) -> str:
    return " ".join(w for w in words if w.isalpha())


def _in_order(query: tuple, label: tuple, initials: bool = False) -> bool:
    """Every typed word appears in the label, in order. A single *letter* may stand for a word that
    starts with it; a single digit never does, or "Section 2" would mean "Section 25"."""
    remaining = iter(label)
    return all(any(part == word or (initials and len(part) == 1 and part.isalpha() and word.startswith(part))
                   for word in remaining) for part in query)


def _phrase(query: tuple, label: tuple) -> bool:
    return f" {' '.join(query)} " in f" {' '.join(label)} "


_STAGES = (
    ("contiguous_tokens", _phrase),
    # Spacing and punctuation may differ, but digits may not regroup ("Unit 12 3" is not "Unit 1 23").
    ("compact", lambda q, label: "".join(q) == "".join(label) and _numbers(q) == _numbers(label)),
    ("ordered_tokens", lambda q, label: len(q) >= 2 and _in_order(q, label)),
    # Beside a number a single letter is a unit or a code, not somebody's initial.
    ("initials", lambda q, label: len(q) >= 2 and any(len(w) > 1 for w in q) and not _numbers(q) and _in_order(q, label, True)),
    ("reordered_tokens", lambda q, label: len(q) >= 2 and Counter(q) <= Counter(label)),
)


def _similar_words(query: tuple, words: set[str]) -> dict[str, dict[str, float]]:
    """For each typed word, the label words that resemble it. Computed once per distinct word."""
    similar: dict[str, dict[str, float]] = {}
    for typed in query:
        found = similar[typed] = {}
        matcher = SequenceMatcher(None, "", typed, autojunk=False)
        for word in words:
            if abs(len(word) - len(typed)) > 3:
                continue
            matcher.set_seq1(word)
            if matcher.real_quick_ratio() >= 0.6 and matcher.quick_ratio() >= 0.6:
                score = ratio(typed, word)
                if score >= 0.6:
                    found[word] = score
    return similar


def _align(query: tuple, label: tuple, similar: dict) -> tuple[float, bool, bool] | None:
    """Pair every typed word with its own label word. Returns (score, only typing slips, whether
    another word typed exactly confirms which label is meant)."""
    free, chosen, slips, confirmed = list(label), [], True, False
    numbered = bool(_numbers(query))
    for typed in query:
        # Numbers and codes must be exactly right, and so must a short word beside a number.
        exact_only = not typed.isalpha() or typed in _ROMAN or numbered and len(typed) < MIN_FUZZY_LETTERS
        initial = len(typed) == 1 and not exact_only
        if exact_only:
            scores = [float(word == typed) for word in free]
        elif initial:
            scores = [0.99 if word.startswith(typed) else 0 for word in free]
        else:
            scores = [1.0 if word == typed else 0 if numbered and len(word) < MIN_FUZZY_LETTERS
                      else similar[typed].get(word, 0) for word in free]
        if not scores or max(scores) == 0:
            return None
        word = free.pop(scores.index(max(scores)))
        chosen.append(typed if initial else word)
        slips = slips and (initial or word == typed or word[0] == typed[0] and is_slip(typed, word))
        confirmed = confirmed or not initial and word == typed and (len(typed) >= 3 or not typed.isalpha())
    # Only the letters are scored: matching digits must not lend confidence to a doubtful word.
    return ratio(_letters(query), _letters(chosen)), slips, confirmed


def resolution(query: str, status: str, method: str, matched_rows: int, candidates: list, labels: int = 0) -> dict:
    """How a typed value was read; the same structure whatever searched for it.

    `status` is matched, ambiguous, suggestions or unmatched; `value` names the single label an
    entity match settled on; `labels` counts the distinct labels when more matched than are listed.
    """
    found = {"query": query, "status": status, "method": method, "matched_rows": matched_rows, "candidates": candidates}
    if labels == 1 and candidates:
        found["value"] = candidates[0]
    elif labels > len(candidates):
        found["labels"] = labels
    return clean(found)


def _is_free_text(vocabulary: dict) -> bool:
    lengths = sorted(len(words) for words in list(vocabulary.values())[:200])
    return bool(lengths) and lengths[len(lengths) // 2] > FREE_TEXT_WORDS


def match_entity(series: pd.Series, value: str, *, apply_at: float = APPLY_NAME,
                 discovering: bool = False) -> tuple[pd.Series, dict]:
    """Rows of `series` meant by `value`, plus how they were found. `discovering` lets a single
    corrected word stand without confirmation; leave it off wherever rows are analysed or changed.

    Only distinct values are normalised, so cost grows with the vocabulary rather than the rows.
    """
    codes, uniques = pd.factorize(series)
    distinct = normalized(pd.Series(uniques, dtype=object)).to_numpy(dtype=object, na_value="")
    labels = pd.Series(np.append(distinct, "")[codes], index=series.index)  # code -1 (missing) maps to ""
    target = normalized(pd.Series([value])).iloc[0]

    def result(matches: set, method: str, suggestions: list | None = None) -> tuple[pd.Series, dict]:
        hits = labels.isin(matches)
        shown = labels[hits]
        first = ~shown.duplicated()  # one original spelling for each distinct label
        found = int(first.sum())
        candidates = series[hits][first].head(MAX_CANDIDATES).tolist() if suggestions is None else suggestions
        status = "ambiguous" if found > 1 else "matched" if found else "suggestions" if candidates else "unmatched"
        return hits, resolution(value, status, method, int(hits.sum()), candidates, found)

    if not target or target in set(distinct):
        return result({target} if target else set(), "exact")
    query = label_tokens(target)
    if not query:
        return result(set(), "none")
    vocabulary = {label: label_tokens(label) for label in dict.fromkeys(distinct) if label}
    free_text = _is_free_text(vocabulary)
    stages = (("text_phrase", _phrase), ("text_words", lambda q, label: set(q) <= set(label))) if free_text else _STAGES
    for method, accepts in stages:
        matches = {label for label, words in vocabulary.items() if accepts(query, words)}
        if matches:
            return result(matches, method)
    if free_text:
        return result(set(), "none")

    if len(vocabulary) > MAX_FUZZY_LABELS:
        return result(set(), "fuzzy_skipped")  # bounded work; the caller discloses this
    if len(target) > MAX_FUZZY_TEXT or len(_letters(query).replace(" ", "")) < MIN_FUZZY_LETTERS:
        return result(set(), "none")
    # A held-down key inflates an otherwise correct word ("marianaaa"). "III" is not a held-down key.
    held = lambda word: len(short := re.sub(r"(.)\1{2,}", r"\1", word)) >= 3 and short or word
    query = tuple(held(word) if word.isalpha() else word for word in query)
    words = {word for parts in vocabulary.values() for word in parts if word.isalpha()}
    similar = _similar_words(tuple(word for word in query if word.isalpha()), words)
    scored = []
    for label, parts in vocabulary.items():
        aligned = _align(query, parts, similar)
        if aligned and aligned[0] >= SUGGEST:
            scored.append((*aligned, label))
    scored.sort(key=lambda item: (-item[0], item[3]))
    if not scored:
        return result(set(), "none")
    score, slips, confirmed, winner = scored[0]
    if slips and score >= apply_at and (confirmed or discovering) and (len(scored) == 1 or score - scored[1][0] >= MARGIN):
        return result({winner}, "fuzzy_corrected")
    closest = [item[3] for item in scored[:MAX_CANDIDATES]]
    mask = labels.isin(closest)
    spelled = pd.DataFrame({"label": labels[mask].to_numpy(), "original": series[mask].to_numpy()}).drop_duplicates("label")
    original = dict(zip(spelled["label"], spelled["original"]))
    return result(set(), "fuzzy", [original[label] for label in closest])


def suggest(series: pd.Series, value: str, *, prefix: bool = False) -> list:
    """Labels that a literal search which found nothing probably meant. Offered, never applied.

    For "contains" these are the entity matches. For "starts with", a misspelled prefix is compared
    with the beginning of each label, so a suggestion still starts the way the search did.
    """
    typed = " ".join(fold(value).split())
    if len(typed) > MAX_FUZZY_TEXT:
        return []
    if not prefix:
        found = match_entity(series, value)[1]
        return [] if found["method"].startswith("text_") else found["candidates"]
    uniques = pd.factorize(series)[1]
    if (sum(c.isalpha() for c in typed) < MIN_FUZZY_LETTERS or len(uniques) > MAX_FUZZY_LABELS
            or _is_free_text({value: label_tokens(value) for value in uniques[:200]})):
        return []
    matcher = SequenceMatcher(None, "", typed, autojunk=False)
    scored = []
    for original in uniques:
        label = " ".join(fold(original).split())
        best = 0.0
        for size in (len(typed) - 1, len(typed), len(typed) + 1):
            if _DIGITS.findall(label[:size]) != _DIGITS.findall(typed):
                continue
            matcher.set_seq1(label[:size])
            if matcher.quick_ratio() >= SUGGEST:
                best = max(best, matcher.ratio())
        if best >= SUGGEST:
            scored.append((best, str(original)))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [original for _, original in scored[:MAX_CANDIDATES]]


def match_column(text: str, columns: list[str]) -> tuple[str | None, bool]:
    """The column meant by `text`, and whether its spelling had to be corrected.

    Case, accents, punctuation, spacing and plurals are ignored. A word of a column name is
    accepted when only one column contains it. Spelling slips are corrected when one column is
    clearly intended; otherwise nothing is returned and the caller should ask.
    """
    exact = [c for c in columns if " ".join(str(c).casefold().split()) == " ".join(str(text).casefold().split())]
    if len(exact) == 1:
        return exact[0], False
    query = tokens(text)
    if not query:
        return None, False
    parsed = {c: tokens(c) for c in columns}
    singular = lambda words: "".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words)
    for test in (lambda words: words == query, lambda words: "".join(words) == "".join(query),
                 lambda words: singular(words) == singular(query),
                 lambda words: len(query) < len(words) and f" {' '.join(query)} " in f" {' '.join(words)} "):
        found = [c for c, words in parsed.items() if words and test(words)]
        if found:
            return (found[0], False) if len(found) == 1 else (None, False)
    typed = " ".join(query)
    if len("".join(query)) < 4 or any(ch.isdigit() for ch in typed):
        return None, False
    scored = sorted(((ratio(typed, " ".join(words)), c) for c, words in parsed.items() if len(words) == len(query)),
                    key=lambda item: -item[0])
    if not scored or scored[0][0] < 0.8:
        return None, False
    score, best = scored[0]
    clear = len(scored) == 1 or score - scored[1][0] >= 0.05
    plausible = score >= 0.85 or all(is_slip(a, b) for a, b in zip(query, parsed[best]))
    starts = all(a[0] == b[0] for a, b in zip(query, parsed[best]))  # "early" never reads as a "yearly" column
    return (best, True) if clear and plausible and starts else (None, False)
