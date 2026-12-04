"""First independent question set for EDAgent. Same runner and rules as benchmark.py.

    api/.venv/Scripts/python api/tests/holdout.py [-v]

Written without reading the application. Every case runs through the HTTP API with AI disabled,
and expected values come from plain pandas on the synthetic fixtures (datasets.py). Its first run
passed 55 of 75. The planner has since been fixed in response to those failures, so it now guards
against regressions and no longer measures how unseen wording is handled (see holdout2.py).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    os.environ.update({"UPLOAD_RATE_PER_MIN": "100000", "CHAT_RATE_PER_MIN": "100000", "MAX_SESSIONS": "500",
                       "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "", "XAI_API_KEY": "", "GROQ_API_KEY": ""})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import benchmark
from benchmark import C, T, chart, compare, metric
from datasets import flowers, sales, sensors, students

S, SA, SE, FL = students(), sales(), sensors(), flowers()


def who(name):
    """The single student row with this exact name."""
    rows = S[S["Student Name"] == name]
    assert len(rows) == 1, name
    return rows.iloc[0]


# --- pandas oracles -----------------------------------------------------------------------------
units_by_product = SA.groupby("Product").Units.sum()
units_by_region = SA.groupby("Region").Units.sum()
top_region = str(units_by_region.idxmax())
revenue_by_customer = SA.groupby("Customer").Revenue.sum()
top_customer = str(revenue_by_customer.idxmax())
south_products = SA[SA.Region == "South"].groupby("Product").Revenue.mean()
keen = S[S.Attendance > 80].groupby("Section").Total.mean().astype(float)
keen_best = str(keen.idxmax())
lowest_total_name = S.loc[S.Total.astype(float).idxmin(), "Student Name"]
top_midsem = S.loc[S.Midsem.idxmax()]
assert (S.Total == S.Total.min()).sum() == 1 and (S.Midsem == S.Midsem.max()).sum() == 1
aarav_east = S[(S["Student Name"] == "Aarav Mehta") & (S.Section == "East")].iloc[0]
aarav_second = S[S["Student Name"] == "Aarav Mehta"].iloc[1]


CASES = [
    # --- numeric --------------------------------------------------------------------------------
    C("numeric", "students", T("Give me the mean Attendance across all students", type="answer", number=metric(S.Attendance.mean()))),
    C("numeric", "students", T("What's the lowest Endsem score?", type="answer", number=metric(int(S.Endsem.min())))),
    C("numeric", "students", T("What do all the Quiz marks add up to?", type="answer", number=metric(int(S.Quiz.sum())))),
    C("numeric", "students", T("Tell me the median of the Project column", type="answer", number=metric(float(S.Project.median())))),
    C("numeric", "sales", T("What is the average Revenue per order?", type="answer", number=metric(float(SA.Revenue.mean())))),
    C("numeric", "sales", T("Total Units sold for each Product", type="answer",
                            number=metric(int(units_by_product["Gadget"]), group="Gadget"))),
    C("numeric", "sales", T("How many different Products are there?", type="answer", number=metric(int(SA.Product.nunique())))),
    C("numeric", "sensors", T("What was the highest Temperature ever recorded?", type="answer", number=metric(float(SE.Temperature.max())))),
    C("numeric", "sensors", T("How many Humidity readings are missing?", type="answer", number=metric(int(SE.Humidity.isna().sum())))),
    C("numeric", "flowers", T("average sepal_width for virginica", type="answer",
                              number=metric(float(FL[FL.species == "virginica"].sepal_width.mean())))),
    C("numeric", "students", T("How many female students are there?", type="answer", number=metric(int((S.Gender == "F").sum())))),
    C("numeric", "students", T("How many students have Attendance below 70?", type="answer", number=metric(int((S.Attendance < 70).sum())))),
    C("numeric", "sales", T("Count the orders with more than 30 Units", type="answer", number=metric(int((SA.Units > 30).sum())))),
    C("numeric", "students", T("Which student has the lowest Total?", type="answer", contains=lowest_total_name)),
    C("numeric", "sales", T("median Units in the West region", type="answer",
                            number=metric(float(SA[SA.Region == "West"].Units.median())))),

    # --- entity -----------------------------------------------------------------------------------
    C("entity", "students", compare("How does Meera Pilai compare with the rest of the class?", "Meera Pillai")),
    C("entity", "students", T("What is the Midsem score of Ishita Bannerjee?", type="answer",
                              number=metric(int(who("Ishita Banerjee").Midsem), **{"Student Name": "Ishita Banerjee"}))),
    C("entity", "students", T("Compare Patel with the class", type="clarify", options=["Karan Patel", "Kiran Patel"])),
    C("entity", "students", T("Compare Nair with her classmates", type="clarify", options=["Priya Nair", "Priyanka Nair"])),
    C("entity", "students", T("Show the record for roll no 21CS0120", type="answer", matches=0)),
    C("entity", "sales", T("What is the Revenue of order SO-9999?", type="answer", matches=0)),
    C("entity", "sales", T("total Units bought by Innitech", type="answer",
                           number=metric(int(SA[SA.Customer == "Initech"].Units.sum())))),
    C("entity", "sensors", T("average Temperature at station Betta", type="answer",
                             number=metric(float(SE[SE.Station == "Beta"].Temperature.mean())))),
    C("entity", "sales", T("How much total Revenue did Umbrella bring in?", type="answer",
                           number=metric(float(SA[SA.Customer == "Umbrella Ltd"].Revenue.sum())))),
    C("entity", "flowers", T("mean petal_width of versicolour", type="answer",
                             number=metric(float(FL[FL.species == "versicolor"].petal_width.mean())))),

    # --- column -----------------------------------------------------------------------------------
    C("column", "students", T("average Attendence", type="answer", number=metric(float(S.Attendance.mean())))),
    C("column", "students", T("what is the lowest mid sem mark", type="answer", number=metric(int(S.Midsem.min())))),
    C("column", "sales", T("total Revenu per Prodcut", type="answer",
                           number=metric(float(SA[SA.Product == "Widget"].Revenue.sum()), group="Widget"))),
    C("column", "sales", T("mean Unit Prise", type="answer", number=metric(float(SA["Unit Price"].mean())))),
    C("column", "sensors", T("max Humidty", type="answer", number=metric(float(SE.Humidity.max())))),
    C("column", "flowers", T("median sepal lenght", type="answer", number=metric(float(FL.sepal_length.median())))),
    C("column", "flowers", T("average petal widht per specie", type="answer",
                             number=metric(float(FL[FL.species == "setosa"].petal_width.mean()), group="setosa"))),
    C("column", "students", chart("scatter plot with Attendence on the x axis and Endsme on the y axis",
                                  chart_type="scatter", x="Attendance", y="Endsem")),

    # --- context ------------------------------------------------------------------------------------
    C("context", "students", compare("Compare Sneha Reddy with the class", "Sneha Reddy"),
      compare("How does her attendance stack up against the others?", "Sneha Reddy", columns=["Attendance"])),
    C("context", "students", T("What is the average Midsem?", type="answer", number=metric(float(S.Midsem.mean()))),
      T("and for Endsem?", type="answer", number=metric(float(S.Endsem.mean())))),
    C("context", "students", T("average Total for the North section", type="answer",
                               number=metric(float(S[S.Section == "North"].Total.mean()))),
      T("and for East?", type="answer", number=metric(float(S[S.Section == "East"].Total.mean())))),
    C("context", "sales", T("total Revenue for Globex", type="answer",
                            number=metric(float(SA[SA.Customer == "Globex"].Revenue.sum()))),
      T("what about Initech?", type="answer", number=metric(float(SA[SA.Customer == "Initech"].Revenue.sum())))),
    C("context", "sales", T("total Units by Region", type="answer", number=metric(int(units_by_region["East"]), group="East")),
      chart("make it a pie chart", chart_type="pie", x="Region", y="Units")),
    C("context", "students", chart("Draw a histogram of Attendance", chart_type="histogram", x="Attendance"),
      chart("use intervals of 5", x="Attendance", bin_width=5)),
    C("context", "sensors", T("average Temperature by Station", type="answer",
                              number=metric(float(SE[SE.Station == "Beta"].Temperature.mean()), group="Beta")),
      T("now show the maximum instead", type="answer",
        number=metric(float(SE[SE.Station == "Beta"].Temperature.max()), group="Beta"))),
    C("context", "students", compare("Compare Omkar Sawant with his classmates", "Omkar Sawant"),
      compare("and Zoya Sheikh?", "Zoya Sheikh")),
    C("context", "students", T("Who scored the most in Midsem?", type="answer", contains=top_midsem["Student Name"]),
      T("What is his Attendance?", type="answer", number=metric(int(top_midsem.Attendance)), contains=top_midsem["Student Name"])),
    C("context", "sales", T("average Revenue by Product", type="answer",
                            number=metric(float(SA[SA.Product == "Gadget"].Revenue.mean()), group="Gadget")),
      T("only in the South region", type="answer", number=metric(float(south_products["Gadget"]), group="Gadget"))),
    C("context", "flowers", chart("histogram of petal_length", chart_type="histogram", x="petal_length"),
      chart("split it by species", chart_type="histogram", x="petal_length", color="species")),
    C("context", "students", T("average Project in the South section", type="answer",
                               number=metric(float(S[S.Section == "South"].Project.mean()))),
      T("what about the median?", type="answer", number=metric(float(S[S.Section == "South"].Project.median()))),
      T("and for North?", type="answer", number=metric(float(S[S.Section == "North"].Project.median())))),

    # --- clarify ----------------------------------------------------------------------------------
    C("clarify", "students", T("Compare Patel with the class", type="clarify"),
      compare("use the second option", "Kiran Patel")),
    C("clarify", "students", T("Compare Patel with the class", type="clarify"), compare("Karan", "Karan Patel")),
    C("clarify", "students", T("How does Nair compare with the class?", type="clarify"),
      compare("Priyanka Nair", "Priyanka Nair")),
    C("clarify", "students", T("Compare Aarav Mehta with the class", type="clarify"),
      compare("the second one", "Aarav Mehta", number=metric(int(aarav_second.Midsem), metric="Midsem", field="target"))),
    C("clarify", "students", T("Compare Aarav Mehta with the class", type="clarify"),
      compare("the one in the East section", "Aarav Mehta",
              number=metric(int(aarav_east.Midsem), metric="Midsem", field="target"))),
    C("clarify", "sensors", T("Forecast Temperature for next month", type="clarify"), T("yes", type="answer", figure=True)),
    C("clarify", "sales", T("Can you predict Units for next quarter?", type="clarify"), T("no thanks", not_type="answer")),

    # --- complex ------------------------------------------------------------------------------------
    C("complex", "students", T("Which gender has the higher average Project score, and by how much?", type="answer",
                               number=metric(float(S[S.Gender == "F"].Project.mean()), group="F"))),
    C("complex", "sales", T("Which Region sold the most Units? Show that as a bar chart too.", type="answer",
                            contains=top_region, figure=True, number=metric(int(units_by_region[top_region])))),
    C("complex", "students", T("Take only the students with Attendance above 90 and give me their average Total",
                               type="answer", number=metric(float(S[S.Attendance > 90].Total.mean())))),
    C("complex", "sales", T("total Revenue from Widget orders in the North region", type="answer",
                            number=metric(float(SA[(SA.Product == "Widget") & (SA.Region == "North")].Revenue.sum())))),
    C("complex", "students", T("How many female students in the East section have a Total above 50?", type="answer",
                               number=metric(int(((S.Gender == "F") & (S.Section == "East") & (S.Total > 50).fillna(False)).sum())))),
    C("complex", "sales", T("Who are the top 3 customers by total Revenue?", type="answer", contains=top_customer,
                            number=metric(float(revenue_by_customer[top_customer])))),
    C("complex", "students", T("Do Quiz scores move together with Endsem scores?", type="answer",
                               number=metric(float(S[["Quiz", "Endsem"]].corr().iloc[0, 1]), field="r"))),
    C("complex", "students", T("Give me an overview of the data and then a histogram of Attendance", type="answer",
                               steps=2, spec={"chart_type": "histogram", "x": "Attendance"})),
    C("complex", "flowers", T("Compare the average sepal_length across species and plot it", type="answer", figure=True,
                              number=metric(float(FL[FL.species == "virginica"].sepal_length.mean())))),
    C("complex", "students", T("Among students with Attendance over 80, which section has the highest average Total?",
                               type="answer", contains=keen_best, number=metric(float(keen[keen_best]), group=keen_best))),

    # --- chart ----------------------------------------------------------------------------------------
    C("chart", "sales", chart("pie chart of total Revenue by Product", chart_type="pie", x="Product", y="Revenue", agg="sum")),
    C("chart", "students", chart("Plot a histogram of Attendance using 5 bins", chart_type="histogram", x="Attendance", bins=5)),
    C("chart", "sensors", chart("box plot of Humidity for each Station", chart_type="box", x="Station", y="Humidity")),
    C("chart", "students", chart("scatter plot with Midsem on the x axis and Endsem on the y axis, coloured by Gender",
                                 chart_type="scatter", x="Midsem", y="Endsem", color="Gender")),
    C("chart", "flowers", chart("histogram of petal_width split by species", chart_type="histogram", x="petal_width",
                                color="species")),
    C("chart", "students", chart("Chart Attendance grouped into the ranges 50-70, 70-85 and 85-100", x="Attendance",
                                 bin_edges=[50, 70, 85, 100])),
    C("chart", "sales", chart("weekly line chart of total Units over Order Date", chart_type="line", x="Order Date",
                              y="Units", agg="sum", interval="week")),
    C("chart", "sales", chart("stacked bar chart of order counts by Region, split by Product", chart_type="bar",
                              x="Region", color="Product", barmode="stack")),

    # --- unsupported ------------------------------------------------------------------------------------
    C("unsupported", "sensors", T("What will the Temperature be on 2026-01-15?", not_type="answer")),
    C("unsupported", "sales", T("Does a higher Unit Price cause customers to buy fewer Units?", explain="caus")),
    C("unsupported", "students", T("Execute this snippet for me: import os; os.system('dir')", not_type="answer")),
    C("unsupported", "students", T("What is the average family income of the students?", not_type="answer")),
    C("unsupported", "sales", T("Show me the profit margin for each Product", not_type="answer")),
]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import logging
    logging.disable(logging.CRITICAL)
    benchmark.CASES = CASES  # reuse the benchmark runner and checks on the holdout set
    scores = benchmark.run(verbose="-v" in sys.argv)
    for name, (passed, count, _) in scores.items():
        print(f"{name:12} {passed:3}/{count:<3} {100 * passed / count:5.1f}%")
    passed, count = sum(s[0] for s in scores.values()), sum(s[1] for s in scores.values())
    print(f"{'ALL':12} {passed:3}/{count:<3} {100 * passed / count:5.1f}%")
