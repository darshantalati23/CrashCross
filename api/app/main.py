"""EDAgent API — analysis of user-uploaded datasets only (independent of the crash research).

Run locally:  uvicorn app.main:app --app-dir api --port 8000
"""

from __future__ import annotations

import asyncio
import gc
import hashlib
import logging
import re
import traceback
from contextlib import asynccontextmanager
from time import monotonic
from typing import Literal

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
import pandas as pd

from . import chat as chat_mod, cleaning, cleaning_intent, library, reproduce, workflow
from .charts import ChartError, draw_chart
from .config import settings
from .eda import overview_highlights, suggestions
from .eda_report import build_report
from .ingest import (DATE_FORMATS, PROJECTED_CELLS, PROJECTED_COLUMNS, PROJECTED_ROWS, SUPPORTED_EXTENSIONS,
                     IngestError, analysis_view, parse_dates, parse_upload, with_dates)
from .memory import Memory
from .plans import check_steps, steps_of
from .profile import build_overview, column_kind, preview
from .recommendations import recommend
from .transforms import MAX_STEPS as MAX_CLEANING_STEPS, TransformError, run as run_cleaning
from .filters import NeedsChoice
from .operations import OpError, search_entity
from .report import bundle_zip, cleaned_csv, history_json, html_report, results_json
from .scope import build as build_scope, public as public_scope, scoped, stamp
from .sessions import store
from .util import Busy, calculate, clean, limiter

log = logging.getLogger("edagent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async def janitor():
        while True:
            await asyncio.sleep(300)
            n = store.cleanup()
            if n:
                log.info("expired %d idle session(s)", n)

    task = asyncio.create_task(janitor())
    yield
    task.cancel()


# One upload is parsed, or one cleaned table built, at a time: either briefly needs ~2x the final DataFrame
# size, and the free instance has 512 MB. Concurrent requests wait instead of exhausting memory.
_parse_lock = asyncio.Semaphore(1)

MAX_JSON_BYTES = 2_000_000  # chat, filter, chart and restore requests are far smaller than this


def _error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


class BodyLimit:
    """Refuse an oversized body as it arrives, whether or not it declares its length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        upload = scope["path"] == "/api/sessions"
        limit = 2 * settings.max_upload_bytes if upload else MAX_JSON_BYTES
        message = f"Uploads are limited to {settings.max_upload_mb} MB." if upload else "The request is larger than this API accepts."
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return await _error_response(413, "too_large", message)(scope, receive, send)
        received = 0

        async def counted():
            nonlocal received
            part = await receive()
            received += len(part.get("body", b""))
            if received > limit:
                _err(413, "too_large", message)
            return part

        await self.app(scope, counted, send)


class SafeErrors:
    """Answer unexpected errors here, so that their messages, which can quote uploaded values, are never logged."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def tracked(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, tracked)
        except Exception as exc:
            route = getattr(scope.get("route"), "path", "unmatched route")  # the template: a real path holds the session token
            log.error("unhandled %s on %s\n%s", type(exc).__name__, route, "".join(traceback.format_tb(exc.__traceback__)))
            if not started:
                reply = ((503, "out_of_memory", "The server ran short of memory for this request. Try again shortly, or use a smaller file.")
                         if isinstance(exc, MemoryError) else (500, "internal", "Unexpected server error while processing the request."))
                await _error_response(*reply)(scope, receive, send)


app = FastAPI(title="EDAgent API", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
# The last one added runs first: these two sit inside CORS, so their error replies carry its headers.
app.add_middleware(BodyLimit)
app.add_middleware(SafeErrors)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_origin_regex=settings.allowed_origin_regex,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "X-LLM-Api-Key", "X-LLM-Provider", "X-LLM-Model"],
    expose_headers=["Content-Disposition"],
    max_age=600,
)


def _ip(request: Request) -> str:
    # Only the server's configured proxy middleware can establish the client address.
    return request.client.host if request.client else "unknown"


def _err(status: int, code: str, message: str, **extra):
    raise HTTPException(status_code=status, detail={"code": code, "message": message, **extra})


def _ask_which(asked: NeedsChoice, filters: list[dict]):
    """A filter value could mean other labels: offer each as the filters that would then apply."""
    # Other conditions are echoed before they are validated, so values JSON cannot carry are blanked.
    _err(422, "needs_choice", str(asked),
         choices=clean([{"label": str(label), "filters": asked.replace(filters, label)} for label in asked.candidates]))


def _limit_uploads(request: Request) -> None:
    """Uploads and restores cost the most memory, so they are limited per client and in total."""
    if not (limiter.allow("up:" + _ip(request), settings.upload_rate_per_min)
            and limiter.allow("up:*", settings.upload_rate_total_per_min)):
        _err(429, "rate_limited", "Too many uploads; wait a minute and try again.")


def _session(sid: str, *, touch: bool = True):
    s = store.get(sid, touch=touch)
    if not s:
        _err(404, "session_not_found", "This analysis session has expired or does not exist. Upload the file again to start a new session.")
    return s


async def _while_connected(request: Request, work):
    task = asyncio.create_task(work)
    try:
        while not task.done():
            if await request.is_disconnected():
                _err(499, "cancelled", "The client disconnected before the analysis finished.")
            await asyncio.wait((task,), timeout=.2)
        return await task
    finally:
        if not task.done():
            task.cancel()


def _starters(s) -> list[str]:
    """Starter questions: those written for a catalogue dataset first, then ones that fit any table."""
    own = (s.source or {}).get("questions") or []
    return list(dict.fromkeys([*own, *suggestions(s.overview)]))[:6]


