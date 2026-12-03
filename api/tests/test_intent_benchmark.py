"""Local-language benchmark across six synthetic schemas and 20 question forms."""

import asyncio
import statistics

import pandas as pd
import pytest

from app.chat import answer
from app.profile import build_overview

DOMAINS = [
    ("Customer Name", "Revenue"), ("Student Name", "Score"), ("Station Name", "Temperature"),
    ("Respondent Name", "Rating"), ("Product Name", "Weight"), ("Store Name", "Footfall"),
]

# Each case also specifies a computed check. The same small payload gives a hand-checkable
# reference for each schema without treating templates as a live-provider accuracy benchmark.
QUESTIONS = [
    ("Dataset overview", "overview", "facts", "rows", 5),
    ("Summarize the dataset", "overview", "facts", "columns", 5),
    ("Which columns have the most missing values?", "missingness", "table", "missing", 1),
    ("Show missingness", "missingness", "table", "missing_percent", 20),
    ("How many rows?", "aggregate", "table", "value", 5),
    ("Describe {metric}", "describe_column", "facts", "median", 6),
    ("Sum {metric}", "aggregate", "table", "value", 22),
    ("Mean {metric}", "aggregate", "table", "value", 5.5),
    ("Minimum {metric}", "aggregate", "table", "value", 2),
    ("Maximum {metric}", "aggregate", "table", "value", 8),
    ("Standard deviation {metric}", "aggregate", "table", "value", statistics.stdev([2, 4, 8, 8])),
    ("Count valid {metric}", "aggregate", "table", "value", 4),
    ("Count distinct {metric}", "aggregate", "table", "value", 3),
    ("Count missing {metric}", "aggregate", "table", "value", 1),
    ("Average {metric} by Category", "group_aggregate", "table", "value", 5.5),
    ("Show a histogram of {metric}", "chart", "facts", "rows_used", 4),
    ("Top 1 by {metric}", "rank", "table", "rank", 1),
    ("Bottom 2 by {metric}", "rank", "table", "rank", 1),
    ("How does Ali Moss compare with peers?", "compare_entity", "table", "percentile", 12.5),
    ("Show monthly trend of {metric} by Date", "chart", "facts", "rows_total", 5),
]


@pytest.fixture(scope="module", params=DOMAINS, ids=[col for _, col in DOMAINS])
def domain(request):
    label, metric = request.param
    df = pd.DataFrame({label: ["Ali Zed Moss", "Elena Banks", "Victor Singh", "Nia Beal", "Iris Corn"],
                       "Record ID": ["01", "02", "03", "04", "05"], metric: [2., 4., 8., None, 8.],
                       "Category": ["A", "A", "A", "B", "A"],
                       "Date": pd.date_range("2026-01-01", periods=5, freq="20D")})
    # Category A has a mean of 5.5. A one-row group with a missing measurement remains null.
    return df, build_overview(df), metric


@pytest.mark.parametrize("question,operation,result_type,field,expected", QUESTIONS, ids=[q[0] for q in QUESTIONS])
def test_local_question_benchmark(domain, question, operation, result_type, field, expected):
    df, overview, metric = domain
    reply = asyncio.run(answer(question.format(metric=metric), "synthetic.csv", df, overview, [], None, allow_ai=False))
    assert reply["type"] == "answer", reply
    assert reply["provider"] == "local"
    result = reply["result"]
    assert result["operation"] == operation
    section = result[result_type]
    value = (section["rows"][0] if result_type == "table" else section)[field]
    assert value == pytest.approx(expected)
    assert result["evidence"]["search_complete"]
