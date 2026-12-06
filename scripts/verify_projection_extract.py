"""Independent check of a selected-column extract against its source CSV.

Usage: python scripts/verify_projection_extract.py SOURCE.csv EXTRACT.csv COLUMN [COLUMN ...]

The source is read with Python's strict, quote-aware ``csv`` module (which accepts any mix of CRLF, LF and CR record
endings), never with the worker's own parser. Every selected value of every record must match, in order. The script
prints one JSON object so the browser-worker harness and a person can both read it.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys


def main(source: str, extract: str, names: list[str]) -> int:
    with open(source, newline="", encoding="utf-8-sig") as src, open(extract, newline="", encoding="utf-8") as out:
        reference, projected = csv.reader(src, strict=True), csv.reader(out, strict=True)
        header = next(reference)
        indexes = [header.index(name) for name in names]  # the first column of that name, as the page would offer it
        if next(projected) != names:
            print(json.dumps({"ok": False, "reason": "extract header differs from the selected names"}))
            return 1
        rows = mismatches = 0
        counts: dict[str, dict[str, int]] = {name: {} for name in names}
        for rows, (record, kept) in enumerate(zip(reference, projected, strict=True), 1):
            expected = [record[i] for i in indexes]
            if kept != expected:
                mismatches += 1
            for name, value in zip(names, kept):
                counts[name][value] = counts[name].get(value, 0) + 1
    with open(extract, "rb") as raw:
        data = raw.read()
    result = {
        "ok": mismatches == 0, "rows": rows, "columns": len(names), "cells": rows * len(names), "mismatched_rows": mismatches,
        "extract_bytes": len(data), "extract_sha256": hashlib.sha256(data).hexdigest(),
        "counts": {name: counts[name] for name in ("CRASH_MONTH",) if name in counts},
        "empty_values": {name: counts[name].get("", 0) for name in names},
    }
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
