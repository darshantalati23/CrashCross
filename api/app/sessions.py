"""In-memory analysis sessions.

There are no accounts and no database: an upload creates a session identified by an
unguessable token. The DataFrame, its overview and the results computed from it live only in
this process's memory. Sessions expire after SESSION_TTL_MINUTES without activity, the oldest
idle session is evicted when MAX_SESSIONS is reached, a restart clears everything, and DELETE
removes a session immediately.
"""

from __future__ import annotations

import secrets
import asyncio
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from .config import settings
from .memory import Memory
from .util import clean

MAX_SAVED_RESULT_BYTES = 2_000_000
SESSION_RESULT_BYTES = 8_000_000


@dataclass
class Session:
    id: str
    filename: str
    file_format: str
    df: pd.DataFrame
    overview: dict
    details: dict
    notes: list[str]
    created: float = field(default_factory=time.time)
    last_access: float = field(default_factory=time.time)
    results: list[dict] = field(default_factory=list)
    memory: Memory = field(default_factory=Memory)  # conversation context; see memory.py
    scope: dict | None = None                       # global filters; see scope.py
    schema_version: int = 1
    source: dict | None = None                      # provenance of a catalogue dataset; see library.provenance
    report: tuple[tuple, str] | None = None         # the last EDA report and what it was computed from
    last_search: tuple | None = None                # positions found by the last row search; see main.search_rows
    chat_lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # held by everything that changes the session
    result_sizes: list[int] = field(default_factory=list)
    frame_bytes: int = 0            # the import, plus the working data once cleaning has changed it
    source_bytes: int = 0
    checksum: str = ""              # SHA-256 of the imported file; a saved copy's changes replay only on that file
    data_version: int = 1           # raised by every change to the working data
    cleaning: Any = None            # cleaning.Cleaning once a change has been applied
    previews: dict = field(default_factory=dict)  # changes shown to the user and waiting; see cleaning.py
    suggested: tuple | None = None  # the last suggested fixes and the versions they were found for
    workflow: list[tuple[dict, int]] = field(default_factory=list)
    workflow_versions: dict[str, tuple[dict, int]] = field(default_factory=dict)
    workflow_omitted: int = 0
    workflow_bytes: int = 0

    def touch(self) -> None:
        self.last_access = time.time()

    @property
    def expires_at(self) -> str:
        return datetime.fromtimestamp(self.last_access + settings.session_ttl_minutes * 60, timezone.utc).isoformat()

    def add_result(self, result: dict) -> dict:
        result = clean({"id": uuid.uuid4().hex[:12], "created": datetime.now(timezone.utc).isoformat(),
                        "schema_version": self.schema_version, "data_version": self.data_version, **result})
        size = len(json.dumps(result, ensure_ascii=False).encode())
        if size > MAX_SAVED_RESULT_BYTES:
            raise MemoryError("The result is too large to save. Use fewer columns, records or categories.")
        self.results.append(result)
        self.result_sizes.append(size)
        while len(self.results) > settings.max_results_per_session or sum(self.result_sizes) > SESSION_RESULT_BYTES:
            self.results.pop(0)
            self.result_sizes.pop(0)
        return result

    def replace_result(self, rid: str, changes: dict) -> dict:
        """Store a recomputed version of a saved result under the same id."""
        i = next(i for i, result in enumerate(self.results) if result["id"] == rid)
        updated = clean({**self.results[i], **changes, "id": rid, "schema_version": self.schema_version,
                         "data_version": self.data_version})
        size = len(json.dumps(updated, ensure_ascii=False).encode())
        if size > MAX_SAVED_RESULT_BYTES or sum(self.result_sizes) - self.result_sizes[i] + size > SESSION_RESULT_BYTES:
            raise MemoryError("The recomputed result is too large to keep.")
        self.results[i], self.result_sizes[i] = updated, size
        return updated

    def delete_result(self, rid: str) -> None:
        for i, result in enumerate(self.results):
            if result["id"] == rid:
                self.results.pop(i)
                self.result_sizes.pop(i)
                return


