"""Small helpers: JSON-safe conversion and rate limiting."""

from __future__ import annotations

import math
import threading
import time
import asyncio
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from functools import partial
from typing import Any

import numpy as np
import pandas as pd

_analysis_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="edagent-analysis")
MAX_PENDING = 24  # running plus waiting
_slots = threading.BoundedSemaphore(MAX_PENDING)


class Busy(RuntimeError):
    """The analysis queue is full."""


async def calculate(function, /, *args, **kwargs):
    """Run pandas work two at a time, with a bounded queue, even when a disconnected request stops waiting."""
    if not _slots.acquire(blocking=False):
        raise Busy("The server is busy with other analyses. Try again in a few seconds.")
    job = _analysis_workers.submit(partial(function, *args, **kwargs))
    job.add_done_callback(lambda _: _slots.release())
    return await asyncio.wrap_future(job)


def clean(v: Any) -> Any:
    """Convert numpy/pandas values to JSON-safe Python; NaN/inf/NaT become None."""
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    if isinstance(v, np.ndarray):
        return [clean(x) for x in v.tolist()]
    if v is None or v is pd.NaT:
        return None
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(v, (pd.Timestamp, datetime, date)):
        return v.isoformat()
    if isinstance(v, (pd.Timedelta,)):
        return str(v)
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v if isinstance(v, (str, int)) else str(v)


def safe_text(value: Any) -> str:
    """Plotly reads a small HTML subset in labels (including links); data must stay plain text."""
    return str(value).replace("<", "&lt;")


def safe_figure(node: Any, key: str = "") -> Any:
    """Apply `safe_text` to every label in a figure. Templates are written by this server and keep their tags."""
    if isinstance(node, dict):
        return {k: safe_figure(v, k) for k, v in node.items()}
    if isinstance(node, list):
        return [safe_figure(v, key) for v in node]
    return safe_text(node) if isinstance(node, str) and key not in ("hovertemplate", "texttemplate") else node


MAX_RATE_KEYS = 10_000


class RateLimiter:
    """Sliding one-minute window per key. In-memory, per process."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, per_minute: int) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= per_minute:
            return False
        q.append(now)
        if len(self._hits) > MAX_RATE_KEYS:  # bound memory: forget the half that has been idle longest
            for k in sorted(self._hits, key=lambda k: self._hits[k][-1] if self._hits[k] else 0)[: MAX_RATE_KEYS // 2]:
                del self._hits[k]
        return True


limiter = RateLimiter()
