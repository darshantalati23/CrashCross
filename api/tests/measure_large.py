"""Ways of handling a table far beyond the upload limits: synthetic, 248,810 rows x 191 columns.

    api/.venv/Scripts/python api/tests/measure_large.py

It writes a file of about 370 MB (and briefly a database of about 510 MB) to a temporary folder, then measures each
approach in its own process. No research data is read. Peak memory needs psutil, a development-only dependency.
"""

import csv
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time

import numpy as np
import pandas as pd
import psutil

HERE = os.environ.get("MEASURE_DIR", "")  # set for the child processes
PATH = os.path.join(HERE, "wide.csv")
ROWS, SAMPLE = 248_810, 248_810 // 4
WANTED = ["text_0", "text_1", "date_0", "float_0", "float_1"] + [f"code_{i}" for i in range(15)]


def build() -> None:
    rng = np.random.default_rng(0)
    labels = np.array([f"category {i:02d} label" for i in range(20)])
    parts = []
    for start in range(0, ROWS, 25_000):
        n = min(25_000, ROWS - start)
        data = {f"code_{i}": rng.integers(0, 40, n) for i in range(110)}
        data |= {f"text_{i}": labels[rng.integers(0, 4 + i % 17, n)] for i in range(50)}
        data |= {f"float_{i}": rng.normal(100, 20, n).round(3) for i in range(15)}
        data |= {f"date_{i}": (np.datetime64("2020-01-01") + rng.integers(0, 1500, n)).astype(str) for i in range(8)}
        data |= {f"id_{i}": [f"R{start + k:08d}{i}" for k in range(n)] for i in range(8)}
        pd.DataFrame(data).to_csv(PATH, mode="a", header=start == 0, index=False)
        parts.append(n)
    assert sum(parts) == ROWS


def as_text(nrows):
    """How EDAgent reads a delimited file today: every cell as text before lossless conversion."""
    return pd.read_csv(PATH, dtype=str, keep_default_na=False, na_values=[""], nrows=nrows)


def typed():
    kinds = {f"text_{i}": "category" for i in range(50)} | {f"date_{i}": "category" for i in range(8)}
    return pd.read_csv(PATH, dtype=kinds)


def chosen():
    return pd.read_csv(PATH, usecols=WANTED, dtype={"text_0": "category", "text_1": "category"})


def chunked():
    total = None
    for chunk in pd.read_csv(PATH, usecols=["text_0", "float_0"], chunksize=25_000):
        part = chunk.groupby("text_0")["float_0"].agg(["sum", "count"])
        total = part if total is None else total.add(part, fill_value=0)
    return total


def sqlite_load():
    database = os.path.join(HERE, "wide.db")
    if os.path.exists(database):
        os.remove(database)
    connection = sqlite3.connect(database)
    with open(PATH, newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        kind = {"code": "INTEGER", "float": "REAL"}
        connection.execute("create table t (%s)" % ", ".join(f'"{h}" {kind.get(h.split("_")[0], "TEXT")}' for h in header))
        connection.executemany("insert into t values (%s)" % ",".join("?" * len(header)), reader)
    connection.commit()
    started = time.perf_counter()
    groups = connection.execute("select text_0, avg(float_0), count(*) from t group by text_0").fetchall()
    query = time.perf_counter() - started
    connection.close()
    size = os.path.getsize(database) / 1e6
    os.remove(database)
    return {"groups": len(groups), "group_query_s": round(query, 2), "database_mb": round(size)}


CASES = {"read all columns as text, first quarter of the rows": lambda: as_text(SAMPLE),
         "read all columns with types and categories": typed,
         "read 20 chosen columns": chosen,
         "group one measure in chunks (2 columns)": chunked,
         "load into on-disk SQLite, then group": sqlite_load}

def peak_mb() -> int:
    info = psutil.Process().memory_info()
    return round(getattr(info, "peak_wset", info.rss) / 1e6)


def measure(name: str) -> None:
    started = time.perf_counter()
    result = CASES[name]()
    out = {"seconds": round(time.perf_counter() - started, 1), "peak_mb": peak_mb()}
    if isinstance(result, pd.DataFrame) and len(result) > 100:
        out["frame_mb"] = round(result.memory_usage(deep=True).sum() / 1e6)
    elif isinstance(result, dict):
        out |= result
    print(json.dumps(out))


def main() -> None:
    global PATH, HERE
    with tempfile.TemporaryDirectory() as folder:
        HERE, PATH = folder, os.path.join(folder, "wide.csv")
        build()
        print(f"file: {os.path.getsize(PATH) / 1e6:.0f} MB, {ROWS:,} rows x {len(pd.read_csv(PATH, nrows=1).columns)} columns")
        for name in CASES:
            done = subprocess.run([sys.executable, __file__, name], capture_output=True, text=True, timeout=600,
                                  env={**os.environ, "MEASURE_DIR": folder})
            print(f"{name:52} {done.stdout.strip() or done.stderr[-300:]}", flush=True)


if __name__ == "__main__":
    measure(sys.argv[1]) if len(sys.argv) > 1 else main()
