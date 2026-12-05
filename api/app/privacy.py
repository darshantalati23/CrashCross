"""What leaves the server for an AI provider, and how placeholders come back.

Column names are needed for planning, but they are untrusted text: they are shortened and stripped
of markup before they are sent. Record names, identifiers, email addresses and long numbers typed in
a question are replaced by ENTITY_n placeholders and restored in the returned plan. This is a filter
on what can be recognised, not a guarantee: anything else typed in a question is sent as written.
"""

from __future__ import annotations

import json
import re

from .entities import MAX_FUZZY_LABELS, is_slip, tokens
from .reading import NOT_NAMES, PERSON, Reading, Schema

MAX_NAME = 80
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LONG_NUMBER = re.compile(r"(?<![\w.])\+?\d(?:[ ()-]?\d){9,}(?![\w.])")  # telephone, card and account numbers
_NAMED = re.compile(r"\b(?i:named|name is)\s+(?:[\"“]([^\"”\n]{1,100})[\"”]|((?:[^\W\d_]+(?:[-’'][^\W\d_]+)?)(?: +[^\W\d_]+){0,3}))")
# Columns whose values are contact details or free text, whatever type they were read as.
_SENSITIVE = re.compile(r"(?<![a-z])(?:e-?mail|phone|mobile|contact|address|note|comment|remark|description|message|feedback|"
                        r"diagnos[a-z]*|health|medical|password)s?(?![a-z])", re.I)


def private_columns(df, overview: dict) -> set[str]:
    """Columns whose values are never sent to a provider: names, identifiers, free text and contact details."""
    schema = Schema(df, overview)
    text = {c["name"] for c in overview["column_info"] if c["kind"] in ("text", "identifier")}
    return text | set(schema.names) | set(schema.identifiers) | {c for c in schema.columns if _SENSITIVE.search(str(c))}


def _name_words(reading: Reading) -> list[str]:
    """Words of the question that occur in a person's name in the file, allowing for a typing slip."""
    columns = [c for c in reading.schema.names if PERSON.search(c)][:4]
    known: dict[str, set[str]] = {}  # by first letter
    for column in columns:
        for value in reading.schema.df[column].dropna().astype(str).unique()[:MAX_FUZZY_LABELS]:
            for part in tokens(value):
                if len(part) >= 3 and part.isalpha():
                    known.setdefault(part[0], set()).add(part)
    headings = {part for column in reading.schema.columns for part in tokens(str(column))}

    def in_a_name(word) -> bool:
        key = "".join(tokens(re.sub(r"['\u2019]s$", "", word.text)))
        if len(key) < 3 or word.key in NOT_NAMES or key in NOT_NAMES or key in headings:
            return False
        near = known.get(key[0], set())
        return key in near or len(key) >= 5 and any(is_slip(key, part) for part in near)

    runs: list[list[int]] = []  # [first, last] words of each stretch, so a full name gets one placeholder
    for i, word in enumerate(reading.words if known else []):
        if not in_a_name(word):
            continue
        if runs and runs[-1][1] == i - 1 and not reading.text[reading.words[i - 1].end:word.start].strip():
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return [re.sub(r"['\u2019]s$", "", reading.span(first, last + 1)) for first, last in runs]


def _label(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[<>\x00-\x1f\x7f]", " ", str(name))).strip()[:MAX_NAME]


def schema_for_provider(overview: dict) -> tuple[str, dict[str, str]]:
    """The schema as JSON, and {shown name: real name} for names that had to be changed."""
    renamed, seen, columns = {}, set(), []
    for column in overview["column_info"]:
        shown = base = _label(column["name"]) or "column"
        n = 2
        while shown in seen:
            shown, n = f"{base} ({n})", n + 1
        seen.add(shown)
        if shown != column["name"]:
            renamed[shown] = column["name"]
        columns.append({"name": shown, "role": column.get("role", column["kind"])})
    return json.dumps({"rows": overview["rows"], "columns": columns}), renamed


def mask_question(question: str, df, overview: dict) -> tuple[str, dict[str, str]]:
    """Replace record names and identifiers found in the dataset with placeholders."""
    reading = Reading(question, Schema(df, overview))
    private = [*_EMAIL.findall(reading.text), *_LONG_NUMBER.findall(reading.text), *_name_words(reading)]
    private += [str(record["value"]) for record in reading.records]
    if reading.entity:
        private.append(reading.entity["typed"])
    for i, word in enumerate(reading.words):
        if not reading.used[i] and word.text[:1].isupper() and word.key not in NOT_NAMES and reading.find_name(word.text):
            private.append(word.text)
    # An explicit name cue can protect someone absent from the upload, too. Stop at ordinary query words.
    for match in _NAMED.finditer(reading.text):
        if quoted := match[1]:
            private.append(quoted)
        else:
            parts = []
            for word in match[2].split():
                if not word[0].isupper() or word.casefold() in NOT_NAMES:
                    break
                parts.append(word)
            if parts:
                private.append(" ".join(parts))
    masked, labels = reading.text, {}
    occupied = set(re.findall(r"ENTITY_\d+", masked))
    number = 0
    for value in sorted(dict.fromkeys(private), key=len, reverse=True):
        number += 1
        while f"ENTITY_{number}" in occupied:
            number += 1
        placeholder = f"ENTITY_{number}"
        masked, count = re.subn(rf"(?<!\w){re.escape(value)}(?!\w)", placeholder, masked)
        if count:
            labels[placeholder] = value
    return masked, labels


def restore(value, labels: dict[str, str], renamed: dict[str, str]):
    """Put typed names and real column names back into whatever the provider returned."""
    if isinstance(value, dict):
        return {k: restore(v, labels, renamed) for k, v in value.items()}
    if isinstance(value, list):
        return [restore(v, labels, renamed) for v in value]
    if not isinstance(value, str):
        return value
    if value in renamed:
        return renamed[value]
    return re.sub(r"ENTITY_\d+", lambda m: labels.get(m[0], m[0]), value)
