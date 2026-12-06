"""Parse an uploaded file into a DataFrame, with explicit formats and limits.

Supported: .csv, .tsv, .txt (delimited text), .json (array of records, an object wrapping one
such array, or an object of equal-length column arrays), .jsonl/.ndjson (one object per line),
.xlsx (first sheet unless another is chosen). Nothing else is accepted, and URLs are not fetched.
"""

from __future__ import annotations

import csv
import io
import itertools
import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

import pandas as pd
import numpy as np
from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string

from .config import settings

SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".txt", ".json", ".jsonl", ".ndjson", ".xlsx"}
# A workbook is compressed text. openpyxl holds all its shared strings at once (about three times their size at the
# peak) and reads sheets cell by cell, so the expanded size bounds both memory and time. A 1 MB file that expanded
# to 146 MB peaked at 535 MB, more than the whole free server has.
MAX_XLSX_UNCOMPRESSED = 50 * 1024 * 1024
_FORMULA = re.compile(rb"<(?:\w+:)?f[ />]")  # a formula element, with or without a namespace prefix
_NOTE_LABEL = re.compile(r"(?i)^(?:notes?|source|updated|prepared by)\b")
_NOTE_REASON = "Sparse text near the end resembles a note or footer."
_CROSS_ROW = re.compile(r"\b(?:AVERAGE|SUM|COUNT|COUNTA|MEDIAN|MIN|MAX|STDEV\.?S?)\s*\(\$?[A-Z]+\$?(\d+):\$?[A-Z]+\$?(\d+)\)", re.I)
_ROW_SUM = re.compile(r"=\s*\$?([A-Z]+)\$?(\d+)\s*\+\s*\$?([A-Z]+)\$?(\d+)\s*", re.I)
MAX_SAFE_INTEGER = 2**53 - 1
MAX_COLUMN_NAME = 200
PROJECTED_ROWS = 1_000_000
PROJECTED_CELLS = 1_500_000
PROJECTED_COLUMNS = 20


class IngestError(ValueError):
    """A user-facing reason why the file could not be loaded."""


@dataclass
class Parsed:
    df: pd.DataFrame
    file_format: str
    details: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _ext(name: str) -> str:
    m = re.search(r"(\.[A-Za-z0-9]+)$", name or "")
    return m.group(1).lower() if m else ""


def _decode(raw: bytes) -> tuple[str, str]:
    encodings = ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",)
    for enc in encodings:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return raw.decode("cp1252", errors="replace"), "cp1252 (fallback)"


def _delimiter(text: str) -> str:
    """The delimiter that splits the first lines most consistently, preferring one that also splits the header.

    csv.Sniffer is not used: its patterns backtrack badly on unbalanced quotes, and a file of under
    100 KB could hold the parser for more than a minute.
    """
    sample = text[:65536]
    best, score = ",", (False, 0.0, 0)
    for sep in ",;\t|":
        try:
            widths = [len(row) for row in itertools.islice(csv.reader(io.StringIO(sample), delimiter=sep), 200) if row]
        except csv.Error:  # for example an unterminated quote that swallows the whole sample
            continue
        if widths:
            usual, count = Counter(widths).most_common(1)[0]
            if usual > 1 and (found := (widths[0] == usual, count / len(widths), usual)) > score:
                best, score = sep, found
    return best


def _header_width(text: str, sep: str) -> int | None:
    """Refuse a header too wide to name, and rows holding more values than it names. Left to itself, pandas reads the
    surplus as row labels, which silently moves every value into the wrong column. Returns the number of columns, or
    None when the rows could not be split here; pandas then reports what is wrong with them."""
    try:
        rows = (row for row in csv.reader(io.StringIO(text), delimiter=sep) if len(row) > 1 or "".join(row).strip())
        width = len(next(rows, []))
        if width > settings.max_columns:  # before pandas spends seconds naming the columns
            raise IngestError(f"The file has {width:,} columns; the limit is {settings.max_columns}.")
        for number, row in enumerate(itertools.islice(rows, settings.max_rows + 1), 1):
            if len(row) > width and any(cell.strip() for cell in row[width:]):  # an empty surplus is harmless
                raise IngestError(f"Data row {number:,} has more values than the header names. "
                                  "Check the delimiter, or add a name for the extra column.")
    except csv.Error:
        return None
    return width