def _original(s) -> pd.DataFrame:
    """The imported table, whether or not it has been cleaned since."""
    return s.cleaning.source if s.cleaning else s.df


def _session_payload(s) -> dict:
    return clean({"session_id": s.id, "filename": s.filename, "format": s.file_format, "details": s.details, "notes": s.notes,
                  "overview": s.overview, "expires_at": s.expires_at, "ttl_minutes": settings.session_ttl_minutes,
                  "schema_version": s.schema_version, "date_formats": _original(s).attrs.get("date_formats", {}),
                  "data_version": s.data_version, "source_sha256": s.checksum, "cleaning": cleaning.public(s),
                  "scope": public_scope(s.scope), "source": s.source,
                  "suggestions": _starters(s), "highlights": overview_highlights(s.overview), "results": s.results})


def _save(s, result: dict) -> dict:
    try:
        saved = store.save(s, result)
    except MemoryError as exc:
        _err(413, "result_too_large", str(exc))
    except LookupError as exc:
        _err(404, "session_not_found", str(exc))
    workflow.analysis(s, saved)
    return saved


@app.get("/api/health")
def health():
    return {"status": "ok", "sessions": len(store), "session_memory_mb": round(store.memory_mb(), 1), "ai": chat_mod.ai_status(),
            "limits": {"max_upload_mb": settings.max_upload_mb, "max_rows": settings.max_rows, "max_columns": settings.max_columns,
                       "session_ttl_minutes": settings.session_ttl_minutes, "session_memory_budget_mb": settings.session_memory_budget_mb,
                       "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
                       "projection": {"rows": PROJECTED_ROWS, "cells": PROJECTED_CELLS,
                                      "columns": min(PROJECTED_COLUMNS, settings.max_columns)}}}


async def _open_session(name: str, read, sheet: str | None = None, *, missing: tuple[str, ...] = (),
                        documented: dict | None = None, source: dict | None = None, projected: bool = False):
    """Parse one file into a new session. Uploads and catalogue datasets both come through here.

    `documented` gives column roles stated by a dataset's own documentation (numbers that are codes);
    the user can still change them.
    """
    try:
        async with _parse_lock:
            # Reading a file needs far more memory for a while than the dataset it leaves, so space is freed first.
            store.trim(settings.session_memory_budget_mb / 2)
            gc.collect()  # buffers left by earlier files sit in reference cycles until a collection
            raw = await read()  # inside the lock: waiting uploads stay on disk
            checksum = hashlib.sha256(raw).hexdigest()
            options = {"projected": True} if projected else {}
            parsed = await calculate(parse_upload, name, raw, sheet, missing, **options)
            view = await calculate(analysis_view, parsed.df)
            inspected = await calculate(build_overview, view)
            parsed.df.attrs["roles"] = {**{c["name"]: c["kind"] for c in inspected["column_info"]}, **(documented or {})}
            if documented:
                parsed.df.attrs["documented_roles"] = documented
            overview = inspected if view is parsed.df and not documented else await calculate(build_overview, parsed.df)
    except IngestError as e:
        _err(422, "invalid_file", str(e))
    del raw
    try:
        s = store.create(filename=name, file_format=parsed.file_format, df=parsed.df, overview=overview, details=parsed.details,
                         notes=parsed.notes, source=source, checksum=checksum)
    except MemoryError as e:
        _err(413, "too_large_in_memory", str(e) + " Try a smaller extract or fewer columns.")
    log.info("session created: %s rows x %s cols (%s)", overview["rows"], overview["columns"], parsed.file_format)
    return s


@app.post("/api/sessions")
async def create_session(request: Request, file: UploadFile = File(...), sheet: str | None = Form(None),
                         projected: bool = Form(False)):
    _limit_uploads(request)
    name = re.sub(r"[^\w.\- ()]", "_", (file.filename or "upload"))[:120]
    return _session_payload(await _open_session(name, lambda: file.read(settings.max_upload_bytes + 1), sheet, projected=projected))


@app.get("/api/library")
def library_list():
    return {"datasets": [library.describe(entry) for entry in library.catalogue().values()]}


class LibraryOpen(BaseModel):
    version: str | None = Field(default=None, max_length=64)  # a saved copy asks for the file it was made from


@app.post("/api/library/{dataset_id}/sessions")
async def open_library_dataset(dataset_id: str, request: Request, body: LibraryOpen | None = None):
    """A session on a catalogue dataset. Only listed ids are accepted; the same limits as uploads apply."""
    _limit_uploads(request)
    entry = library.catalogue().get(dataset_id)
    if not entry:
        _err(404, "unknown_dataset", "That dataset is not in the library.")
    if body and body.version and body.version != library.version(entry):
        _err(409, "dataset_version", f"The library now holds a different version of {entry['title']}, so the saved work cannot be "
                                     "rebuilt on it. Open the dataset again from the library.")
    try:
        data = await library.fetch(entry)
    except library.LibraryError as e:
        _err(e.status, e.code, str(e))

    async def read():
        return library.as_upload(entry, data)

    source = library.provenance(entry)
    s = await _open_session(entry["filename"], read, missing=tuple(entry.get("missing", ())), documented=entry.get("roles"), source=source)
    if (s.overview["rows"], s.overview["columns"]) != (entry["rows"], entry["columns"]):
        store.delete(s.id)
        _err(502, "dataset_changed", f"{entry['title']} did not read with its recorded shape, so it was not loaded.")
    s.notes[:0] = [f"{entry['title']}: {entry['variant']}. Licence {entry['licence']}.", *source["notes"]]
    return _session_payload(s)


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    return _session_payload(_session(sid, touch=False))


