"""Synthetic fixtures for EDAgent tests and the benchmark. No real records are used.

Each builder returns a DataFrame that tests also use as an independent oracle: expected values
are computed here with plain pandas, never with the application code under test.
"""

from __future__ import annotations

import random

import pandas as pd

STUDENTS = [
    "VISHESH KUMAR SHAH", "Vishwa Shah", "Aarav Mehta", "Aarav Mehta", "Priya Nair", "Priyanka Nair",
    "Mohammed Irfan Qureshi", "José Álvarez", "Riya D'Souza", "Karan Patel", "Kiran Patel", "Ananya Iyer",
    "Rohan Das", "Sneha Reddy", "Arjun Verma", "Meera Pillai", "Devansh Joshi", "Ishita Banerjee",
    "Farhan Ali", "Neha Kulkarni", "Siddharth Rao", "Tanvi Desai", "Yash Malhotra", "Pooja Menon",
    "Harsh Trivedi", "Aditi Ghosh", "Nikhil Bhatt", "Zoya Sheikh", "Omkar Sawant", "Lavanya Krishnan",
]


def students() -> pd.DataFrame:
    rng = random.Random(7)
    rows = []
    for i, name in enumerate(STUDENTS):
        quiz, midsem, project, endsem = rng.randint(2, 10), rng.randint(8, 30), rng.randint(10, 30), rng.randint(5, 30)
        if i == 0:  # a fixed target: strong exam, weak project
            quiz, midsem, project, endsem = 8, 27, 11, 25
        if i in (12, 26):  # missing assessments make the total unavailable
            project = None
        total = None if project is None else quiz + midsem + project + endsem
        rows.append({"Roll No": f"21CS{i + 1:03}", "Student Name": name, "Section": ("South", "North", "East")[i % 3],
                     "Gender": ("M", "F")[i % 2], "Quiz": quiz, "Midsem": midsem, "Project": project,
                     "Endsem": endsem, "Total": total, "Attendance": rng.randint(55, 100)})
    return pd.DataFrame(rows).astype({"Project": "Int64", "Total": "Int64"})


def sales() -> pd.DataFrame:
    rng = random.Random(11)
    products = {"Widget": 12.5, "Gadget": 30.0, "Doohickey": 4.0}
    rows = []
    for i in range(240):
        product = rng.choice(list(products))
        units = rng.randint(1, 40)
        region = ("North", "South", "East", "West")[i % 4]
        rows.append({"Order ID": f"SO-{1000 + i}", "Order Date": f"2025-{i // 20 + 1:02}-{(i % 20) + 1:02}",
                     "Region": region, "Product": product,
                     "Customer": rng.choice(["Acme Corp", "Globex", "Initech", "Umbrella Ltd", "Stark Industries"]),
                     "Units": units, "Unit Price": products[product], "Revenue": round(units * products[product], 2)})
    return pd.DataFrame(rows)


def sensors() -> pd.DataFrame:
    rng = random.Random(3)
    days = pd.date_range("2025-01-01", "2025-06-30", freq="D")
    rows = []
    for n, day in enumerate(days):
        for station in ("Alpha", "Beta"):
            warmth = 10 + n * 0.12 + (3 if station == "Beta" else 0) + rng.uniform(-2, 2)
            humidity = None if station == "Beta" and n % 4 == 0 else round(rng.uniform(30, 90), 1)
            rows.append({"Reading Date": day.date().isoformat(), "Station": station,
                         "Temperature": round(warmth, 2), "Humidity": humidity})
    return pd.DataFrame(rows)


def flowers() -> pd.DataFrame:
    """A small classification-style table with a clear class signal."""
    rng = random.Random(5)
    rows = []
    for species, (petal, sepal) in {"setosa": (1.5, 5.0), "versicolor": (4.3, 5.9), "virginica": (5.6, 6.6)}.items():
        for _ in range(40):
            length = round(rng.gauss(petal, 0.25), 2)
            rows.append({"petal_length": length, "petal_width": round(length * 0.33 + rng.gauss(0, 0.08), 2),
                         "sepal_length": round(rng.gauss(sepal, 0.35), 2), "sepal_width": round(rng.gauss(3.1, 0.35), 2),
                         "species": species})
    return pd.DataFrame(rows)


DATASETS = {"students": students, "sales": sales, "sensors": sensors, "flowers": flowers}


def csv_bytes(name: str) -> bytes:
    return DATASETS[name]().to_csv(index=False).encode()
