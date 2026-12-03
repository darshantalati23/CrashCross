"""Resolve descriptive labels against the complete selected table."""

from collections import Counter
from difflib import SequenceMatcher
import re

import pandas as pd

from .util import clean

TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def normalized(series: pd.Series) -> pd.Series:
    return series.astype("string").str.normalize("NFKC").str.casefold().str.replace(r"\s+", " ", regex=True).str.strip()


def tokens(value: str) -> tuple[str, ...]:
    return tuple(TOKEN.findall(value))


def _ordered(query: tuple[str, ...], label: tuple[str, ...], initials: bool = False) -> bool:
    remaining = iter(label)
    return all(any(part == word or (initials and len(part) == 1 and word.startswith(part))
                   for word in remaining) for part in query)


def match_entity(series: pd.Series, value: str, *, strict: bool = False) -> tuple[pd.Series, dict]:
    labels = normalized(series)
    target = normalized(pd.Series([value])).iloc[0]
    exact = labels.eq(target).fillna(False)

    def result(hits: pd.Series, method: str, suggestions: list | None = None) -> tuple[pd.Series, dict]:
        candidates = series[hits].drop_duplicates().head(4).tolist() if suggestions is None else suggestions
        distinct = labels[hits].nunique()
        status = "ambiguous" if distinct > 1 else "matched" if distinct else "suggestions" if candidates else "unmatched"
        return hits, clean({"status": status, "method": method, "matched_rows": int(hits.sum()), "candidates": candidates})

    if exact.any() or strict or not target:
        return result(exact, "exact")
    query = tokens(target)
    if not query:
        return result(exact, "none")
    vocabulary = {label: tokens(label) for label in labels.dropna().unique()}
    joined = " " + " ".join(query) + " "
    stages = [
        ("contiguous_tokens", lambda parts: joined in (" " + " ".join(parts) + " ")),
        ("ordered_tokens", lambda parts: len(query) >= 2 and _ordered(query, parts)),
        ("initials", lambda parts: len(query) >= 2 and any(len(q) > 1 for q in query) and _ordered(query, parts, True)),
        ("reordered_tokens", lambda parts: len(query) >= 2 and Counter(query) <= Counter(parts)),
    ]
    for method, accepts in stages:
        matches = [label for label, parts in vocabulary.items() if accepts(parts)]
        if matches:
            return result(labels.isin(matches), method)

    # ponytail: bound approximate matching over distinct labels. A skipped fuzzy scan is disclosed.
    if len(vocabulary) > 10_000:
        return result(exact, "fuzzy_skipped")
    if not all(token.isalpha() for token in query) or len(target) < 5:
        return result(exact, "none")
    # An accidental held key can inflate an otherwise exact name, e.g. "marianaaa".
    spelling = re.sub(r"([^\W\d_])\1{2,}", r"\1", " ".join(query))
    scored = []
    for label, parts in vocabulary.items():
        if not parts or any(not part.isalpha() for part in parts):
            continue
        forms = {" ".join(parts)}
        if len(query) == 1:
            forms.update(parts)
        if len(query) == 2 and len(parts) >= 2:
            forms.add(f"{parts[0]} {parts[-1]}")
        score = max((SequenceMatcher(None, spelling, form).ratio()
                     for form in forms if abs(len(spelling) - len(form)) <= 3), default=0)
        if score >= 0.82:
            scored.append((score, label))
    scored.sort(key=lambda item: (-item[0], item[1]))
    if scored:
        score, winner = scored[0]
        runner_up = scored[1][0] if len(scored) > 1 else 0
        hits = labels.eq(winner).fillna(False)
        if len(spelling) >= 5 and score >= 0.90 and score - runner_up >= 0.08 and hits.sum() == 1:
            return result(hits, "fuzzy_corrected")
    best = [label for _, label in scored[:4]]
    candidates = [series[labels.eq(label).fillna(False)].iloc[0] for label in best]
    return result(exact, "fuzzy", candidates)