class RolesIn(BaseModel):
    roles: dict[str, Literal["numeric", "categorical", "datetime", "boolean", "text", "identifier", "entity"]] = Field(max_length=300)
    date_formats: dict[str, Literal["dmy", "mdy", "ymd"]] | None = Field(default=None, max_length=50)  # None keeps them


async def _apply_roles(s, roles: dict, date_formats: dict | None) -> str | None:
    """Retype columns as the user chose. Nothing changes unless the whole request can be applied."""
    if (set(roles) | set(date_formats or {})) - set(s.df.columns):
        _err(422, "invalid_role", "Choose a role for a column in this dataset.")
    before = {c["name"]: (c["kind"], c.get("role")) for c in s.overview["column_info"]}
    if s.cleaning and s.cleaning.history:
        return await _apply_cleaned_roles(s, roles, date_formats, before)
    formats = date_formats if date_formats is not None else s.df.attrs.get("date_formats", {})
    for column, order in formats.items():
        values = s.df[column].drop(index=s.df.attrs.get("excluded_rows", []), errors="ignore")
        unread = int((parse_dates(values, order).isna() & values.notna()).sum())
        if unread:
            _err(422, "invalid_date_format", f"{unread:,} value(s) in {column} are not valid {DATE_FORMATS[order]} dates.")
    table = s.df.copy(deep=False)
    table.attrs = {**s.df.attrs, "date_formats": formats}
    source = analysis_view(table)
    documented = s.df.attrs.get("documented_roles", {})
    for column, role in roles.items():
        series = source[column]
        valid = {"numeric": pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series),
                 "datetime": pd.api.types.is_datetime64_any_dtype(series), "boolean": pd.api.types.is_bool_dtype(series)}
        if role in valid and not valid[role]:
            _err(422, "invalid_role", "The chosen role is incompatible with the column's storage type.")
    kinds = {c: column_kind(source[c], len(source), first=i == 0) for i, c in enumerate(source)}
    kinds.update(documented)
    kinds.update({c: "categorical" if role == "entity" else role for c, role in roles.items()})
    table.attrs.update(roles=kinds, role_overrides=roles)
    overview = await calculate(build_overview, with_dates(table))
    return await _settings_changed(s, table.attrs, overview, before, set(date_formats or {}))


async def _apply_cleaned_roles(s, roles: dict, date_formats: dict | None, before: dict) -> str | None:
    """Roles on cleaned data. Its values stay as the confirmed changes left them; only their reading changes."""
    if date_formats is not None and date_formats != s.cleaning.source.attrs.get("date_formats", {}):
        _err(422, "invalid_date_format", "Date orders are chosen on the imported file. To read dates in cleaned data, use "
                                         "“Convert type” under Quality & Clean, or reset to the original first.")
    table, lost = await calculate(cleaning.overlay, s.df, roles)
    if lost:
        _err(422, "invalid_role", "The chosen role is incompatible with the column's storage type.")
    overview = await calculate(build_overview, table)
    return await _settings_changed(s, table.attrs, overview, before, set())


async def _settings_changed(s, attrs: dict, overview: dict, before: dict, dated: set[str]) -> str | None:
    """Adopt new column settings and revalidate what depends on them."""
    table = s.df.copy(deep=False)
    table.attrs = attrs
    scope, warning = s.scope, None
    if scope:
        try:
            scope = await calculate(build_scope, table, overview, scope["filters"], scope["mode"])
        except OpError as e:
            scope, warning = None, f"The global filters were cleared: {e}"
    s.df.attrs, s.overview, s.scope = attrs, overview, scope
    s.schema_version += 1
    s.previews.clear()
    # Only context that relied on a changed column is stale.
    s.memory.forget_columns({c["name"] for c in s.overview["column_info"] if before.get(c["name"]) != (c["kind"], c.get("role"))}
                            | dated)
    return warning


@app.post("/api/sessions/{sid}/roles")
async def set_roles(sid: str, body: RolesIn):
    s = _session(sid)
    async with s.chat_lock:
        warning = await _apply_roles(s, body.roles, body.date_formats)
    return {**_session_payload(s), "warning": warning}


class FiltersIn(BaseModel):
    filters: list[dict] = Field(max_length=10)  # empty clears them
    mode: Literal["all", "any"] = "all"


async def _apply_filters(s, filters: list[dict], mode: str) -> None:
    try:
        s.scope = await calculate(build_scope, s.df, s.overview, filters, mode)
    except NeedsChoice as asked:
        _ask_which(asked, filters)
    except OpError as e:
        _err(422, "invalid_filters", str(e))


@app.post("/api/sessions/{sid}/filters")
async def set_filters(sid: str, body: FiltersIn):
    """Choose the rows that Rows, Visualise, Chat and reports work on."""
    s = _session(sid)
    async with s.chat_lock:
        await _apply_filters(s, body.filters, body.mode)
    return _session_payload(s)


async def _draw(s, spec: dict, use_global: bool) -> dict:
    """A chart of the session's table under the global filters and the chart's own."""
    scope = s.scope if use_global else None
    result = await calculate(draw_chart, s.df, s.overview, spec, scope)
    return {**result, "global_filters": use_global, "schema_version": s.schema_version}