class SessionStore:
    def __init__(self) -> None:
        self._s: dict[str, Session] = {}
        self._lock = threading.RLock()

    def _expired(self, s: Session) -> bool:
        return time.time() - s.last_access > settings.session_ttl_minutes * 60

    def cleanup(self) -> int:
        with self._lock:
            dead = [k for k, s in self._s.items() if self._expired(s)]
            for k in dead:
                del self._s[k]
            return len(dead)

    @staticmethod
    def _mb(df: pd.DataFrame) -> float:
        return float(df.memory_usage(deep=True).sum()) / 1e6

    def memory_mb(self) -> float:
        with self._lock:
            return sum(s.frame_bytes + sum(s.result_sizes) + (len(s.report[1]) if s.report else 0)
                       + (s.last_search[2].nbytes if s.last_search else 0)
                       + s.workflow_bytes
                       for s in self._s.values()) / 1e6

    def trim(self, limit_mb: float, max_sessions: int | None = None, keep: Session | None = None) -> None:
        """Drop the sessions idle longest until what is held fits the limits. `keep` is never dropped."""
        with self._lock:
            while others := [s for s in self._s.values() if s is not keep]:
                if not (self.memory_mb() > limit_mb or max_sessions is not None and len(self._s) > max_sessions):
                    break
                del self._s[min(others, key=lambda s: s.last_access).id]

    def headroom(self, s: Session, working: pd.DataFrame) -> None:
        """Make room to build a changed copy of the working data beside what the session already holds."""
        size = self._mb(working)
        need = s.source_bytes / 1e6 + 2 * size  # the import, the working data and the new table
        if need > settings.session_memory_budget_mb:
            raise MemoryError(f"Changing this dataset needs about {need:.0f} MB, more than the "
                              f"{settings.session_memory_budget_mb} MB this server allows. Upload fewer rows or columns to clean it.")
        self.trim(settings.session_memory_budget_mb - 2 * size, keep=s)

    def measure(self, s: Session, source: pd.DataFrame) -> None:
        """Account for the working data after a change. Shared columns are counted twice, to be safe."""
        s.frame_bytes = s.source_bytes + (0 if s.df is source else round(self._mb(s.df) * 1e6))

    def create(self, **kw) -> Session:
        self.cleanup()
        need = self._mb(kw["df"])
        if need > settings.session_memory_budget_mb:
            raise MemoryError(f"This dataset needs about {need:.0f} MB in memory, more than this server allows per session.")
        with self._lock:
            self.trim(settings.session_memory_budget_mb - need, settings.max_sessions - 1)
            sid = secrets.token_urlsafe(24)
            s = Session(id=sid, frame_bytes=round(need * 1e6), source_bytes=round(need * 1e6), **kw)
            self._s[sid] = s
            return s

    def get(self, sid: str, *, touch: bool = True) -> Session | None:
        with self._lock:
            s = self._s.get(sid)
            if s is None:
                return None
            if self._expired(s):
                del self._s[sid]
                return None
            if touch:
                s.touch()
            return s

    def save(self, s: Session, result: dict) -> dict:
        with self._lock:
            if self._s.get(s.id) is not s:
                raise LookupError("The session expired during analysis.")
            saved = s.add_result(result)
            while self.memory_mb() > settings.session_memory_budget_mb:
                others = [item for item in self._s.values() if item is not s]
                if not others:
                    s.delete_result(saved["id"])
                    raise MemoryError("The session memory budget is full. Delete saved results or use a smaller dataset.")
                del self._s[min(others, key=lambda item: item.last_access).id]
            return saved

    def delete(self, sid: str) -> bool:
        with self._lock:
            return self._s.pop(sid, None) is not None

    def __len__(self) -> int:
        return len(self._s)


store = SessionStore()
