"""Resolve typed names, values and column names against what an uploaded table actually contains.

Stages run from most to least trustworthy: exact, same words (ignoring case, accents and
punctuation), words in order, initials, words in any order, then approximate spelling. An
approximate match is applied automatically only when one label is clearly ahead and the
difference looks like a typing slip (a missing, extra, doubled or swapped letter). A changed
letter ("Patil" for "Patel") may be a different real person, so it is only suggested.
Anything containing digits, such as an identifier, is never matched approximately.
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
_ACCENTS = re.compile(r"[̀-ͯ]")  # Latin diacritics only; other scripts keep their marks
_APOSTROPHE = re.compile(r"(?<=\w)['’](?=\w)")
MAX_FUZZY_LABELS = 10_000
SUGGEST = 0.80       # weakest score still worth offering as a suggestion
APPLY_NAME = 0.90    # score needed to correct a person-like name without asking
APPLY_CATEGORY = 0.80  # short category lists ("Nroth" -> "North") leave little room for confusion
MARGIN = 0.08        # lead over the next candidate needed to correct without asking


def normalized(series: pd.Series) -> pd.Series:
    return series.astype("string").str.normalize("NFKC").str.casefold().str.replace(r"\s+", " ", regex=True).str.strip()


def fold(text: str) -> str:
    """Casefold and drop Latin accents and in-word apostrophes: "José D'Souza" -> "jose dsouza"."""
    plain = _ACCENTS.sub("", unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", str(text))))
    return unicodedata.normalize("NFC", _APOSTROPHE.sub("", plain)).casefold()


def tokens(value: str) -> tuple[str, ...]:
    return tuple(TOKEN.findall(fold(value)))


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


def _in_order(query: tuple, label: tuple, initials: bool = False) -> bool:
    remaining = iter(label)
    return all(any(part == word or (initials and len(part) == 1 and word.startswith(part))
                   for word in remaining) for part in query)


_STAGES = (
    ("contiguous_tokens", lambda q, label: f" {' '.join(q)} " in f" {' '.join(label)} "),
    ("compact", lambda q, label: "".join(q) == "".join(label)),
    ("ordered_tokens", lambda q, label: len(q) >= 2 and _in_order(q, label)),
    ("initials", lambda q, label: len(q) >= 2 and any(len(w) > 1 for w in q) and _in_order(q, label, True)),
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


def _align(query: tuple, label: tuple, similar: dict) -> tuple[float, bool] | None:
    """Pair every typed word with its own label word. Returns (score, only typing slips)."""
    free, chosen, slips = list(label), [], True
    for typed in query:
        scores = [(0.99 if word.startswith(typed) else 0) if len(typed) == 1
                  else 1.0 if word == typed else similar[typed].get(word, 0) for word in free]
        if not scores or max(scores) == 0:
            return None
        word = free.pop(scores.index(max(scores)))
        chosen.append(typed if len(typed) == 1 else word)
        slips = slips and (len(typed) == 1 or is_slip(typed, word))
    return ratio(" ".join(query), " ".join(chosen)), slips


def match_entity(series: pd.Series, value: str, *, apply_at: float = APPLY_NAME) -> tuple[pd.Series, dict]:
    """Rows of `series` meant by `value`, plus how they were found.

    Only distinct values are normalised, so cost grows with the vocabulary rather than the rows.
    """
    codes, uniques = pd.factorize(series)
    distinct = normalized(pd.Series(uniques, dtype=object)).to_numpy(dtype=object, na_value="")
    labels = pd.Series(np.append(distinct, "")[codes], index=series.index)  # code -1 (missing) maps to ""
    target = normalized(pd.Series([value])).iloc[0]

    def result(matches: set, method: str, suggestions: list | None = None) -> tuple[pd.Series, dict]:
        hits = labels.isin(matches)
        candidates = series[hits].drop_duplicates().head(4).tolist() if suggestions is None else suggestions
        found = labels[hits].nunique()
        status = "ambiguous" if found > 1 else "matched" if found else "suggestions" if candidates else "unmatched"
        return hits, clean({"status": status, "method": method, "matched_rows": int(hits.sum()), "candidates": candidates})

    if not target or target in set(distinct):
        return result({target} if target else set(), "exact")
    query = tokens(target)
    if not query:
        return result(set(), "none")
    vocabulary = {label: tokens(label) for label in dict.fromkeys(distinct) if label}
    for method, accepts in _STAGES:
        matches = {label for label, words in vocabulary.items() if accepts(query, words)}
        if matches:
            return result(matches, method)

    if len(vocabulary) > MAX_FUZZY_LABELS:
        return result(set(), "fuzzy_skipped")  # bounded work; the caller discloses this
    if not all(word.isalpha() for word in query) or len("".join(query)) < 4:
        return result(set(), "none")
    # A held-down key inflates an otherwise correct word ("marianaaa").
    query = tuple(re.sub(r"(.)\1{2,}", r"\1", word) for word in query)
    words = {word for parts in vocabulary.values() for word in parts if word.isalpha()}
    similar = _similar_words(query, words)
    scored = []
    for label, parts in vocabulary.items():
        aligned = _align(query, parts, similar)
        if aligned and aligned[0] >= SUGGEST:
            scored.append((aligned[0], aligned[1], label))
    scored.sort(key=lambda item: (-item[0], item[2]))
    if not scored:
        return result(set(), "none")
    score, slips, winner = scored[0]
    if slips and score >= apply_at and (len(scored) == 1 or score - scored[1][0] >= MARGIN):
        return result({winner}, "fuzzy_corrected")
    closest = [label for _, _, label in scored[:4]]
    mask = labels.isin(closest)
    spelled = pd.DataFrame({"label": labels[mask].to_numpy(), "original": series[mask].to_numpy()}).drop_duplicates("label")
    original = dict(zip(spelled["label"], spelled["original"]))
    return result(set(), "fuzzy", [original[label] for label in closest])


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
    return (best, True) if clear and plausible else (None, False)