async def _run_saved(s, plan: dict) -> dict:
    """Run the steps of a saved answer on the rows now in view. No AI is involved."""
    steps = check_steps(steps_of(plan))
    df, overview = scoped(s.df, s.overview, s.scope)
    # Like a live chat answer, run on the scoped table itself: the analysis view would change which rows structural-row checks see.
    results, executed, notes, needs = await chat_mod.run_steps(steps, df, overview)
    if needs or not results:
        raise ValueError((needs or {}).get("message", "This result can no longer be computed."))
    results[0]["notes"][:0] = notes
    _annotate(s, results)
    return chat_mod.computed(steps, executed, results)


@app.post("/api/sessions/{sid}/results/{rid}/recompute")
async def recompute(sid: str, rid: str):
    """Run a saved result again under the current column roles and date formats."""
    s = _session(sid)
    async with s.chat_lock:
        record = next((r for r in s.results if r["id"] == rid), None)
        if not record:
            _err(404, "result_not_found", "That result is no longer saved in this session.")
        try:
            if record.get("kind") == "chat":
                changes = {"more_results": [], **await _run_saved(s, record.get("template") or record["plan"]), "interpretation": None}
            else:
                changes = await _draw(s, record["spec"], record.get("global_filters", True))
        except ValueError as e:  # chart, query and step errors
            _err(422, "cannot_recompute", str(e))
        try:
            updated = s.replace_result(rid, changes)
        except MemoryError as exc:
            _err(413, "result_too_large", str(exc))
        workflow.analysis(s, updated)
        return updated


@app.delete("/api/sessions/{sid}")
def delete_session(sid: str):
    store.delete(sid)
    return {"deleted": True}


@app.get("/api/sessions/{sid}/rows")
def rows(sid: str, offset: int = 0, limit: int = 50):
    s = _session(sid)
    df, _ = scoped(s.df, s.overview, s.scope)
    return {**preview(df, max(0, offset), limit), "rows_searched": len(df), "search_complete": True, "scope": public_scope(s.scope)}


class RowSearch(BaseModel):
    column: str
    value: str = Field(max_length=500)
    match: str = "eq"


@app.post("/api/sessions/{sid}/rows/search")
async def search_rows(sid: str, search: RowSearch, offset: int = 0, limit: int = 50):
    s = _session(sid)
    scope = s.scope  # the filters may change while this search runs; it answers for the ones it started with
    table, overview = scoped(s.df, s.overview, scope)
    # Turning pages repeats a search, so the positions of the last one are kept: under 1 MB, replaced by the
    # next search, and ignored once the column settings or global filters change.
    key = (s.schema_version, s.data_version, search.column, search.value, search.match)  # read before any waiting
    cached = s.last_search
    if cached is None or cached[0] is not scope or cached[1] != key:
        try:
            df, resolution = await calculate(search_entity, table, overview, search.column, search.value, search.match, True)
        except OpError as e:
            _err(422, "invalid_query", str(e))
        cached = s.last_search = (scope, key, table.index.get_indexer(df.index).astype("int32"), resolution)
    _, _, found, resolution = cached
    offset = max(0, offset)
    page = preview(table.iloc[found[offset:offset + max(1, min(limit, 200))]], 0, limit)
    return {**page, "offset": offset, "total": len(found), "rows_searched": len(table), "search_complete": True,
            "resolution": resolution, "scope": public_scope(scope)}


class ChartSpec(BaseModel):
    chart_type: str = Field(max_length=20)
    x: str | None = None
    y: str | None = None
    color: str | None = None
    agg: str | None = None
    bins: int | None = None
    bin_width: float | None = None
    bin_edges: list[float] | None = Field(default=None, max_length=101)
    bin_start: float | None = None
    bin_end: float | None = None
    closed: Literal["left", "right"] | None = None
    bin_labels: list[str] | None = Field(default=None, max_length=100)
    top_n: int | None = None
    interval: str | None = None
    sort: str | None = None
    columns: list[str] | None = Field(default=None, max_length=60)
    method: str | None = None
    barmode: Literal["group", "stack", "percent"] | None = None
    trendline: bool | None = None
    colour: str | None = Field(default=None, max_length=20)
    title: str | None = Field(default=None, max_length=120)
    x_label: str | None = Field(default=None, max_length=120)
    y_label: str | None = Field(default=None, max_length=120)
    include_missing: bool | None = True
    include_structural: bool = False
    filters: list[dict] | None = Field(default=None, max_length=10)
    filter_mode: Literal["all", "any"] | None = None
    use_global_filters: bool = True
    save: bool = True


@app.post("/api/sessions/{sid}/charts")
async def chart(sid: str, spec: ChartSpec):
    s = _session(sid)
    async with s.chat_lock:
        request = spec.model_dump(exclude={"save", "use_global_filters"}, exclude_none=True)
        try:
            res = await _draw(s, request, spec.use_global_filters)
        except NeedsChoice as asked:
            _ask_which(asked, request["filters"])
        except (ChartError, OpError) as e:
            _err(422, "invalid_chart", str(e))
        if not spec.save:
            workflow.analysis(s, res)
            return res
        saved = _save(s, res)
        return {**saved, "retained_result_ids": [result["id"] for result in s.results]}


# ---- cleaning -------------------------------------------------------------------------------------
class PreviewIn(BaseModel):
    steps: list[dict] = Field(min_length=1, max_length=MAX_CLEANING_STEPS)


class ApplyIn(BaseModel):
    preview_id: str = Field(max_length=40)
    acknowledge: bool = False  # required when the preview listed risks


class HistoryIn(BaseModel):
    data_version: int          # the version the user was looking at, so that a late click cannot act on newer data
    confirm: bool = False


