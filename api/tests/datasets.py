"""Synthetic fixtures for EDAgent tests and the benchmark. No real records are used.

Each builder returns a DataFrame that tests also use as an independent oracle: expected values
are computed here with plain pandas, never with the application code under test.
"""

from __future__ import annotations

import random

import pandas as pd

STUDENTS = [
    "VELORA KUMAR FENWICK", "Vidya Fenwick", "Aarav Mehta", "Aarav Mehta", "Priya Nair", "Priyanka Nair",
    "Mohammed Irfan Qureshi", "José Álvarez", "Riya D'Souza", "Karan Patel", "Kiran Patel", "Ananya Iyer",
    "Rohan Das", "Sneha Reddy", "Arjun Verma", "Meera Pillai", "Devansh Joshi", "Ishita Banerjee",
    "Farhan Ali", "Neha Kulkarni", "Siddharth Rao", "Tanvi Desai", "Yash Malhotra", "Pooja Menon",
    "Harsh Thornbury", "Aditi Ghosh", "Nikhil Bhatt", "Zoya Sheikh", "Omkar Sawant", "Lavanya Krishnan",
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


def transactions() -> pd.DataFrame:
    """Bank-style ledger: signed amounts, so "largest withdrawal" and "below zero" are meaningful."""
    rng = random.Random(21)
    days = sorted(rng.randrange(365) for _ in range(300))
    ranges = {"Deposit": (100, 5000), "Withdrawal": (-3000, -20), "Fee": (-50, -5), "Refund": (5, 200)}
    rows = []
    for i, day in enumerate(days):
        category = rng.choices(list(ranges), weights=(5, 4, 2, 1))[0]
        rows.append({"Txn ID": f"TX-{i + 1:04}", "Date": (pd.Timestamp("2025-01-01") + pd.Timedelta(days=day)).date().isoformat(),
                     "Branch": rng.choice(["Harbour", "Uptown", "Midtown", "Airport"]),
                     "Account": rng.choice(["Savings", "Current", "Business"]), "Category": category,
                     "Amount": round(rng.uniform(*ranges[category]), 2), "Channel": rng.choice(["Online", "ATM", "Counter"])})
    return pd.DataFrame(rows)


def tickets() -> pd.DataFrame:
    """Support operations log: open tickets have no closing time, and some were never rated."""
    rng = random.Random(33)
    slower = {"Network": 1.0, "Desktop": 0.6, "Database": 1.8, "Security": 1.3}
    rows = []
    for i in range(220):
        team = rng.choices(list(slower), weights=(4, 5, 2, 3))[0]
        priority = rng.choices(["Low", "Medium", "High", "Critical"], weights=(3, 4, 2, 1))[0]
        opened = pd.Timestamp("2025-03-01") + pd.Timedelta(days=rng.randrange(184))
        still_open = rng.random() < 0.12
        rows.append({"Ticket ID": f"T-{1001 + i}", "Opened": opened.date().isoformat(), "Priority": priority, "Team": team,
                     "Hours To Close": None if still_open else round(rng.uniform(1, 60) * slower[team], 1),
                     "Reopened": "Yes" if rng.random() < 0.2 else "No",
                     "Rating": None if still_open or rng.random() < 0.1 else rng.randint(1, 5)})
    return pd.DataFrame(rows).astype({"Rating": "Int64"})


def survey() -> pd.DataFrame:
    """Categorical survey with skipped answers."""
    rng = random.Random(44)
    spend = {"Free": (0, 5), "Plus": (8, 30), "Pro": (25, 80)}
    rows = []
    for i in range(160):
        plan = rng.choices(list(spend), weights=(5, 3, 2))[0]
        score = None if rng.random() < 0.08 else min(5, max(1, rng.randint(1, 4) + (plan != "Free")))
        rows.append({"Respondent": f"R{i + 1:03}", "Age Group": rng.choice(["18-24", "25-34", "35-44", "45+"]),
                     "City": rng.choice(["Lakewood", "Rivertown", "Hillcrest"]), "Plan": plan, "Satisfaction": score,
                     "Recommend": "Yes" if (score or 3) + rng.uniform(-1.5, 1.5) > 3 else "No",
                     "Monthly Spend": round(rng.uniform(*spend[plan]), 2)})
    return pd.DataFrame(rows).astype({"Satisfaction": "Int64"})


def shop() -> pd.DataFrame:
    """Abbreviated, unfamiliar column names and coded categories."""
    rng = random.Random(55)
    rows = []
    for i in range(180):
        qty = rng.randint(1, 25)
        discount = rng.choice([0, 0, 5, 10, 15, 20])
        rows.append({"ord_dt": (pd.Timestamp("2024-07-01") + pd.Timedelta(days=i * 2)).date().isoformat(),
                     "cust_seg": rng.choice(["RTL", "WHL", "ONL"]), "rgn_cd": rng.choice(["N1", "S2", "E3"]),
                     "qty": qty, "disc_pct": discount, "amt_ttl": round(qty * rng.uniform(3, 40) * (1 - discount / 100), 2)})
    return pd.DataFrame(rows)


DATASETS = {"students": students, "sales": sales, "sensors": sensors, "flowers": flowers,
            "transactions": transactions, "tickets": tickets, "survey": survey, "shop": shop}


def csv_bytes(name: str) -> bytes:
    return DATASETS[name]().to_csv(index=False).encode()
