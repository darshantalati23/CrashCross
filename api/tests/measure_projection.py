"""Measure the live import and analysis pipeline on synthetic extracts in separate processes."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from time import perf_counter

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.main import _open_session
from app.charts import draw_chart
from app.operations import run_operation
from app.scope import build
from app.sessions import store


def csv_bytes(rows, width):
    # Repeated labels and measurements keep the fixture small but require scanning every row.
    names = ",".join(["Group", "Amount", *[f"Measure{i}" for i in range(width - 2)]]) if width > 1 else "Amount"
    prefix = [f"{'ABC'[i % 3]}," if width > 1 else "" for i in range(291)]
    data = "\n".join(f"{label}{i % 97 + 1}" + ",1" * (width - 2) for i, label in enumerate(prefix)) + "\n"
    cycles, tail = divmod(rows, 291)
    return names.encode() + b"\n" + data.encode() * cycles + "\n".join(data.splitlines()[:tail]).encode()


async def measure(rows, width, mode, concurrent):
    raw = csv_bytes(rows, width)

    async def read():
        return raw

    started = perf_counter()
    sessions = await asyncio.gather(*(_open_session("fixture.csv", read, projected=mode == "selected") for _ in range(concurrent)))
    uploaded = perf_counter() - started
    session = sessions[-1]
    assert session.overview["rows"] == rows
    filters = [{"column": "Amount", "op": "gt", "value": 40}]
    started = perf_counter()
    scope = build(session.df, session.overview, filters)
    filtered = perf_counter() - started
    started = perf_counter()
    group = "Group" if width > 1 else "Amount"
    grouped = run_operation("group_aggregate", session.df, session.overview,
                            {"group_by": group, "target": "Amount", "agg": "mean", "filters": filters, "top_n": 50})
    grouped_at = perf_counter() - started
    started = perf_counter()
    spec = {"chart_type": "bar", "x": group, "y": "Amount", "agg": "mean"} if width > 1 else {"chart_type": "histogram", "x": group}
    chart = draw_chart(session.df, session.overview, spec, scope)
    chart_at = perf_counter() - started
    assert chart["rows_total"] == scope["rows"] and grouped["table"]["rows"]
    measured = psutil.Process().memory_info()
    print(json.dumps(dict(rows=rows, columns=width, mode=mode, concurrent=concurrent, csv_mb=round(len(raw) / 1e6, 2),
                          import_and_profile_s=round(uploaded, 2), filter_and_profile_s=round(filtered, 2),
                          group_s=round(grouped_at, 2), chart_s=round(chart_at, 2), retained=len(store),
                          retained_mb=round(store.memory_mb(), 1), peak_mb=round(getattr(measured, "peak_wset", measured.rss) / 1e6))))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        rows, width, mode, concurrent = sys.argv[1:]
        asyncio.run(measure(int(rows), int(width), mode, int(concurrent)))
    else:
        for rows, width, mode, concurrent in (
            (200_000, 7, "standard", 1), (248_810, 5, "selected", 1), (500_000, 3, "selected", 1),
            (750_000, 2, "selected", 1), (1_000_000, 1, "selected", 1), (200_000, 7, "standard", 3),
        ):
            subprocess.run([sys.executable, __file__, str(rows), str(width), mode, str(concurrent)], check=True, timeout=120)