def _limit_cleaning(sid: str) -> None:
    if not limiter.allow("clean:" + sid, settings.cleaning_rate_per_min):
        _err(429, "rate_limited", "Too many cleaning requests; wait a minute and try again.")


def _headroom(s) -> None:
    try:
        store.headroom(s, s.df)
    except MemoryError as e:
        _err(413, "too_large_to_clean", str(e))


async def _prepare(s, steps: list[dict]) -> dict:
    """Preview a batch of changes and keep it for Apply. The caller holds the session's lock."""
    if s.cleaning and len(s.cleaning.history) >= cleaning.MAX_HISTORY:
        _err(422, "history_full", f"{cleaning.MAX_HISTORY} changes can be kept. Undo some, or download the cleaned data and "
                                  "upload it again to continue.")
    async with _parse_lock:
        _headroom(s)
        try:
            view = await calculate(cleaning.working, s)
            prepared = await calculate(cleaning.prepare, view, s.overview, steps)
        except NeedsChoice as asked:
            number = getattr(asked, "step", 0)
            options = [{"label": str(label), "steps": [
                {**item, "params": {**item["params"], "filters": asked.replace(item["params"]["filters"], label)}} if i == number else item
                for i, item in enumerate(steps)]} for label in asked.candidates]
            _err(422, "needs_choice", str(asked), choices=clean(options))
        except TransformError as e:
            _err(422, "cannot_clean", str(e))
    return cleaning.remember_preview(s, prepared)


async def _change(s, build, action: str = "apply") -> dict:
    """Swap in a new working table and its history together; if building it fails, nothing changes.

    `build` runs on a worker and returns (table, profile, role settings lost, history, undone, renames).
    """
    source = _original(s)
    async with _parse_lock:
        _headroom(s)
        try:
            table, overview, lost, history, undone, mapping = await calculate(build)
        except TransformError as e:
            _err(422, "cannot_clean", str(e))
    state = s.cleaning or cleaning.Cleaning(source=source, original=await calculate(cleaning.summary, cleaning.base_frame(source)))
    state.history, state.undone = history, undone
    s.cleaning = state if history or undone else None  # after a reset there is nothing left to remember
    warnings = cleaning.commit(s, table, overview, mapping)
    store.measure(s, source)
    workflow.record(s, {"kind": "preparation", "action": action}, scope=s.scope)
    if lost:
        warnings.append(f"The role you chose for {', '.join(lost)} no longer fits and was removed.")
    return {**_session_payload(s), "warning": " ".join(warnings) or None}


async def _apply_batch(s, steps: list[dict], *, guard: bool = True) -> dict:
    history = list(s.cleaning.history) if s.cleaning else []

    def build():
        view = cleaning.working(s)
        table, effects = run_cleaning(view, steps, guard=guard)
        done = cleaning.batch(effects, steps, view, table)
        return table, build_overview(table), [], [*history, done], [], done["renamed"]

    return await _change(s, build)


@app.get("/api/sessions/{sid}/cleaning")
async def cleaning_suggestions(sid: str):
    """Suggested fixes for the working data, found with fixed rules."""
    s = _session(sid)
    async with s.chat_lock:
        key = (s.data_version, s.schema_version)
        if not s.suggested or s.suggested[0] != key:
            ambiguous = (s.details.get("import_audit") or {}).get("ambiguous_date_columns", [])
            view = await calculate(analysis_view, s.df)
            s.suggested = (key, await calculate(recommend, view, s.overview, ambiguous_dates=ambiguous))
        return clean({"data_version": s.data_version, "recommendations": s.suggested[1]})


@app.post("/api/sessions/{sid}/transforms/preview")
async def preview_cleaning(sid: str, body: PreviewIn):
    """Describe what a change would do. The data is not touched."""
    s = _session(sid)
    _limit_cleaning(sid)
    async with s.chat_lock:
        return await _prepare(s, body.steps)


@app.post("/api/sessions/{sid}/transforms/apply")
async def apply_cleaning(sid: str, body: ApplyIn):
    """Apply a change exactly as it was previewed, if neither the data nor its settings changed since."""
    s = _session(sid)
    _limit_cleaning(sid)
    async with s.chat_lock:
        try:
            found = cleaning.pending(s, body.preview_id)
        except cleaning.Stale as e:
            _err(409, "stale_preview", str(e))
        if found["risks"] and not body.acknowledge:
            _err(422, "needs_acknowledgement", "Confirm that you have read the warnings: " + " ".join(found["risks"]))
        return await _apply_batch(s, found["steps"])


def _current(s, body: HistoryIn) -> None:
    if body.data_version != s.data_version:
        _err(409, "stale_data", "The data changed after this button was shown. Check the history and try again.")


@app.post("/api/sessions/{sid}/transforms/undo")
async def undo_cleaning(sid: str, body: HistoryIn):
    s = _session(sid)
    _limit_cleaning(sid)
    async with s.chat_lock:
        _current(s, body)
        state = s.cleaning
        if not state or not state.history:
            _err(422, "nothing_to_undo", "There is no change to undo.")
        last, remaining = state.history[-1], state.history[:-1]
        back = {new: old for old, new in last["renamed"].items()}
        roles = {**last["lost_roles"], **{back.get(c, c): r for c, r in s.df.attrs.get("role_overrides", {}).items()}}
        return await _change(s, lambda: (*cleaning.rebuild(state.source, remaining, roles), remaining, [*state.undone, last], back), "undo")