def _parse_delimited(raw: bytes, ext: str, missing: tuple[str, ...] = ()) -> Parsed:
    text, enc = _decode(raw)
    if not text.strip():
        raise IngestError("The file is empty.")
    # pandas' C parser ends a cell at a null character, so "x\0y" would silently load as "x". Refuse it, as the
    # selected-column extract does, instead of changing a value (a UTF-16 file without a byte-order mark lands here too).
    if "\0" in text:
        raise IngestError("The file contains a null character, which is not valid in delimited text. "
                          "Check the file's encoding or remove the character.")
    sep = "\t" if ext == ".tsv" else _delimiter(text)
    width = _header_width(text, sep)
    try:
        # Read every cell as text; _tidy() converts columns only when it is lossless (keeps leading zeros).
        df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False, na_values=["", *missing], nrows=settings.max_rows + 1,
                         usecols=None if width is None else range(width))  # the named columns only, never surplus as labels
    except (pd.errors.ParserError, ValueError) as e:
        if "out of memory" in str(e):  # pandas reports a failed allocation as a parsing error
            raise MemoryError from None
        raise IngestError(f"Could not parse the file as delimited text: {str(e)[:200]}") from None
    if not isinstance(df.index, pd.RangeIndex):
        raise IngestError("Some rows have more values than the header names. Check the delimiter, or add a name for the extra column.")
    names = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}
    return Parsed(df, "TSV" if sep == "\t" else "CSV", {"delimiter": names.get(sep, sep), "encoding": enc})


