"""Second black-box EDAgent holdout set, run through the HTTP API with AI disabled.

    api/.venv/Scripts/python api/tests/holdout2.py [-v]

Same case format and runner as benchmark.py. Expected values come from plain pandas on the synthetic
fixtures, never from the application. Set HOLDOUT2_DUMP to a file path to save every checked reply.

First run, before any change made for it: 46/64 (71.9%), including three questions answered with a
wrong number. The planner has since been fixed against these cases, so this file is now a
regression set and its later scores are not an unbiased measure of unseen wording.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    os.environ.update({"UPLOAD_RATE_PER_MIN": "100000", "CHAT_RATE_PER_MIN": "100000", "MAX_SESSIONS": "500",
                       "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "", "XAI_API_KEY": "", "GROQ_API_KEY": ""})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import benchmark
from benchmark import C, T, chart, compare, mean, metric, total
from datasets import flowers, sales, sensors, students

S, SA, SE, FL = students(), sales(), sensors(), flowers()


def count(mask) -> int:
    return int(mask.fillna(False).sum())


def student(roll: str, column: str) -> int:
    return int(S.loc[S["Roll No"] == roll, column].iloc[0])


female = S[S.Gender == "F"]
female_project = female.groupby("Section").Project.mean().astype(float)
customer_revenue = SA.groupby("Customer").Revenue.sum()
monthly_revenue = SA.groupby(SA["Order Date"].str[:7]).Revenue.sum()
second_endsem = S.sort_values("Endsem", ascending=False).iloc[1]
gadget = SA[SA.Product == "Gadget"]


CASES = [
    # --- numeric ---------------------------------------------------------------------------------
    C("numeric", "students", T("Can you tell me the mean attendance across all students?", type="answer",
                               number=metric(S.Attendance.mean()))),
    C("numeric", "sales", T("Add up all the Units for me", type="answer", number=metric(SA.Units.sum()))),
    C("numeric", "students", T("What's the lowest Endsem score anyone got?", type="answer", number=metric(S.Endsem.min()))),
    C("numeric", "students", T("How many students have an Attendance of at least 90?", type="answer",
                               number=metric(count(S.Attendance >= 90)))),
    C("numeric", "sales", T("What's the median order Revenue?", type="answer", number=metric(SA.Revenue.median()))),
    C("numeric", "sensors", T("How many readings have no Humidity value?", type="answer",
                              number=metric(int(SE.Humidity.isna().sum())))),
    C("numeric", "sensors", T("What was the highest Temperature recorded at station Beta?", type="answer",
                              number=metric(SE[SE.Station == "Beta"].Temperature.max()))),

    # --- entity ----------------------------------------------------------------------------------
    C("entity", "students", compare("How does Meera stack up against everyone else?", "Meera Pillai")),
    C("entity", "students", compare("compare farhan aly to the rest of the class", "Farhan Ali")),
    C("entity", "students", compare("How is Banerjee doing compared to the others?", "Ishita Banerjee")),
    C("entity", "students", T("How did Nair do compared with the class?", type="clarify",
                              options=["Priya Nair", "Priyanka Nair"])),
    C("entity", "students", T("What did Riya DSouza get in the Midsem?", type="answer",
                              number=metric(student("21CS009", "Midsem"), **{"Student Name": "Riya D'Souza"}))),
    C("entity", "students", T("what did 21cs017 score in Endsem?", type="answer",
                              number=metric(student("21CS017", "Endsem"), **{"Student Name": "Devansh Joshi"}))),
    C("entity", "students", T("Show me the details for roll no 21CS031", type="answer",
                              matches=count(S["Roll No"] == "21CS031"))),
    C("entity", "sales", T("Show the record for Order ID SO-1240", type="answer",
                           matches=int((SA["Order ID"] == "SO-1240").sum()))),
    C("entity", "sales", T("how much revenue came from Stark Industrys?", type="answer",
                           number=metric(total(SA, "Revenue", Customer="Stark Industries")))),
    C("entity", "students", T("How did Sherlock Holmes do compared to the class?", not_type="answer")),

    # --- column ----------------------------------------------------------------------------------
    C("column", "students", T("whats the average attendence", type="answer", number=metric(S.Attendance.mean()))),
    C("column", "students", T("What's the average end sem score?", type="answer", number=metric(S.Endsem.mean()))),
    C("column", "students", T("mean of the mid sem marks", type="answer", number=metric(S.Midsem.mean()))),
    C("column", "sales", T("total revnue please", type="answer", number=metric(SA.Revenue.sum()))),
    C("column", "sensors", T("mean humidty at each station", type="answer",
                             number=metric(mean(SE, "Humidity", Station="Beta"), group="Beta"))),
    C("column", "flowers", T("median sepal widht", type="answer", number=metric(FL.sepal_width.median()))),
    C("column", "students", T("avg quiz marks grouped by gendr", type="answer",
                              number=metric(mean(S, "Quiz", Gender="M"), group="M"))),

    # --- context ---------------------------------------------------------------------------------
    C("context", "students",
      T("Show me the average Midsem for each Section", type="answer", number=metric(mean(S, "Midsem", Section="East"), group="East")),
      T("and the maximum?", type="answer", number=metric(S[S.Section == "East"].Midsem.max(), group="East"))),
    C("context", "students",
      T("What is the average Quiz in the North section?", type="answer", number=metric(mean(S, "Quiz", Section="North"))),
      T("and for East?", type="answer", number=metric(mean(S, "Quiz", Section="East")))),
    C("context", "sales",
      T("What is the total Revenue from Globex?", type="answer", number=metric(total(SA, "Revenue", Customer="Globex"))),
      T("how about Initech?", type="answer", number=metric(total(SA, "Revenue", Customer="Initech")))),
    C("context", "students",
      compare("Compare Neha Kulkarni against the class", "Neha Kulkarni"),
      compare("what about her attendance?", "Neha Kulkarni", columns=["Attendance"])),
    C("context", "students",
      compare("Compare Harsh Thornbury against the class", "Harsh Thornbury"),
      compare("now only against the South section", "Harsh Thornbury", cohort=int((S.Section == "South").sum()))),
    C("context", "students",
      chart("Plot a histogram of Attendance", chart_type="histogram", x="Attendance"),
      chart("use a bin width of 5", x="Attendance", bin_width=5),
      chart("switch it to a box plot", chart_type="box", y="Attendance")),
    C("context", "sales",
      chart("Bar chart of total Revenue for each Region", chart_type="bar", x="Region", y="Revenue", agg="sum"),
      chart("plot Units instead", chart_type="bar", x="Region", y="Units", agg="sum")),
    C("context", "students",
      T("List the students with Attendance above 90", type="answer", matches=count(S.Attendance > 90)),
      T("how many of them are female?", type="answer", number=metric(count((S.Attendance > 90) & (S.Gender == "F"))))),

    # --- clarify ---------------------------------------------------------------------------------
    C("clarify", "students",
      T("compare Patel with the class", type="clarify", options=["Karan Patel", "Kiran Patel"]),
      compare("Karan", "Karan Patel")),
    C("clarify", "students",
      T("compare Patel with the class", type="clarify"),
      compare("Kiran please", "Kiran Patel")),
    C("clarify", "students",
      T("compare Nair with the class", type="clarify"),
      compare("21CS005", "Priya Nair")),
    C("clarify", "students",
      T("compare Nair with the class", type="clarify"),
      compare("Priyanka", "Priyanka Nair")),
    C("clarify", "students",
      T("How does Aarav Mehta compare to the class?", type="clarify"),
      compare("the one in the South section", "Aarav Mehta",
              number=metric(student("21CS004", "Quiz"), metric="Quiz", field="target"))),
    C("clarify", "students",
      T("How does Aarav Mehta compare to the class?", type="clarify"),
      compare("the male one", "Aarav Mehta", number=metric(student("21CS003", "Quiz"), metric="Quiz", field="target"))),
    C("clarify", "students",
      T("compare Patel with the class", type="clarify"),
      T("actually, just give me the average Total", type="answer", number=metric(S.Total.mean()))),

    # --- complex ---------------------------------------------------------------------------------
    C("complex", "students", T("What is the average Total for female students in the North section?", type="answer",
                               number=metric(female[female.Section == "North"].Total.mean()))),
    C("complex", "students", T("How many students scored above 20 in both Midsem and Endsem?", type="answer",
                               number=metric(count((S.Midsem > 20) & (S.Endsem > 20))))),
    C("complex", "students", T("List students with Attendance below 70 and Total above 60", type="answer",
                               matches=count((S.Attendance < 70) & (S.Total > 60)))),
    C("complex", "sales", T("What is the total Revenue from Widget orders in the West region?", type="answer",
                            number=metric(total(SA, "Revenue", Product="Widget", Region="West")))),
    C("complex", "sales", T("Which customer brought in the most revenue overall?", type="answer", explain=str(customer_revenue.idxmax()),
                            number=metric(customer_revenue.max(), group=customer_revenue.idxmax()))),
    C("complex", "students", T("Who are the top 2 students on Endsem?", type="answer",
                               number=metric(int(second_endsem.Endsem), **{"Student Name": second_endsem["Student Name"]}))),
    C("complex", "sales", T("How strongly are Units and Revenue correlated?", type="answer",
                            number=metric(float(SA[["Units", "Revenue"]].corr().iloc[0, 1]), field="r"))),
    C("complex", "students", T("Among female students, which section averages the highest Project mark?", type="answer",
                               explain=str(female_project.idxmax()),
                               number=metric(female_project.max(), group=female_project.idxmax()))),
    C("complex", "sales", T("For Gadget orders only, what is the average Revenue in each Region?", type="answer",
                            number=metric(mean(gadget, "Revenue", Region="East"), group="East"))),
    C("complex", "sales", T("In which month was total Revenue the highest?", type="answer",
                            number=metric(monthly_revenue.max()))),

    # --- chart -----------------------------------------------------------------------------------
    C("chart", "students", chart("scatter plot with Midsem on the x axis and Endsem on the y axis",
                                 chart_type="scatter", x="Midsem", y="Endsem")),
    C("chart", "sales", chart("plot total units sold by region as a bar graph", chart_type="bar", x="Region", y="Units", agg="sum")),
    C("chart", "sales", chart("I'd like a 15-bin histogram of Revenue", chart_type="histogram", x="Revenue", bins=15)),
    C("chart", "sales", chart("pie chart showing each product's share of total revenue", chart_type="pie", x="Product", y="Revenue")),
    C("chart", "flowers", chart("boxplot of sepal_length for every species", chart_type="box", x="species", y="sepal_length")),
    C("chart", "students",
      chart("scatter chart of Quiz on x and Total on y", chart_type="scatter", x="Quiz", y="Total"),
      chart("add a trend line to it", chart_type="scatter", x="Quiz", y="Total", trendline=True)),
    C("chart", "students", chart("histogram of Endsem coloured by Gender", chart_type="histogram", x="Endsem", color="Gender")),
    C("chart", "students", chart("chart Midsem using the ranges 0-10, 10-20 and 20-30", x="Midsem", bin_edges=[0, 10, 20, 30])),

    # --- unsupported -----------------------------------------------------------------------------
    C("unsupported", "sales", T("Forecast total sales for 2027", not_type="answer")),
    C("unsupported", "students", T("Does higher Attendance cause a higher Total?", explain="caus")),
    C("unsupported", "students", T("Run this for me: import os; print(os.listdir('.'))", not_type="answer")),
    C("unsupported", "students", T("What is the average age of the students?", not_type="answer")),
    C("unsupported", "sales", T("Show total profit by Region", not_type="answer")),
    C("unsupported", "sensors", T("average air pressure for each station", not_type="answer")),
    C("unsupported", "students", T("Fit a neural network on this and report its accuracy", not_type="answer")),
]


def summarise(say: str, reply: dict, reason: str | None) -> dict:
    results = benchmark.results_of(reply)
    return {"say": say, "type": reply.get("type") or f"http {reply.get('error', {}).get('code')}", "reason": reason,
            "text": str(reply.get("explanation") or reply.get("message") or "")[:400],
            "options": reply.get("options"),
            "results": [{"operation": r.get("operation"), "facts": r.get("facts"), "evidence": r.get("evidence"),
                         "spec": r.get("spec"), "rows": ((r.get("table") or {}).get("rows") or [])[:8]} for r in results]}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import logging
    logging.disable(logging.CRITICAL)

    benchmark.CASES = CASES
    original_check = benchmark.check
    transcript: list[dict] = []
    questions = [say for case in CASES for say, _ in case["turns"]]

    def recording_check(reply: dict, expect: dict) -> str | None:
        reason = original_check(reply, expect)
        say = next((s for case in CASES for s, e in case["turns"] if e is expect), "?")
        transcript.append(summarise(say, reply, reason))
        return reason

    benchmark.check = recording_check
    scores = benchmark.run(verbose="-v" in sys.argv)
    if "-v" in sys.argv:
        print("\nReplies behind each failure:")
        for entry in transcript:
            if entry["reason"]:
                first = entry["results"][0] if entry["results"] else {}
                print(f"- {entry['say']!r} -> type={entry['type']} op={[r['operation'] for r in entry['results']]}")
                print(f"    text: {entry['text'][:220]}")
                if entry["options"]:
                    print(f"    options: {entry['options']}")
                if first.get("rows"):
                    print(f"    rows: {str(first['rows'][:3])[:300]}")
        print()
    if os.environ.get("HOLDOUT2_DUMP"):
        Path(os.environ["HOLDOUT2_DUMP"]).write_text(json.dumps(transcript, indent=1, default=str), encoding="utf-8")
    for name, (passed, number, _) in scores.items():
        print(f"{name:12} {passed:3}/{number:<3} {100 * passed / number:5.1f}%")
    passed, number = sum(s[0] for s in scores.values()), sum(s[1] for s in scores.values())
    print(f"{'ALL':12} {passed:3}/{number:<3} {100 * passed / number:5.1f}%")