@app.post("/api/sessions/{sid}/transforms/redo")
async def redo_cleaning(sid: str, body: HistoryIn):
    s = _session(sid)
    _limit_cleaning(sid)
    async with s.chat_lock:
        _current(s, body)
        state = s.cleaning
        if not state or not state.undone:
            _err(422, "nothing_to_redo", "There is no undone change to apply again.")
        again, waiting = state.undone[-1], state.undone[:-1]

        def build():
            table, _ = run_cleaning(cleaning.working(s), again["steps"], guard=False)
            return table, build_overview(table), [], [*state.history, again], waiting, again["renamed"]

        return await _change(s, build, "redo")


@app.post("/api/sessions/{sid}/transforms/reset")
async def reset_cleaning(sid: str, body: HistoryIn):
    """Return to the data as imported and discard the history, including anything Redo could restore."""
    s = _session(sid)
    _limit_cleaning(sid)
    async with s.chat_lock:
        _current(s, body)
        if not s.cleaning:
            _err(422, "nothing_to_undo", "The data is already as imported.")
        if not body.confirm:
            _err(422, "needs_confirmation", "Resetting discards every change and its history. Confirm to continue.")
        state, back = s.cleaning, {}
        for item in reversed(state.history):
            undo = {new: old for old, new in item["renamed"].items()}
            back = {**undo, **{k: undo.get(v, v) for k, v in back.items()}}
        roles = state.source.attrs.get("role_overrides", {})
        return await _change(s, lambda: (*cleaning.rebuild(state.source, [], roles), [], [], back), "reset")


MAX_RESTORED, RESTORE_SECONDS = 30, 45


class SavedResult(BaseModel):
    kind: Literal["chart", "chat"]
    spec: ChartSpec | None = None
    global_filters: bool = True
    question: str | None = Field(default=None, max_length=1000)
    plan: dict | None = None


class RestoreIn(BaseModel):
    """A saved workspace: settings and the descriptions of results, never the results or any key."""
    roles: dict[str, Literal["numeric", "categorical", "datetime", "boolean", "text", "identifier", "entity"]] = Field(default_factory=dict, max_length=300)
    date_formats: dict[str, Literal["dmy", "mdy", "ymd"]] = Field(default_factory=dict, max_length=50)
    cleaning: list[list[dict]] = Field(default_factory=list, max_length=cleaning.MAX_HISTORY)  # confirmed batches, in order
    source_sha256: str | None = Field(default=None, max_length=64)  # the file those changes were made on
    filters: list[dict] = Field(default_factory=list, max_length=10)
    filter_mode: Literal["all", "any"] = "all"
    results: list[SavedResult] = Field(default_factory=list, max_length=MAX_RESTORED)


async def _rebuild(s, item: SavedResult) -> dict:
    if item.kind == "chart":
        if not item.spec:
            raise ValueError("The saved chart has no specification.")
        return await _draw(s, item.spec.model_dump(exclude={"save", "use_global_filters"}, exclude_none=True), item.global_filters)
    parts = await _run_saved(s, item.plan or {})
    return {"kind": "chat", "type": "answer", "question": item.question or parts["result"].get("title", "Saved result"),
            **parts, "provider": "local", "model": None}


async def _replay_saved(s, body: RestoreIn, started: float) -> list[str]:
    """Repeat saved cleaning on the same file. A saved copy is untrusted input: every step is validated
    as a new one would be, and nothing is replayed onto a file that differs from the one it was made on."""
    if body.source_sha256 != s.checksum:
        return ["The cleaning steps were not repeated: this file is not the one they were made on."]
    if s.cleaning:
        return ["The cleaning steps were not repeated: this session's data has already been changed."]
    for number, steps in enumerate(body.cleaning, 1):
        if monotonic() - started > RESTORE_SECONDS:
            return [f"Cleaning changes {number} to {len(body.cleaning)} were not repeated: the time budget was reached."]
        try:
            view = await calculate(cleaning.working, s)
            settled = await calculate(cleaning.settle_filters, view, s.overview, steps)
            await _apply_batch(s, settled, guard=False)  # confirmed when first applied; roles may have changed since
        except HTTPException as e:
            return [f"Cleaning change {number} and those after it could not be repeated: {e.detail['message']}"]
        except ValueError as e:
            return [f"Cleaning change {number} and those after it could not be repeated: {e}"]
    return []


@app.post("/api/sessions/{sid}/restore")
async def restore(sid: str, body: RestoreIn, request: Request):
    """Rebuild a saved workspace on a fresh upload of its file. Every number is computed again."""
    _limit_uploads(request)
    s = _session(sid)
    skipped, started = [], monotonic()
    async with s.chat_lock:
        # With cleaning to repeat, dates are read first and the chosen roles are set afterwards, on the columns
        # the changes leave: a role may only fit a column once it has been converted.
        try:
            if body.date_formats or body.roles and not body.cleaning:
                await _apply_roles(s, {} if body.cleaning else body.roles, body.date_formats)
        except HTTPException as e:
            skipped.append(f"Column settings: {e.detail['message']}")
        if body.cleaning:
            skipped += await _replay_saved(s, body, started)
            try:
                if body.roles:
                    await _apply_roles(s, body.roles, None)
            except HTTPException as e:
                skipped.append(f"Column settings: {e.detail['message']}")
        try:
            if body.filters:
                await _apply_filters(s, body.filters, body.filter_mode)
        except HTTPException as e:
            skipped.append(f"Global filters: {e.detail['message']}")
        for number, item in enumerate(body.results, 1):
            if monotonic() - started > RESTORE_SECONDS:
                skipped.append(f"Results {number} to {len(body.results)} were not rebuilt: the time budget was reached.")
                break
            try:
                _save(s, await _rebuild(s, item))
            except ValueError as e:
                skipped.append(f"Result {number} could not be rebuilt: {e}")
            except (KeyError, TypeError, AttributeError):
                skipped.append(f"Result {number} could not be rebuilt: its saved description is not valid.")
    return {**_session_payload(s), "skipped": skipped}


