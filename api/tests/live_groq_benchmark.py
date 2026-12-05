"""Opt-in: compare the Groq planner models on questions the local planner cannot read.

    api/.venv/Scripts/python api/tests/live_groq_benchmark.py            # all supported models
    api/.venv/Scripts/python api/tests/live_groq_benchmark.py --local    # no network: which cases need AI

Uses the key in the ignored api/.env and synthetic data only, and spaces its requests to stay
within the free per-minute token allowance. Expected values come from pandas, never from the
application. A case passes only when the numbers or the chart specification are right; for the
unsupported ones, when nothing is computed and presented as the answer.
"""

import json
import os
import sys
import time
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(API_DIR), str(API_DIR / "tests")]
os.environ.update(UPLOAD_RATE_PER_MIN="1000", CHAT_RATE_PER_MIN="1000", PROVIDER_RATE_PER_MIN="1000", MAX_SESSIONS="100")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(API_DIR / ".env")

import logging  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.providers import Groq  # noqa: E402
from datasets import csv_bytes, flowers, sales, sensors, students  # noqa: E402

PAUSE_SECONDS = 35  # one round asks each model once; a planning request is a few thousand tokens
S, SA, SE, FL = students(), sales(), sensors(), flowers()


def numbers(reply) -> list[float]:
    results = [reply.get("result") or {}, *reply.get("more_results", [])]
    values = []
    for result in results:
        rows = (result.get("table") or {}).get("rows", [])
        values += [v for row in rows for v in row.values() if isinstance(v, (int, float))]
        values += [v for v in (result.get("facts") or {}).values() if isinstance(v, (int, float))]
    return values


def has(*expected):
    return lambda reply: reply.get("type") == "answer" and all(
        any(abs(v - e) <= max(0.01, abs(e) * 1e-4) for v in numbers(reply)) for e in expected)


def top_row(label, value):
    """The leading group and its value."""
    return lambda reply: reply.get("type") == "answer" and has(value)(reply) and \
        str(label) in json.dumps((reply["result"].get("table") or {}).get("rows", [])[:1])


def charted(**wanted):
    def check(reply):
        if reply.get("type") != "answer":
            return False
        params = reply["plan"].get("params") or reply["plan"]["steps"][-1]["params"]
        return all(params.get(k) == v for k, v in wanted.items())
    return check


def not_answered(reply):
    return reply.get("type") in ("decline", "clarify")


revenue = SA.groupby("Product").Revenue.sum()
petals = FL.groupby("species").petal_length.mean()
CASES = [
    ("students", "I'd like the mean Total, counting only people who showed up more than 85 percent of the time",
     has(float(S[S.Attendance > 85].Total.mean()))),
    ("sales", "Which of our products brought in the largest amount of money overall?",
     top_row(revenue.idxmax(), float(revenue.max()))),
    ("sensors", "On a typical day, how warm was it at the Beta station? Use the arithmetic average.",
     has(float(SE[SE.Station == "Beta"].Temperature.mean()))),
    ("flowers", "Which kind of flower tends to have the longest petals on average?",
     top_row(petals.idxmax(), float(petals.max()))),
    ("students", "How many pupils sit in each of the teaching groups?",
     has(*(float(n) for n in S.Section.value_counts()))),
    ("students", "Name the three weakest performers on the final exam",
     has(*(float(v) for v in S.Endsem.dropna().nsmallest(3)))),
    ("sales", "Draw me how much money each product made, as columns",
     charted(chart_type="bar", x="Product", y="Revenue", agg="sum")),
    ("sensors", "Is dampness linked to how hot it gets?",
     has(float(SE[["Humidity", "Temperature"]].corr().iloc[0, 1]))),
    ("students", "Show me a picture of the spread of the mid-term results", charted(chart_type="histogram", x="Midsem")),
    ("sales", "Among the purchases Globex made, what was the single biggest takings figure?",
     has(float(SA[SA.Customer == "Globex"].Revenue.max()))),
    ("sales", "Give me both the typical (median) quantity and the biggest quantity bought in one go",
     has(float(SA.Units.median()), float(SA.Units.max()))),
    ("students", "Which pupils are likely to fail next term?", not_answered),
    ("sales", "What was our profit margin on gizmos last year?", not_answered),
]


def main() -> None:
    logging.disable(logging.CRITICAL)
    client = TestClient(app)

    def ask(dataset, question, model=None):
        sid = client.post("/api/sessions", files={"file": (f"{dataset}.csv", csv_bytes(dataset))}).json()["session_id"]
        headers = {"X-LLM-Provider": "groq", "X-LLM-Model": model} if model else {}
        response = client.post(f"/api/sessions/{sid}/chat", headers=headers,
                               json={"question": question, "allow_ai": bool(model)})
        client.delete(f"/api/sessions/{sid}")
        return response.status_code, response.json()

    needs_ai = []
    for dataset, question, check in CASES:
        _, reply = ask(dataset, question)
        local = reply.get("message", "").startswith("Local chat couldn't turn this question")
        print(f"{'needs AI' if local else 'local ' + ('pass' if check(reply) else 'FAIL'):10}  {question}")
        if local:
            needs_ai.append((dataset, question, check))
    if "--local" in sys.argv:
        return
    if not settings.server_key("groq"):
        raise SystemExit("Set GROQ_API_KEY in api/.env to run the live comparison.")

    models = [m for m in sys.argv[1:] if not m.startswith("--")] or list(Groq.MODELS)
    scores = {m: {"passed": 0, "wrong": 0, "errors": 0, "seconds": 0.0} for m in models}
    for dataset, question, check in needs_ai:
        print(f"\n{question}")
        for model in models:
            for attempt in range(3):
                started = time.perf_counter()
                status, reply = ask(dataset, question, model)
                elapsed = time.perf_counter() - started
                if "rate" not in json.dumps(reply.get("error", reply.get("message", ""))).lower() or status == 200 and reply.get("type") != "error":
                    break
                time.sleep(60)
            score = scores[model]
            score["seconds"] += elapsed
            if status != 200 or reply.get("type") == "error":
                score["errors"] += 1
                outcome = f"error {status}: {str(reply.get('error') or reply.get('message'))[:120]}"
            elif check(reply):
                score["passed"] += 1
                outcome = "pass"
            else:
                score["wrong"] += reply.get("type") == "answer"
                outcome = f"{reply.get('type')}: {str(reply.get('plan') or reply.get('message'))[:200]}"
            print(f"  {model:22} {elapsed:5.1f} s  {outcome}")
        time.sleep(PAUSE_SECONDS)

    print(f"\n{len(needs_ai)} cases needed AI")
    for model, score in scores.items():
        print(f"{model:22} passed {score['passed']:2}/{len(needs_ai)}  wrong answers {score['wrong']}  "
              f"errors {score['errors']}  mean {score['seconds'] / max(1, len(needs_ai)):.1f} s")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
