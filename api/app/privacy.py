"""What leaves the server for an AI provider, and how placeholders come back.

Column names are needed for planning, but they are untrusted text: they are shortened and stripped
of markup before they are sent. Names and identifiers typed in a question are replaced by
ENTITY_n placeholders and restored in the returned plan.
"""

from __future__ import annotations

import json
import re

from .reading import NOT_NAMES, Reading, Schema

MAX_NAME = 80


def _label(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[<>\x00-\x1f\x7f]", " ", str(name))).strip()[:MAX_NAME]


def schema_for_provider(overview: dict) -> tuple[str, dict[str, str]]:
    """The schema as JSON, and {shown name: real name} for names that had to be changed."""
    renamed, seen, columns = {}, set(), []
    for column in overview["column_info"]:
        shown, base, n = _label(column["name"]) or "column", _label(column["name"]) or "column", 2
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
    private = [str(record["value"]) for record in reading.records]
    if reading.entity:
        private.append(reading.entity["typed"])
    for i, word in enumerate(reading.words):
        if not reading.used[i] and word.text[:1].isupper() and word.key not in NOT_NAMES and reading.find_name(word.text):
            private.append(word.text)
    masked, labels = reading.text, {}
    for value in sorted(dict.fromkeys(private), key=len, reverse=True):
        placeholder = f"ENTITY_{len(labels) + 1}"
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