@app.delete("/api/sessions/{sid}/results/{rid}")
async def delete_result(sid: str, rid: str):
    s = _session(sid)
    async with s.chat_lock:
        s.delete_result(rid)
    return {"deleted": True}


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    allow_ai: bool = False  # API callers must explicitly authorise sending a question to a provider.
    interpret: bool = False  # separate consent: summary statistics go to the provider for a written reading
    clarification_id: str | None = Field(default=None, max_length=30)
    choice: int | None = Field(default=None, ge=0, le=3)
    reset: bool = False


async def _cleaning_chat(s, question: str, allow_ai: bool, llm: tuple, *, handed_over: bool = False) -> dict | None:
    """A request to change the data, answered with a proposal that waits for Apply. None for any other message.

    `handed_over` is for wording only the analysis planner recognised as a change; it goes straight to AI
    cleaning planning. The whole working data is read, whatever the global filters show. The caller holds
    the session's lock.
    """
    view = await calculate(cleaning.working, s)
    if handed_over:
        command = {"type": "unread"}
    else:
        ambiguous = (s.details.get("import_audit") or {}).get("ambiguous_date_columns", [])
        command = await calculate(cleaning_intent.read, question, view, s.overview, ambiguous=ambiguous)
    if command is None:
        return None
    planned = {"provider": "local", "model": None}
    if command["type"] == "unread":
        if allow_ai:
            command, planned = await chat_mod.plan_cleaning(question, view, s.overview, *llm)
        else:
            command = {"type": "ask", "options": [], "message": "I couldn't turn that into a cleaning step. Use Quality & Clean, "
                                                               "name the column and values exactly, or allow AI assistance."}
    s.memory.pending, s.memory.unanswered = None, question[:200]  # "them" in a later question is not about earlier rows
    reply = {"kind": "chat", "question": question, **planned}

    def said(message: str, options: list[str] = ()) -> dict:
        return {**reply, "type": "clarify" if options else "decline", "message": message, "options": list(options)}

    if command["type"] == "ask":
        return said(command["message"], command["options"])
    if command["type"] == "history":
        state, action = s.cleaning, command["action"]
        titles = [] if not state else (state.history[-1]["titles"] if action == "undo" and state.history
                                       else state.undone[-1]["titles"] if action == "redo" and state.undone
                                       else cleaning.preparation(s) if action == "reset" else [])
        if not titles:
            return said(f"There is nothing to {action}.")
        return {**reply, "type": "proposal", "action": action, "titles": titles, "data_version": s.data_version}
    proposal = {**reply, "type": "proposal", "steps": command["steps"], "notes": command["notes"]}
    try:
        return {**proposal, "preview": await _prepare(s, command["steps"])}
    except HTTPException as e:
        detail = e.detail
        if detail["code"] == "needs_choice":
            return {**proposal, "message": detail["message"], "choices": detail["choices"]}
        if e.status_code != 422:
            raise
        if "choose to leave them missing" in detail["message"]:
            return said(detail["message"], [f"{question.rstrip(' .!?')} and leave unreadable values missing"])
        return said(detail["message"])


def _annotate(s, results: list[dict]) -> None:
    """Record on each chat result the column roles and global filters it was computed under."""
    for result in results:
        result["column_roles"] = {c["name"]: c["role"] for c in s.overview["column_info"]}
        stamp(result, s.scope)


@app.post("/api/models")
async def models(request: Request, x_llm_api_key: str | None = Header(default=None),
                 x_llm_provider: str | None = Header(default=None), x_llm_model: str | None = Header(default=None)):
    """Discover the models available to the chosen provider/key and validate the selection (or pick one for Auto)."""
    if not limiter.allow("chat:" + _ip(request), settings.chat_rate_per_min):
        _err(429, "rate_limited", "Too many requests; wait a minute and try again.")
    try:
        return await chat_mod.check_model((x_llm_provider or "").strip() or None, (x_llm_api_key or "").strip() or None,
                                          (x_llm_model or "").strip() or None)
    except chat_mod.ChatUnavailable as e:
        _err(503, "ai_unavailable", str(e))
    except chat_mod.ChatProviderError as e:
        _err(502, f"ai_{e.kind}", e.message)


