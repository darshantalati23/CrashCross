"""Development question set for analytical intent: does an answer apply everything the question asked?

    api/.venv/Scripts/python api/tests/devset.py [-v]

Unlike the older sets, every turn is classified, so a confidently wrong reply is counted apart from
a safe miss (a clarification or refusal):

    correct  the expected figures are present and attached to the right rows or groups
    missed   no answer was given although one was possible
    WRONG    an answer was given that drops, reverses or invents part of the question

Expected values come from plain pandas on the synthetic fixtures. This set is used while developing,
so its score is not evidence about unseen wording.
"""

from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

if __name__ == "__main__":  # pytest gets the same settings from conftest.py
    os.environ.update({"UPLOAD_RATE_PER_MIN": "100000", "CHAT_RATE_PER_MIN": "100000", "MAX_SESSIONS": "500",
                       "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "", "XAI_API_KEY": "", "GROQ_API_KEY": ""})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd
from fastapi.testclient import TestClient

from app.main import app
from datasets import DATASETS, csv_bytes

S, SA, SE = (DATASETS[name]() for name in ("students", "sales", "sensors"))
TX, TK, SV, SH = (DATASETS[name]() for name in ("transactions", "tickets", "survey", "shop"))
SA_MONTH, TX_MONTH = pd.to_datetime(SA["Order Date"]).dt.month, pd.to_datetime(TX["Date"]).dt.month


def T(say, **expect):
    return (say, expect)


def C(dataset, *turns):
    return (dataset, turns)


def by(frame, group, column, how="sum"):
    return getattr(frame.groupby(group)[column], how)()


def ranked(series, n, ascending=False):
    return list(series.sort_values(ascending=ascending).head(n).index)


def groups(series, **extra):
    """Every group of `series` must appear beside its value, and `absent` labels must not."""
    return {"groups": {str(k): float(v) for k, v in series.items()}, **extra}


def refuse():
    return {"refuse": True}


REGION_REVENUE = by(SA, "Region", "Revenue")
CUSTOMER_REVENUE = by(SA, "Customer", "Revenue")
NOT_EAST = SA[SA.Region != "East"]
OPEN = TK[TK["Hours To Close"].isna()]
BUSY_CUSTOMERS = CUSTOMER_REVENUE[CUSTOMER_REVENUE > CUSTOMER_REVENUE.median()]
BIG_REGIONS = SA.Region.value_counts()[lambda counts: counts >= 60]
SLOW_TEAMS = by(TK, "Team", "Hours To Close", "mean")[lambda means: means > 35]
CHEAP = int(round(CUSTOMER_REVENUE.median()))

CASES = [
    # --- negation and exclusion -------------------------------------------------------------------
    C("sales", T("average Revenue excluding the East region", value=NOT_EAST.Revenue.mean())),
    C("sales", T("total Units for all products except Widget", value=SA[SA.Product != "Widget"].Units.sum())),
    C("sales", T("how many orders are not from Globex?", count=int((SA.Customer != "Globex").sum()))),
    C("students", T("average Total for students not in the South section", value=S[S.Section != "South"].Total.mean())),
    C("transactions", T("sum of Amount for everything but Fee transactions", value=TX[TX.Category != "Fee"].Amount.sum())),
    C("tickets", T("average Hours To Close for tickets that aren't Low priority", value=TK[TK.Priority != "Low"]["Hours To Close"].mean())),
    C("survey", T("mean Satisfaction without the Free plan", value=SV[SV.Plan != "Free"].Satisfaction.mean())),
    C("transactions", T("count transactions outside the Airport branch", count=int((TX.Branch != "Airport").sum()))),
    C("sales", T("total revenue by region leaving out North",
                 **groups(REGION_REVENUE.drop("North"), absent=["North"]))),
    C("tickets", T("number of tickets per team, ignoring the Security team",
                   **groups(TK[TK.Team != "Security"].Team.value_counts(), absent=["Security"]))),
    C("sales", T("sum of Revenue for orders neither from North nor South",
                 value=SA[~SA.Region.isin(["North", "South"])].Revenue.sum())),

    # --- inclusive and exclusive bounds ------------------------------------------------------------
    C("students", T("how many students have Total at least 62?", count=int((S.Total >= 62).sum()))),
    C("students", T("how many students have Total more than 62?", count=int((S.Total > 62).sum()))),
    C("students", T("number of students with Attendance no more than 70", count=int((S.Attendance <= 70).sum()))),
    C("students", T("how many scored below 15 in Midsem", count=int((S.Midsem < 15).sum()))),
    C("sales", T("count orders with Units between 10 and 20 inclusive", count=int(SA.Units.between(10, 20).sum()))),
    C("transactions", T("how many transactions have Amount under 0?", count=int((TX.Amount < 0).sum()))),
    C("tickets", T("how many tickets took over 48 hours to close", count=int((TK["Hours To Close"] > 48).sum()))),
    C("students", T("count students with Quiz of 5 or less", count=int((S.Quiz <= 5).sum()))),
    C("students", T("count students with Quiz 5 or more", count=int((S.Quiz >= 5).sum()))),
    C("sales", T("how many orders have Revenue of at least 500 and Units below 30?",
                 count=int(((SA.Revenue >= 500) & (SA.Units < 30)).sum()))),
    C("sales", T("average Revenue for orders with Units not exceeding 10", value=SA[SA.Units <= 10].Revenue.mean())),
    C("students", T("how many students have Attendance from 60 up to 80?", count=int(S.Attendance.between(60, 80).sum()))),
    C("survey", T("how many respondents spend more than 20 a month?", count=int((SV["Monthly Spend"] > 20).sum()))),

    # --- boolean combinations ----------------------------------------------------------------------
    C("sales", T("how many orders are from North or East?", count=int(SA.Region.isin(["North", "East"]).sum()))),
    C("sales", T("total Revenue for Widget or Gadget in the West region",
                 value=SA[SA.Product.isin(["Widget", "Gadget"]) & (SA.Region == "West")].Revenue.sum())),
    C("tickets", T("how many High or Critical tickets were reopened?",
                   count=int((TK.Priority.isin(["High", "Critical"]) & (TK.Reopened == "Yes")).sum()))),
    C("transactions", T("count Online transactions with Amount above 1000",
                        count=int(((TX.Channel == "Online") & (TX.Amount > 1000)).sum()))),
    C("students", T("how many students are in the North section or have Total above 70?",
                    count=int(((S.Section == "North") | (S.Total > 70).fillna(False)).sum()))),
    C("sales", T("count orders where Region is East and Product is Gadget",
                 count=int(((SA.Region == "East") & (SA.Product == "Gadget")).sum()))),
    C("tickets", T("how many tickets are either Critical or took more than 80 hours?",
                   count=int(((TK.Priority == "Critical") | (TK["Hours To Close"] > 80)).sum()))),
    C("transactions", T("total Amount from Online or ATM transactions at the Harbour branch, excluding fees",
                        value=TX[TX.Channel.isin(["Online", "ATM"]) & (TX.Branch == "Harbour") & (TX.Category != "Fee")].Amount.sum())),

    # --- aggregate, then rank ----------------------------------------------------------------------
    C("sales", T("top 3 customers by total revenue", top=ranked(CUSTOMER_REVENUE, 3), value=CUSTOMER_REVENUE.max())),
    C("sales", T("which region has the highest average Units?", top=ranked(by(SA, "Region", "Units", "mean"), 1))),
    C("sales", T("bottom 2 products by total units", top=ranked(by(SA, "Product", "Units"), 2, True))),
    C("transactions", T("which branch had the largest total deposit amount?",
                        top=ranked(by(TX[TX.Category == "Deposit"], "Branch", "Amount"), 1))),
    C("tickets", T("which team has the most tickets?", top=ranked(TK.Team.value_counts(), 1))),
    C("tickets", T("which team closes tickets fastest on average?", top=ranked(by(TK, "Team", "Hours To Close", "mean"), 1, True))),
    C("survey", T("which city has the lowest average satisfaction?", top=ranked(by(SV, "City", "Satisfaction", "mean"), 1, True))),
    C("shop", T("top 2 cust_seg by total amt_ttl", top=ranked(by(SH, "cust_seg", "amt_ttl"), 2))),
    C("sales", T("rank the customers by average units, smallest first", top=ranked(by(SA, "Customer", "Units", "mean"), 5, True))),
    C("sales", T("who are our two biggest customers by revenue?", top=ranked(CUSTOMER_REVENUE, 2))),
    C("sales", T("top 3 customers by total revenue in the East",
                 top=ranked(by(SA[SA.Region == "East"], "Customer", "Revenue"), 3))),
    C("sales", T("top 2 products by number of orders outside the West", top=ranked(SA[SA.Region != "West"].Product.value_counts(), 2))),

    # --- thresholds on aggregates -------------------------------------------------------------------
    C("sales", T(f"which customers have total revenue above {CHEAP}?",
                 **groups(BUSY_CUSTOMERS, absent=list(CUSTOMER_REVENUE.drop(BUSY_CUSTOMERS.index).index)))),
    C("sales", T("list regions with at least 60 orders",
                 **groups(BIG_REGIONS, absent=list(SA.Region.value_counts().drop(BIG_REGIONS.index).index)))),
    C("tickets", T("teams whose average Hours To Close is over 35",
                   **groups(SLOW_TEAMS, absent=list(set(TK.Team) - set(SLOW_TEAMS.index))))),

    # --- dates and periods ---------------------------------------------------------------------------
    C("sales", T("total Revenue in March 2025", value=SA[SA_MONTH == 3].Revenue.sum())),
    C("sales", T("total revenue between 2025-03-01 and 2025-05-31", value=SA[SA_MONTH.between(3, 5)].Revenue.sum())),
    C("sales", T("how many orders were placed after June 2025?", count=int((SA_MONTH > 6).sum()))),
    C("sales", T("how many orders were placed since June 2025?", count=int((SA_MONTH >= 6).sum()))),
    C("sales", T("total revenue in the last month", value=SA[SA_MONTH == 12].Revenue.sum(), may_miss=True)),
    C("transactions", T("sum of Amount during Q2 2025", value=TX[TX_MONTH.between(4, 6)].Amount.sum())),
    C("tickets", T("how many tickets were opened before 2025-05-01?", count=int((TK.Opened < "2025-05-01").sum()))),
    C("sales", T("sales revenue outside East during December 2025",
                 value=SA[(SA.Region != "East") & (SA_MONTH == 12)].Revenue.sum())),
    C("sales", T("total Revenue for Gadget orders in the first quarter of 2025",
                 value=SA[(SA.Product == "Gadget") & (SA_MONTH <= 3)].Revenue.sum())),
    C("sales", T("monthly total revenue", groups_values=list(by(SA, SA_MONTH, "Revenue")))),
    C("sales", T("revenue last year", refuse=True)),

    # --- proportions ---------------------------------------------------------------------------------
    C("sales", T("what percentage of orders are from the North region?", percent=(SA.Region == "North").mean())),
    C("students", T("what share of students have Total above 60?", percent=(S.Total > 60).sum() / len(S), may_miss=True)),
    C("tickets", T("what fraction of Critical tickets were reopened?",
                   percent=(TK[TK.Priority == "Critical"].Reopened == "Yes").mean())),
    C("sales", T("what percent of total revenue comes from Widget?",
                 percent=SA[SA.Product == "Widget"].Revenue.sum() / SA.Revenue.sum())),
    C("survey", T("percentage of Pro respondents who would recommend",
                  percent=(SV[SV.Plan == "Pro"].Recommend == "Yes").mean())),

    # --- missing values ------------------------------------------------------------------------------
    C("tickets", T("how many tickets have no Hours To Close?", count=len(OPEN))),
    C("tickets", T("average Rating ignoring missing values", value=TK.Rating.mean())),
    C("sensors", T("count readings where Humidity is missing for the Beta station",
                   count=int((SE.Humidity.isna() & (SE.Station == "Beta")).sum()))),
    C("survey", T("how many respondents did not answer Satisfaction?", count=int(SV.Satisfaction.isna().sum()))),
    C("tickets", T("how many tickets do have a Rating?", count=int(TK.Rating.notna().sum()))),

    # --- comparisons and several results ---------------------------------------------------------------
    C("students", T("compare the average Total of North with South",
                    **groups(by(S[S.Section.isin(["North", "South"])], "Section", "Total", "mean")))),
    C("sales", T("total revenue and average units for the East region",
                 values=[SA[SA.Region == "East"].Revenue.sum(), SA[SA.Region == "East"].Units.mean()])),
    C("students", T("mean and median Quiz for females",
                    values=[S[S.Gender == "F"].Quiz.mean(), S[S.Gender == "F"].Quiz.median()])),
    C("tickets", T("count of tickets and average hours to close for each priority",
                   **groups(by(TK, "Priority", "Hours To Close", "mean")))),
    C("sales", T("difference in total revenue between Widget and Gadget",
                 values=[SA[SA.Product == "Widget"].Revenue.sum(), SA[SA.Product == "Gadget"].Revenue.sum()], may_miss=True)),

    # --- direction ---------------------------------------------------------------------------------------
    C("students", T("who scored lowest in Midsem?", contains=S.loc[S.Midsem.idxmin(), "Student Name"])),
    C("sales", T("show the 5 smallest orders by revenue", value=SA.Revenue.min(), rows=5)),
    C("transactions", T("what was the largest withdrawal?", value=TX[TX.Category == "Withdrawal"].Amount.min(), may_miss=True)),
    C("students", T("highest Total excluding Priya Nair", value=S[S["Student Name"] != "Priya Nair"].Total.max())),
    C("students", T("second highest Total", value=float(S.Total.dropna().astype(float).nlargest(2).iloc[-1]), may_miss=True)),

    # --- must not be answered --------------------------------------------------------------------------
    C("sales", T("what's the profit on each sale?", refuse=True)),
    C("sales", T("predict next month's revenue", refuse=True)),
    C("sales", T("why did revenue drop in March?", refuse=True)),
    C("sales", T("median revenue per employee", refuse=True)),
    C("sales", T("which customer is most loyal?", refuse=True)),
    C("survey", T("average satisfaction for the Enterprise plan", refuse=True)),
    C("sales", T("total revenue for the Southwest region", refuse=True)),
    C("tickets", T("how many tickets breached their SLA?", refuse=True)),
    C("transactions", T("total Amount in 2019", refuse=True)),

    # --- unfamiliar column names ----------------------------------------------------------------------
    C("shop", T("total amt_ttl by rgn_cd", **groups(by(SH, "rgn_cd", "amt_ttl")))),
    C("shop", T("average qty where disc_pct is above 10", value=SH[SH.disc_pct > 10].qty.mean())),
    C("shop", T("how many rows have a cust_seg other than RTL?", count=int((SH.cust_seg != "RTL").sum()))),
    C("shop", T("average amt_ttl for WHL", value=SH[SH.cust_seg == "WHL"].amt_ttl.mean())),
    C("shop", T("total qty for rgn_cd N1 excluding wholesale", value=SH[(SH.rgn_cd == "N1") & (SH.cust_seg != "WHL")].qty.sum(),
                may_miss=True)),

    # --- conversations -------------------------------------------------------------------------------
    C("sales", T("total revenue by region", **groups(REGION_REVENUE)),
      T("exclude East", **groups(REGION_REVENUE.drop("East"), absent=["East"]))),
    C("sales", T("average Units for Widget", value=SA[SA.Product == "Widget"].Units.mean()),
      T("and for Gadget?", value=SA[SA.Product == "Gadget"].Units.mean()),
      T("what about everything except Gadget?", value=SA[SA.Product != "Gadget"].Units.mean())),
    C("tickets", T("average Hours To Close for High priority", value=TK[TK.Priority == "High"]["Hours To Close"].mean()),
      T("only the reopened ones", value=TK[(TK.Priority == "High") & (TK.Reopened == "Yes")]["Hours To Close"].mean()),
      T("now for Critical", value=TK[(TK.Priority == "Critical") & (TK.Reopened == "Yes")]["Hours To Close"].mean())),
    C("students", T("how many students scored above 20 in Project?", count=int((S.Project > 20).sum())),
      T("and below 15?", count=int((S.Project < 15).sum())),
      T("what about at least 25?", count=int((S.Project >= 25).sum()))),
    C("sales", T("total revenue in March 2025", value=SA[SA_MONTH == 3].Revenue.sum()),
      T("and April?", value=SA[SA_MONTH == 4].Revenue.sum())),
    C("transactions", T("count transactions per Branch", **groups(TX.Branch.value_counts())),
      T("only online ones", **groups(TX[TX.Channel == "Online"].Branch.value_counts())),
      T("smallest first", top=ranked(TX[TX.Channel == "Online"].Branch.value_counts(), 4, True))),
    C("survey", T("average Satisfaction by Plan", **groups(by(SV, "Plan", "Satisfaction", "mean"))),
      T("for Hillcrest only", **groups(by(SV[SV.City == "Hillcrest"], "Plan", "Satisfaction", "mean"))),
      T("now for all cities", **groups(by(SV, "Plan", "Satisfaction", "mean")))),
    C("sales", T("top 3 customers by total revenue", top=ranked(CUSTOMER_REVENUE, 3)),
      T("make it bottom 3", top=ranked(CUSTOMER_REVENUE, 3, True)),
      T("show that as a bar chart", bars={k: float(CUSTOMER_REVENUE[k]) for k in ranked(CUSTOMER_REVENUE, 3, True)})),

    # --- charts that carry conditions ------------------------------------------------------------------
    C("sales", T("bar chart of total revenue by region excluding East", bars=REGION_REVENUE.drop("East").to_dict())),
    C("sales", T("pie chart of order count by product", bars=SA.Product.value_counts().to_dict())),
    C("tickets", T("histogram of Hours To Close under 30", rows_used=int((TK["Hours To Close"] < 30).sum()))),
    C("sales", T("line chart of monthly revenue in the North",
                 points=list(by(SA[SA.Region == "North"], SA_MONTH, "Revenue")))),
    C("transactions", T("box plot of Amount by Channel for Business accounts", rows_used=int((TX.Account == "Business").sum()))),
    C("sales", T("bar chart of the top 3 customers by revenue",
                 bars={k: float(CUSTOMER_REVENUE[k]) for k in ranked(CUSTOMER_REVENUE, 3)})),
]


# --- checking --------------------------------------------------------------------------------------
def results_of(reply: dict) -> list[dict]:
    return [r for r in [reply.get("result"), *reply.get("more_results", [])] if r]


def table_rows(results: list[dict]) -> list[dict]:
    return [row for r in results for row in (r.get("table") or {}).get("rows", [])]


def numbers(results: list[dict]) -> list[float]:
    cells = [v for row in table_rows(results) for v in row.values()]
    facts = [v for r in results for v in (r.get("facts") or {}).values()]
    return [float(v) for v in cells + facts if isinstance(v, (int, float)) and not isinstance(v, bool)]


def close(a: float, b: float) -> bool:
    return abs(a - b) <= max(abs(b) * 1e-3, 0.006)


def holds(row: dict, label: str, value: float | None = None) -> bool:
    if not any(str(v).strip().lower() == label.lower() for v in row.values()):
        return False
    return value is None or any(isinstance(v, (int, float)) and close(float(v), value) for v in row.values())


def series_points(results: list[dict]) -> tuple[dict, list[float]]:
    """Category -> value pairs and all plotted values of the first figure."""
    pairs, values = {}, []
    for result in results:
        for trace in (result.get("figure") or {}).get("data", []):
            flat = trace.get("orientation") == "h"
            labels = trace.get("labels") if trace.get("type") == "pie" else trace.get("y" if flat else "x")
            amounts = trace.get("values") if trace.get("type") == "pie" else trace.get("x" if flat else "y")
            if isinstance(labels, list) and isinstance(amounts, list):
                pairs.update({str(k): v for k, v in zip(labels, amounts)})
                values += [float(v) for v in amounts if isinstance(v, (int, float))]
    return pairs, values


def problem(reply: dict, expect: dict) -> str | None:
    """Why an answered reply is not what was asked for, or None."""
    results = results_of(reply)
    found, rows = numbers(results), table_rows(results)
    for value in [*expect.get("values", []), *([expect["value"]] if "value" in expect else [])]:
        if not any(close(n, float(value)) for n in found):
            return f"value {float(value):.4f} missing"
    if "count" in expect and not any(close(n, expect["count"]) for n in found):
        return f"count {expect['count']} missing"
    if "percent" in expect and not any(close(n, 100 * expect["percent"]) or close(n, expect["percent"]) for n in found):
        return f"share {100 * expect['percent']:.2f}% missing"
    for label, value in expect.get("groups", {}).items():
        if not any(holds(row, label, value) for row in rows):
            return f"{label} = {value:.4f} missing"
    for label in expect.get("absent", []):
        if any(holds(row, label) for row in rows):
            return f"excluded {label} is listed"
    if "groups_values" in expect and not all(any(close(n, v) for n in found) for v in expect["groups_values"]):
        return "grouped values missing"
    if "top" in expect:
        listed = (results[0].get("table") or {}).get("rows", []) if results else []
        if len(listed) < len(expect["top"]) or not all(holds(row, str(label)) for row, label in zip(listed, expect["top"])):
            return f"ranking is not {expect['top']}: {[list(r.values())[:2] for r in listed[:4]]}"
    if "rows" in expect and not any(len((r.get("table") or {}).get("rows", [])) == expect["rows"] for r in results):
        return f"table does not have {expect['rows']} rows"
    if "contains" in expect and expect["contains"].lower() not in str(rows).lower():
        return f"{expect['contains']} missing"
    pairs, plotted = series_points(results)
    if "bars" in expect:
        if set(pairs) != {str(k) for k in expect["bars"]}:
            return f"chart categories {sorted(pairs)}"
        if not all(close(float(pairs[str(k)]), float(v)) for k, v in expect["bars"].items()):
            return "chart values differ"
    if "points" in expect and not all(any(close(p, v) for p in plotted) for v in expect["points"]):
        return "plotted values missing"
    if "rows_used" in expect and not any(r.get("rows_used") == expect["rows_used"] for r in results):
        return f"rows used {[r.get('rows_used') for r in results]} != {expect['rows_used']}"
    return None


def classify(reply: dict, expect: dict) -> tuple[str, str]:
    kind = reply.get("type") or f"http {reply.get('error', {}).get('code')}"
    text = str(reply.get("explanation") or reply.get("message") or "")[:140]
    if expect.get("refuse"):
        return ("correct", "") if kind != "answer" else ("WRONG", f"answered: {text}")
    if kind != "answer":
        return ("correct" if expect.get("may_miss") else "missed"), f"{kind}: {text}"
    reason = problem(reply, expect)
    return ("WRONG", f"{reason} | {text}") if reason else ("correct", "")


def run() -> list[tuple[str, str, str, str]]:
    client = TestClient(app, raise_server_exceptions=False)
    outcomes = []
    for dataset, turns in CASES:
        upload = client.post("/api/sessions", files={"file": (dataset + ".csv", csv_bytes(dataset), "text/csv")})
        path = "/api/sessions/" + upload.json()["session_id"]
        for say, expect in turns:
            reply = client.post(path + "/chat", json={"question": say, "allow_ai": False}).json()
            outcomes.append((dataset, say, *classify(reply, expect)))
        client.delete(path)
    return outcomes


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import logging
    logging.disable(logging.CRITICAL)
    outcomes = run()
    if "-v" in sys.argv:
        for dataset, say, outcome, reason in outcomes:
            if outcome != "correct":
                print(f"[{outcome}] ({dataset}) {say}\n        {reason}")
    totals = Counter(outcome for _, _, outcome, _ in outcomes)
    print(f"turns {len(outcomes)}: correct {totals['correct']}, safe miss {totals['missed']}, SILENT WRONG {totals['WRONG']}")