def _parse_projection(raw: bytes) -> Parsed:
    """Read the browser's UTF-8 CSV extract. Check the cell budget before Pandas allocates it."""
    try:
        text = raw.decode("utf-8-sig")
        if "\0" in text:
            raise IngestError("The selected columns contain a null character.")
        with io.StringIO(text, newline="") as source:
            records = csv.reader(source, strict=True)
            width = len(next(records, []))
            if not 1 <= width <= min(PROJECTED_COLUMNS, settings.max_columns):
                raise IngestError(f"Select between 1 and {min(PROJECTED_COLUMNS, settings.max_columns)} columns.")
            limit = min(PROJECTED_ROWS, PROJECTED_CELLS // width)
            rows = 0
            for rows, record in enumerate(records, 1):
                if rows > limit:
                    raise IngestError(f"The extract exceeds the limit of {limit:,} rows for {width} selected columns.")
                if len(record) != width:
                    raise IngestError(f"Data row {rows:,} does not match the extract header.")
            source.seek(0)
            df = pd.read_csv(source, dtype=str, keep_default_na=False, na_values=[""], skip_blank_lines=False)
    except (UnicodeError, csv.Error, pd.errors.ParserError) as error:
        raise IngestError(f"Could not read the UTF-8 CSV extract: {str(error)[:160]}") from None
    if len(df) != rows:
        raise IngestError("The extract could not be read without changing its row count.")
    return Parsed(df, "CSV", {"delimiter": "comma", "encoding": "utf-8", "projected": True},
                  ["Selected columns were extracted in the browser. Analysis uses all extracted records on the server."])


def _cell(value):
    # Keep integers exact before pandas' nullable-column inference can turn them into floats.
    if type(value) is int and abs(value) > MAX_SAFE_INTEGER:
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value


def _frame_records(records: list[dict]) -> pd.DataFrame:
    if not all(isinstance(record, dict) for record in records):
        raise IngestError("A JSON array must contain objects (one object per row).")
    if len(records) > settings.max_rows:
        raise IngestError(f"The file has more than {settings.max_rows:,} rows, the limit for this service.")
    flattened = []
    for record in records:
        fields = {}
        for name, value in record.items():
            pairs = {f"{name}.{key}": _cell(item) for key, item in value.items()} if isinstance(value, dict) else {name: _cell(value)}
            if fields.keys() & pairs.keys():
                raise IngestError("JSON properties produce duplicate column names after flattening.")
            fields.update(pairs)
        flattened.append(fields)
    return pd.DataFrame(flattened, dtype=object)


def _records_from_json(obj) -> tuple[pd.DataFrame, str]:
    if isinstance(obj, list):
        if not obj:
            raise IngestError("The JSON array is empty.")
        return _frame_records(obj), "array of records"
    if isinstance(obj, dict):
        lists = {k: v for k, v in obj.items() if isinstance(v, list)}
        if len(lists) == 1:
            key, arr = next(iter(lists.items()))
            if arr and all(isinstance(r, dict) for r in arr[:1000]):
                return _frame_records(arr), f'records under key "{key}"'
        if obj and all(isinstance(v, list) for v in obj.values()):
            lens = {len(v) for v in obj.values()}
            if len(lens) == 1:
                return pd.DataFrame({k: [_cell(x) for x in v] for k, v in obj.items()}, dtype=object), "object of column arrays"
    raise IngestError(
        "Unsupported JSON layout. Use an array of objects, an object containing exactly one such array, "
        "or an object whose values are equal-length column arrays."
    )


def _load_json(text: str, where: str = ""):
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        place = where or f" (line {e.lineno}, column {e.colno})"
        raise IngestError(f"Invalid JSON: {e.msg}{place}.") from None
    except RecursionError:
        raise IngestError(f"Invalid JSON{where}: it is nested too deeply to read.") from None
    except ValueError:  # Python refuses to convert integers of several thousand digits
        raise IngestError(f"Invalid JSON{where}: it holds a number too long to read.") from None


def _parse_json(raw: bytes) -> Parsed:
    text, _ = _decode(raw)
    obj = _load_json(text)
    df, layout = _records_from_json(obj)
    return Parsed(df, "JSON", {"layout": layout})


def _parse_jsonl(raw: bytes) -> Parsed:
    text, _ = _decode(raw)
    rows = []
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        r = _load_json(line, f" on line {i}")
        if not isinstance(r, dict):
            raise IngestError(f"Line {i} is not a JSON object.")
        rows.append(r)
        if len(rows) > settings.max_rows:
            break
    if not rows:
        raise IngestError("The file contains no JSON objects.")
    return Parsed(_frame_records(rows), "JSON Lines")


def _parse_xlsx(raw: bytes, sheet: str | None) -> Parsed:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_XLSX_UNCOMPRESSED:
                raise IngestError(f"The workbook expands to more than {MAX_XLSX_UNCOMPRESSED >> 20} MB and was rejected. "
                                  "Save the sheet as a CSV file, which needs far less memory to read.")
    except zipfile.BadZipFile:
        raise IngestError("The file is not a valid .xlsx workbook.") from None
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            formulas = any(_FORMULA.search(z.read(name)) for name in z.namelist() if name.lower().endswith(".xml"))
        with pd.ExcelFile(io.BytesIO(raw), engine="openpyxl") as xl:
            sheets = xl.sheet_names
            if sheet is not None and sheet not in sheets:
                raise IngestError(f'Excel sheet "{sheet}" does not exist.')
            chosen = sheet if sheet is not None else sheets[0]
            df = xl.parse(chosen, dtype=object, keep_default_na=False, na_values=[""], nrows=settings.max_rows + 1)
        audit = _audit_excel(raw, chosen, df, formulas)
    except (IngestError, MemoryError):
        raise
    except Exception as e:  # openpyxl raises a variety of errors on malformed files
        raise IngestError(f"Could not open the workbook: {str(e)[:200]}") from None
    notes = [f'Loaded sheet "{chosen}" ({len(sheets)} sheet(s) in workbook).'] if len(sheets) > 1 else []
    return Parsed(df, "Excel (.xlsx)", {"sheet": chosen, "sheets": sheets, "structure": audit}, notes)


def _is_note(values: list) -> bool:
    """One or two filled cells, one of them starting like a footnote."""
    return len(values) <= 2 and any(isinstance(value, str) and _NOTE_LABEL.match(value.strip()) for value in values)


def _audit_excel(raw: bytes, sheet: str, df: pd.DataFrame, formulas: bool) -> dict:
    """Inspect formula text only. openpyxl does not evaluate formulas.

    Without formulas there is only the last rows to check for notes, and the table already holds them, so the
    workbook is not read a second time (which would double the time a large one takes).
    """
    if not formulas:
        review = [{"row": k + 2, "reason": _NOTE_REASON} for k in range(max(0, len(df) - 12), len(df))
                  if _is_note([value for value in df.iloc[k] if pd.notna(value)])]
        return {"excluded_rows": [], "rows_to_review": review, "derived_missing_cells": [],
                "formula_without_cached_value": 0, "row_sum_formulas": []}
    workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    summaries, review, derived_missing, relationships, formula_without_cache = [], [], [], {}, 0
    try:
        for i, row in enumerate(workbook[sheet].iter_rows(min_row=2, max_row=min(len(df) + 1, settings.max_rows + 2),
                                                          max_col=min(len(df.columns), settings.max_columns)), 2):
            populated = [cell for cell in row if cell.value is not None]
            if len(populated) <= 2:
                labels = [cell.value.strip() for cell in populated if cell.data_type != "f" and isinstance(cell.value, str)]
                summary_label = len(labels) == 1 and bool(re.fullmatch(r"(?i)(?:grand |class |overall )?(?:total|average|mean|subtotal|summary)", labels[0]))
                for cell in populated:
                    if cell.data_type != "f" or not isinstance(cell.value, str):
                        continue
                    ranges = _CROSS_ROW.findall(cell.value)
                    if any(int(start) < int(end) < i for start, end in ranges):
                        item = {"row": i, "reason": "Sparse row contains a formula aggregating earlier rows."}
                        (summaries if len(populated) == 1 or summary_label else review).append(item)
                        break
                if i >= len(df) - 10 and _is_note(labels):
                    review.append({"row": i, "reason": _NOTE_REASON})
            for cell in row:
                if cell.data_type != "f" or not isinstance(cell.value, str):
                    continue
                if pd.isna(df.iat[i - 2, cell.column - 1]):
                    formula_without_cache += 1
                match = _ROW_SUM.fullmatch(cell.value)
                if not match or match[2] != str(i) or match[4] != str(i):
                    continue
                inputs = [column_index_from_string(letter) - 1 for letter in (match[1], match[3])]
                if max(inputs) >= len(df.columns) or cell.column - 1 in inputs:
                    continue
                key = (cell.column - 1, *inputs)
                relationships[key] = relationships.get(key, 0) + 1
                if any(pd.isna(df.iat[i - 2, c]) for c in inputs):
                    derived_missing.append((i - 2, cell.column - 1))
    finally:
        workbook.close()
    return {"excluded_rows": summaries, "rows_to_review": review, "derived_missing_cells": derived_missing,
            "formula_without_cached_value": formula_without_cache,
            "row_sum_formulas": [{"column": str(df.columns[c]), "inputs": [str(df.columns[a]), str(df.columns[b])],
                                  "formula_rows": count} for (c, a, b), count in relationships.items()]}


def _tidy(p: Parsed) -> Parsed:
    df = p.df
    projected = p.details.get("projected", False)
    # Column names: strings, stripped, unique, never empty.
    seen: set[str] = set()
    cols = []
    for i, c in enumerate(df.columns):
        name = str(c).strip()[:MAX_COLUMN_NAME] if c is not None and str(c).strip() and not str(c).startswith("Unnamed:") else f"column_{i + 1}"
        base, suffix = name, 1
        while name in seen:
            name = f"{base}_{suffix}"
            suffix += 1
        seen.add(name)
        cols.append(name)
    renamed = [f"{orig} → {new}" for orig, new in zip(map(str, df.columns), cols) if str(orig).strip() != new]
    df.columns = cols
    if renamed:
        p.notes.append("Column names adjusted to be unique and non-empty: " + "; ".join(renamed[:10]) + ("…" if len(renamed) > 10 else "") + ".")
    raw_count = len(df)
    repeated = pd.Series(False, index=df.index)
    if len(cols) > 1 and not projected:
        # Narrow the candidates column by column: almost every row drops out at the first one.
        rows = np.arange(len(df))
        for position, name in enumerate(cols):
            values = df.iloc[rows, position].astype("string").str.strip()
            rows = rows[values.eq(name).fillna(False).to_numpy(dtype=bool)]
            if not len(rows):
                break
        repeated.iloc[rows] = True
    structure = p.details.setdefault("structure", {"excluded_rows": [], "derived_missing_cells": []})
    structure["excluded_rows"].extend({"row": int(i) + 2, "reason": "Repeated column headers suggest a new table block."} for i in df.index[repeated.fillna(False)])
    # In an extract, a record can have values exclusively in columns that were left out.
    if not projected:
        keep = df.notna().any(axis=1)
        if blank := int((~keep).sum()):
            p.notes.append(f"{blank:,} entirely blank row{'s were' if blank > 1 else ' was'} left out.")
            df = df.loc[keep].copy(deep=False)
    if df.empty or len(df.columns) == 0:
        raise IngestError("No data rows were found in the file.")
    if not projected and len(df) > settings.max_rows:
        raise IngestError(f"The file has more than {settings.max_rows:,} rows, the limit for this service.")
    if len(df.columns) > settings.max_columns:
        raise IngestError(f"The file has {len(df.columns)} columns; the limit is {settings.max_columns}.")
    conversions, preserved, large_integers, ambiguous_dates = [], [], [], []
    repeated_values = df.loc[repeated[repeated].index]
    if not repeated_values.empty:
        df = df.drop(index=repeated_values.index)
    for c in df.columns:
        s = df[c]
        if s.dtype != object:
            continue
        non_null = s.dropna()
        if non_null.empty:
            continue
        written = non_null.astype(str)
        # Every test below asks about "any" or "all" values, so distinct values answer it; large files repeat many.
        distinct = pd.Series(written.unique(), dtype=object)
        trimmed = distinct.str.strip()
        stripped = (lambda: written.str.strip()) if not trimmed.equals(distinct) else (lambda: written)
        long = trimmed[trimmed.str.len() >= 16]
        if any(abs(int(item)) > MAX_SAFE_INTEGER for item in long[long.str.fullmatch(r"[+-]?\d{16,}")] if len(item) <= 400):
            df[c] = s.where(s.isna(), s.astype(str))
            large_integers.append(c)
            continue
        commas = trimmed.str.contains(",", regex=False)
        thousands = bool(commas.any()) and bool(trimmed[commas].str.match(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$").all())
        parsed = pd.to_numeric(trimmed.str.replace(",", "", regex=False) if thousands else trimmed, errors="coerce")
        numeric = bool(parsed.notna().all() and np.isfinite(parsed).all())
        # Codes such as ZIP codes or phone numbers: keep as text when any value has a leading zero.
        if numeric and not thousands and trimmed[trimmed.str.startswith(("0", "+0", "-0"))].str.fullmatch(r"[+-]?0\d+(?:\.\d+)?").any():
            preserved.append(c)
            continue
        # Numbers stored as text: convert only when EVERY value parses (no silent loss).
        if numeric:
            num = pd.to_numeric(stripped().str.replace(",", "", regex=False) if thousands else stripped())
            # Reindexing an integer series with gaps otherwise coerces it to float, losing large IDs.
            if pd.api.types.is_integer_dtype(num) and len(num) != len(s):
                num = num.astype("UInt64" if pd.api.types.is_unsigned_integer_dtype(num) else "Int64")
            df[c] = num.reindex(s.index)
            conversions.append(f"{c}: text → number" + (" (thousands separators removed)" if thousands else ""))
            continue
        # Dates stored as text: every value must parse.
        if trimmed.str.match(r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}").all():
            md = trimmed.str.extract(r"^(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}").astype(float)
            if (md[0].between(1, 12) & md[1].between(1, 12) & md[0].ne(md[1])).any():
                ambiguous_dates.append(c)
                continue
            dt = pd.to_datetime(stripped(), errors="coerce", format="mixed")
            if dt.notna().all():
                df[c] = dt.reindex(s.index)
                conversions.append(f"{c}: text → date/time")
                continue
        # Booleans stored as text.
        low = set(trimmed.str.lower())
        if low and low <= {"true", "false"}:
            df[c] = s.map(lambda v: None if pd.isna(v) else str(v).strip().lower() == "true").astype("boolean")
            conversions.append(f"{c}: text → boolean")
    analysis_types = df.dtypes.to_dict()
    if not repeated_values.empty:
        df = pd.concat([df, repeated_values]).sort_index()
        df.attrs["analysis_types"] = analysis_types
    df.attrs["source_is_table"] = True
    df.attrs["excluded_rows"] = [item["row"] - 2 for item in structure["excluded_rows"]]
    df.attrs["derived_missing_cells"] = structure.pop("derived_missing_cells")
    structure["derived_values_omitted"] = len(df.attrs["derived_missing_cells"])
    p.df = df
    if projected:
        p.details["selected_columns"] = cols
    p.details["import_audit"] = {"parsed_rows": raw_count, "imported_rows": len(df), "empty_rows_omitted": raw_count - len(df),
                                 "renamed_columns": renamed, "type_conversions": conversions, "leading_zero_columns": preserved,
                                 "large_integer_columns": large_integers,
                                 "ambiguous_date_columns": ambiguous_dates, "missing_policy": "Empty cells and explicit JSON null. Literal NA is text."}
    if conversions:
        p.notes.append("Automatic type conversions: " + "; ".join(conversions) + ".")
    if preserved:
        p.notes.append("Kept as text to preserve leading zeros: " + ", ".join(preserved) + ".")
    if ambiguous_dates:
        p.notes.append("Kept ambiguous dates as text in " + ", ".join(ambiguous_dates) + ".")
    if structure["excluded_rows"]:
        p.notes.append(f"{len(structure['excluded_rows'])} structural row(s) excluded from analysis. The original values remain in Rows.")
    if structure["derived_values_omitted"]:
        p.notes.append(f"{structure['derived_values_omitted']} cached sum value(s) treated as unavailable in analysis because an input is missing.")
    if structure.get("rows_to_review"):
        p.notes.append(f"{len(structure['rows_to_review'])} possible summary or footer row(s) flagged for review and retained in analysis.")
    return p


DATE_FORMATS = {"dmy": "day-month-year", "mdy": "month-day-year", "ymd": "year-month-day"}


def parse_dates(s: pd.Series, order: str) -> pd.Series:
    """Read separated dates in the order the user chose. Values that do not fit become missing."""
    parts = s.astype("string").str.strip().str.extract(r"^(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})(?:[ T]00:00(?::00)?)?$")
    found = {letter: pd.to_numeric(parts[i], errors="coerce") for i, letter in enumerate(order)}
    year = found["y"].where(found["y"] >= 100, found["y"] + np.where(found["y"] < 70, 2000, 1900))
    return pd.to_datetime(pd.DataFrame({"year": year, "month": found["m"], "day": found["d"]}), errors="coerce")


def with_dates(df: pd.DataFrame) -> pd.DataFrame:
    """The table with user-confirmed date columns converted. The uploaded values are not changed."""
    pending = {c: order for c, order in df.attrs.get("date_formats", {}).items()
               if c in df.columns and not pd.api.types.is_datetime64_any_dtype(df[c])}
    if not pending:
        return df
    view = df.copy(deep=False)
    for column, order in pending.items():
        view[column] = parse_dates(df[column], order)
    return view


def analysis_view(df: pd.DataFrame, *, include_structural: bool = False) -> pd.DataFrame:
    excluded = [] if include_structural else df.attrs.get("excluded_rows", [])
    masked = df.attrs.get("derived_missing_cells", [])
    if not excluded and not masked:
        return with_dates(df)
    view = df.drop(index=excluded, errors="ignore")
    if excluded and not include_structural and "analysis_types" in df.attrs:
        view = view.astype(df.attrs["analysis_types"])
    for i, col in masked:
        if i in view.index:
            view.at[i, view.columns[col]] = pd.NA
    view.attrs["structure_applied"] = True
    return with_dates(view)


def parse_upload(filename: str, raw: bytes, sheet: str | None = None, missing: tuple[str, ...] = (),
                 *, projected: bool = False) -> Parsed:
    """`missing` names extra markers of an empty cell in a delimited file whose documentation defines them."""
    ext = _ext(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        raise IngestError(
            f'Unsupported file type "{ext or "none"}". Supported: CSV, TSV/TXT (delimited), JSON, JSON Lines, Excel .xlsx.'
        )
    if not raw:
        raise IngestError("The file is empty.")
    if len(raw) > settings.max_upload_bytes:
        raise IngestError(f"The file is larger than the {settings.max_upload_mb} MB limit.")
    if projected:
        if ext != ".csv" or sheet:
            raise IngestError("Selected-column extracts must be CSV files.")
        p = _parse_projection(raw)
    elif ext in {".csv", ".tsv", ".txt"}:
        p = _parse_delimited(raw, ext, missing)
    elif ext == ".json":
        p = _parse_json(raw)
    elif ext in {".jsonl", ".ndjson"}:
        p = _parse_jsonl(raw)
    else:
        p = _parse_xlsx(raw, sheet)
    return _tidy(p)