@app.post("/api/sessions/{sid}/chat")
async def chat(sid: str, body: ChatIn, request: Request, x_llm_api_key: str | None = Header(default=None),
               x_llm_provider: str | None = Header(default=None), x_llm_model: str | None = Header(default=None)):
    s = _session(sid)
    if not limiter.allow("chat:" + _ip(request), settings.chat_rate_per_min) or not limiter.allow("session:" + sid, settings.chat_rate_per_min):
        _err(429, "rate_limited", "Too many chat requests; wait a minute and try again.")
    key = (x_llm_api_key or "").strip() or None
    async with s.chat_lock:
        llm = (key, (x_llm_provider or "").strip() or None, (x_llm_model or "").strip() or None)

        async def proposal(**how) -> dict | None:
            try:
                proposed = await _cleaning_chat(s, body.question.strip(), body.allow_ai, llm, **how)
            except chat_mod.ChatUnavailable as e:
                _err(503, "ai_unavailable", str(e))
            except chat_mod.ChatProviderError as e:
                _err(502, f"ai_{e.kind}", e.message + " Cleaning by hand under Quality & Clean needs no AI.")
            if proposed and body.reset:
                s.memory = Memory()
            return proposed and clean(proposed)

        if body.clarification_id is None and body.choice is None:
            if proposed := await proposal():
                return proposed
        # Work on a copy: a failed or cancelled request must not change what the session remembers.
        memory = Memory() if body.reset else s.memory.copy()
        question, chosen = body.question.strip(), None
        if body.clarification_id is not None or body.choice is not None:
            pending = memory.pending
            if not pending or body.clarification_id != pending["id"] or body.choice is None or body.choice >= len(pending["options"]):
                _err(409, "clarification_expired", "This clarification is no longer active. Ask the question again.")
            chosen = pending["plans"][body.choice]
            question = pending["question"] if chosen else pending["options"][body.choice]  # "No thanks" has no plan
        df, overview = scoped(s.df, s.overview, s.scope)
        # Wording documented with a catalogue dataset ("bicycle rentals", "penguins") helps the local reader; uploads have none.
        overview = {**overview, "language": (s.source or {}).get("language") or {}}
        try:
            out = await _while_connected(request, chat_mod.answer(question, s.filename, df, overview, memory, *llm,
                                       allow_ai=body.allow_ai, interpret=body.interpret, chosen_plan=chosen))
        except chat_mod.ChatUnavailable as e:
            _err(503, "ai_unavailable", str(e))
        except chat_mod.ChatProviderError as e:
            _err(502, f"ai_{e.kind}", e.message + " Local analyses, charts and reports keep working without AI.")
        if out["type"] == "clean":
            return await proposal(handed_over=True)
        record = {"kind": "chat", **out}
        if out["type"] != "answer":
            s.memory = memory
            return clean(record)
        _annotate(s, [out["result"], *out.get("more_results", [])])
        saved = _save(s, record)
        s.memory = memory
        return {**saved, "retained_result_ids": [r["id"] for r in s.results]}


class ReportIn(BaseModel):
    depth: Literal["quick", "detailed"] = "quick"
    objective: str | None = Field(default=None, max_length=300)


def _download(s, content: str | bytes, media: str, suffix: str) -> Response:
    base = re.sub(r"\.[^.]+$", "", s.filename) or "dataset"
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="edagent_{base}_{suffix}"'})


@app.post("/api/sessions/{sid}/report")
async def eda_report(sid: str, body: ReportIn):
    """Analyse the rows in view automatically and return a self-contained report. No AI is involved."""
    s = _session(sid)
    objective = (body.objective or "").strip() or None
    async with s.chat_lock:
        key = (body.depth, objective, s.schema_version, s.data_version, s.scope["description"] if s.scope else None)
        if not s.report or s.report[0] != key:
            if not limiter.allow("report:" + sid, settings.report_rate_per_min):
                _err(429, "rate_limited", "Too many reports requested; wait a minute and try again.")
            df, overview = scoped(s.df, s.overview, s.scope)
            steps = cleaning.preparation(s)
            document = await calculate(build_report, df, overview, filename=s.filename, file_format=s.file_format,
                                       depth=body.depth, objective=objective, scope=s.scope, notes=s.notes, source=s.source,
                                       prepared={"steps": steps, "original": s.cleaning.original} if steps else None)
            s.report = (key, document)
        document = s.report[1]
    return _download(s, document, "text/html; charset=utf-8", f"eda_{body.depth}.html")


EXPORTS = {
    "report.html": ("text/html; charset=utf-8", lambda s: html_report(s).encode()),
    "results.json": ("application/json", lambda s: results_json(s).encode()),
    "bundle.zip": ("application/zip", bundle_zip),
    "history.json": ("application/json", lambda s: history_json(s).encode()),
}
WORKFLOW_EXPORTS = {
    "workflow.json": "application/json",
    "analysis.py": "text/x-python; charset=utf-8",
    "analysis.ipynb": "application/x-ipynb+json",
    "analysis.zip": "application/zip",
}


@app.get("/api/sessions/{sid}/export/{kind}")
async def export(sid: str, kind: str):
    s = _session(sid)
    if kind == "cleaned.csv":
        async with s.chat_lock:
            table = await calculate(analysis_view, s.df)
        # Streamed from this table: a change made meanwhile builds a new one and leaves it as it is.
        base = re.sub(r"\.[^.]+$", "", s.filename) or "dataset"
        return StreamingResponse(cleaned_csv(table), media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="edagent_{base}_cleaned.csv"'})
    if kind in WORKFLOW_EXPORTS:
        async with s.chat_lock:
            output = await calculate(reproduce.export, s, kind)
        return _download(s, output, WORKFLOW_EXPORTS[kind], kind)
    if kind not in EXPORTS:
        _err(404, "unknown_export", "Unknown export type.")
    media, fn = EXPORTS[kind]
    async with s.chat_lock:
        return _download(s, await calculate(fn, s), media, kind)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": detail})


@app.exception_handler(Busy)
async def busy_error(_: Request, exc: Busy):
    return JSONResponse(status_code=429, content={"error": {"code": "server_busy", "message": str(exc)}}, headers={"Retry-After": "5"})


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(x) for x in first.get("loc", [])[1:])
    return JSONResponse(status_code=422, content={"error": {"code": "invalid_request", "message": f"Invalid request{(' field ' + where) if where else ''}: {first.get('msg', 'validation failed')}."}})
