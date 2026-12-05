"""Time and peak memory of a full EDAgent session on synthetic files near the upload limits.

    api/.venv/Scripts/python api/tests/measure_memory.py

Each file runs in its own process, so the peak belongs to that file alone (generating it happens in the
parent). The figure includes the in-process test client, and differs between Windows and the Linux server.
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd


def peak_mb() -> float:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in ("peak", "working", "a", "b", "c", "d", "e", "f")]
        counters = Counters(cb=ctypes.sizeof(Counters))
        kernel, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return counters.peak / 1e6
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e3 if sys.platform == "linux" else 1e6)


def tall() -> pd.DataFrame:
    rng, n = np.random.default_rng(0), 200_000
    units, price = rng.integers(1, 50, n), rng.choice([4.0, 12.5, 30.0], n)
    return pd.DataFrame({"Region": rng.choice(["North", "South", "East", "West"], n), "Product": rng.choice(list("ABCDEF"), n),
                         "Order Date": pd.Series(pd.Timestamp("2024-01-01") + pd.to_timedelta(rng.integers(0, 700, n), "D")).dt.date,
                         "Units": units, "Price": price, "Revenue": units * price, "Score": rng.integers(0, 101, n)})


def wide() -> pd.DataFrame:
    rng = np.random.default_rng(1)
    frame = pd.DataFrame(rng.integers(0, 100, (20_000, 120)), columns=[f"m{i}" for i in range(120)])
    frame.insert(0, "group", rng.choice(list("ABC"), len(frame)))
    return frame


FILES = {"tall": (tall, "Region", "Revenue", "Score"), "wide": (wide, "group", "m0", "m1")}


def run(name: str, path: str) -> None:
    os.environ.update(UPLOAD_RATE_PER_MIN="1000", CHAT_RATE_PER_MIN="1000", REPORT_RATE_PER_MIN="1000", GROQ_API_KEY="")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from fastapi.testclient import TestClient
    from app.main import app

    _, group, measure, other = FILES[name]
    raw = Path(path).read_bytes()
    client = TestClient(app)
    print(f"{name}: {len(raw) / 1048576:.1f} MiB upload, process before upload {peak_mb():.0f} MB")
    sid = ""

    def step(label, call):
        started = time.perf_counter()
        response = call()
        note = "" if response.status_code == 200 else f"  {response.status_code} {response.text[:200]}"
        print(f"  {label:<22}{time.perf_counter() - started:6.2f} s   peak {peak_mb():5.0f} MB{note}")
        return response

    uploaded = step("upload and profile", lambda: client.post("/api/sessions", files={"file": (f"{name}.csv", raw)}))
    if uploaded.status_code != 200:
        return
    sid = uploaded.json()["session_id"]
    base = f"/api/sessions/{sid}"
    step("global filter", lambda: client.post(f"{base}/filters", json={"filters": [{"column": measure, "op": "gt", "value": 1}]}))
    step("grouped bar", lambda: client.post(f"{base}/charts", json={"chart_type": "bar", "x": group, "y": measure}))
    step("scatter", lambda: client.post(f"{base}/charts", json={"chart_type": "scatter", "x": measure, "y": other}))
    step("chat: group average", lambda: client.post(f"{base}/chat", json={"question": f"average {measure} by {group}", "allow_ai": False}))
    step("chat: insights", lambda: client.post(f"{base}/chat", json={"question": "key insights", "allow_ai": False}))
    step("detailed report", lambda: client.post(f"{base}/report", json={"depth": "detailed"}))
    step("ZIP export", lambda: client.get(f"{base}/export/bundle.zip"))

    # Cleaning: a row-removing change, a new column, the history moves and the cleaned download.
    def change(label, *steps):
        found = step(f"preview {label}", lambda: client.post(f"{base}/transforms/preview", json={"steps": list(steps)}))
        if found.status_code != 200:
            return None
        body = {"preview_id": found.json()["preview_id"], "acknowledge": True}
        return step(f"apply {label}", lambda: client.post(f"{base}/transforms/apply", json=body)).json()

    def move(label, version):
        return step(label, lambda: client.post(f"{base}/transforms/{label}", json={"data_version": version, "confirm": True})).json()

    change("row removal", {"operation": "filter_rows", "params": {"filters": [{"column": measure, "op": "lt", "value": 5}], "action": "remove"}})
    state = change("new column", {"operation": "derive_column", "params": {"name": "total", "operation": "sum", "columns": [measure, other]}})
    state = move("undo", state["data_version"])
    state = move("redo", state["data_version"])
    step("cleaned CSV", lambda: client.get(f"{base}/export/cleaned.csv"))
    step("report on cleaned", lambda: client.post(f"{base}/report", json={"depth": "quick"}))
    move("reset", state["data_version"])
    print(f"  held by the session: {client.get('/api/health').json()['session_memory_mb']} MB of data")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        run(*sys.argv[1:])
    else:
        with tempfile.TemporaryDirectory() as folder:
            for name, (build, *_) in FILES.items():
                path = Path(folder) / f"{name}.csv"
                build().to_csv(path, index=False)
                subprocess.run([sys.executable, __file__, name, str(path)], check=True)
