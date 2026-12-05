"""Opt-in: open every catalogue dataset from its real source and check what the catalogue promises.

    api/.venv/Scripts/python api/tests/live_library_smoke.py

Run it after adding or changing a catalogue entry. For each dataset it downloads (approved hosts
only), verifies the pinned hash and shape through the API, asks every example question without AI,
builds both reports, and prints load times and the table's size in memory.
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for name in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY", "GROQ_API_KEY"):
    os.environ[name] = ""
os.environ["UPLOAD_RATE_PER_MIN"] = os.environ["CHAT_RATE_PER_MIN"] = os.environ["REPORT_RATE_PER_MIN"] = "1000"

from fastapi.testclient import TestClient  # noqa: E402

from app import library  # noqa: E402
from app.main import app  # noqa: E402
from app.sessions import store  # noqa: E402


def timed(call):
    started = time.perf_counter()
    result = call()
    return result, time.perf_counter() - started


def main() -> int:
    client, failures = TestClient(app), []
    for dataset_id, entry in library.catalogue().items():
        library._cache.clear()
        opened, first = timed(lambda: client.post(f"/api/library/{dataset_id}/sessions"))
        if opened.status_code != 200:
            failures.append(f"{dataset_id}: {opened.json()['error']['message']}")
            continue
        session = opened.json()
        sid, path = session["session_id"], f"/api/sessions/{session['session_id']}"
        _, again = timed(lambda: client.post(f"/api/library/{dataset_id}/sessions"))
        shape = session["overview"]
        print(f"{dataset_id}: {shape['rows']} x {shape['columns']}, {entry['bytes']:,} B, table {store.get(sid).frame_bytes / 1e6:.2f} MB, "
              f"loaded in {first:.2f} s, from memory {again:.2f} s")
        for question in entry["questions"]:
            reply = client.post(path + "/chat", json={"question": question}).json()
            if reply["type"] != "answer":
                failures.append(f"{dataset_id}: '{question}' was not answered ({reply.get('message')})")
        for depth in ("quick", "detailed"):
            report, seconds = timed(lambda: client.post(path + "/report", json={"depth": depth}))
            if report.status_code != 200 or entry["sha256"] not in report.text:
                failures.append(f"{dataset_id}: the {depth} report failed")
            print(f"  {depth} report: {len(report.text):,} characters in {seconds:.2f} s")
        client.delete(path)
    print("\n".join(["FAILURES:", *failures]) if failures else "All catalogue datasets loaded, answered their questions and reported.")
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
