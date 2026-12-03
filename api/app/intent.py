"""Local routing for explicit, supported analytical questions."""

import re
from difflib import SequenceMatcher


def plan(operation: str, **params) -> dict:
    return {"type": "plan", "operation": operation, "params": params}


def _key(text: str) -> str:
    return " ".join(text.casefold().split())


def _column(query: str, columns: list[str]) -> str | None:
    needle = _key(query).strip("`'\"")
    exact = [name for name in columns if _key(name) == needle]
    if exact:
        return exact[0] if len(exact) == 1 else None
    if not needle:
        return None
    partial = [name for name in columns if re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", _key(name))]
    return partial[0] if len(partial) == 1 else None


_PEER_QUESTION = re.compile(
    r"(?:how (?:good|well) (?:is|did) |how does |compare |where does )"
    r"(?:(?:the )?(?P<label>student|customer|product|company|store) )?(?P<entity>.+?)"
    r"(?: in terms of performance| perform| rank| compare)? (?:relative to|against|with|versus|to|compared (?:to|with)) "
    r"(?:(?:his|her|their|the) )?(?:classmates|peers|class|dataset|rest of the class|overall distribution|class distribution|overall average)"
    r"(?: (?:according|acc) to this data)?(?:[?.,;:! ]+(?:give|use|choose|pick) .*)?[?!.]*",
    re.I,
)
_MARKS_COMPARISON = re.compile(
    r"compare (?:the student )?(?P<entity>.+?)['’]s (?:marks|scores|grades) (?:with|against|to) "
    r"(?:the )?(?P<statistics>[^\W\d_]+(?: and [^\W\d_]+)?)(?: (?:marks|scores|grades))?",
    re.I,
)


def _summary_statistic(word: str) -> bool:
    for term in ("mean", "median", "average"):
        if SequenceMatcher(None, word, term).ratio() >= 0.9:
            return True
        if any(word == term[:i] + term[i + 1] + term[i] + term[i + 2:] for i in range(len(term) - 1)):
            return True
    return False


def _marks_comparison(text: str) -> re.Match | None:
    match = _MARKS_COMPARISON.fullmatch(text)
    # Allow spelling slips in statistical terms only within this comparison pattern.
    return match if match and all(_summary_statistic(w) for w in _key(match["statistics"]).split(" and ")) else None


def comparison_requested(question: str) -> bool:
    return bool(_PEER_QUESTION.fullmatch(question.strip()) or _marks_comparison(question.strip().rstrip("?! .")) or re.search(
        r"\b(?:percentile|relative to (?:\w+ )?(?:peers|classmates)|compared (?:with|to) (?:the )?(?:cohort|class|average|median))\b",
        question, re.I,
    ))


def local_plan(question: str, overview: dict, previous: dict | None) -> dict | None:
    text = question.strip().rstrip("?! .")
    low = _key(text)
    kinds = overview["kinds"]
    numeric = kinds["numeric"]
    columns = [item["name"] for item in overview["column_info"]]
    if low in {"overview", "dataset overview", "summarize the dataset", "summarise the dataset", "how many rows and columns"}:
        return plan("overview")
    if low in {"missing values", "which columns have the most missing values", "show missingness", "show missing values"}:
        return plan("missingness")
    if low == "which numeric columns are most strongly correlated":
        return plan("correlation")
    if low in {"how many rows", "count rows", "how many records"}:
        return plan("aggregate", agg="count_rows")

    match = re.fullmatch(r"(?:summari[sz]e|describe) (.+)", text, re.I)
    if match and (column := _column(match[1], columns)):
        return plan("describe_column", column=column)
    aggregation = re.sub(r"^what is (?:the )?", "", text, flags=re.I)
    match = re.fullmatch(r"(average|mean|median|sum|minimum|maximum|standard deviation|count valid|count distinct|count missing) (?:of )?(.+?)(?: by (.+))?", aggregation, re.I)
    if match:
        aliases = {"average": "mean", "minimum": "min", "maximum": "max", "standard deviation": "std"}
        agg = aliases.get(_key(match[1]), _key(match[1]).replace(" ", "_"))
        # A column may itself contain "by"; prefer a full column match.
        direct = _column(re.sub(r"^of\s+", "", aggregation[len(match[1]) + 1:], flags=re.I), columns)
        if direct:
            return plan("aggregate", agg=agg, target=direct)
        if match[3] and (target := _column(match[2], columns)) and (group := _column(match[3], columns)):
            return plan("group_aggregate", agg=agg, target=target, group_by=group)
    match = re.fullmatch(r"show (?:a )?(bar chart|histogram|box plot) (?:of|for) (.+)", text, re.I)
    if match and (column := _column(match[2], columns)):
        chart_type = {"bar chart": "bar", "histogram": "histogram", "box plot": "box"}[_key(match[1])]
        return plan("chart", chart_type=chart_type, **{"y" if chart_type == "box" else "x": column})
    match = re.fullmatch(r"(?:show |find )?outliers (?:in|for) (.+)", text, re.I)
    if match and (column := _column(match[1], numeric)):
        return plan("outliers", column=column)
    match = re.fullmatch(r"(?:show )?(top|bottom) (\d{1,2}) (?:records |rows )?by (.+)", text, re.I)
    if match and (column := _column(match[3], numeric)):
        labels = [c["name"] for c in overview["column_info"] if c.get("role") == "entity"]
        return plan("rank", column=column, columns=(labels + kinds["identifier"])[:4], order=match[1].lower(), top_n=int(match[2]))
    match = re.fullmatch(r"(?:show )?(daily|weekly|monthly|quarterly|yearly) (?:trend|average) (?:of|for) (.+) by (.+)", text, re.I)
    if match and (target := _column(match[2], numeric)) and (date := _column(match[3], kinds["datetime"])):
        interval = {"daily": "day", "weekly": "week", "monthly": "month", "quarterly": "quarter", "yearly": "year"}[_key(match[1])]
        return plan("chart", chart_type="line", x=date, y=target, interval=interval, agg="mean")

    marks_question = _marks_comparison(text)
    match = _PEER_QUESTION.fullmatch(text) or marks_question
    labels = [c["name"] for c in overview["column_info"] if c.get("role") == "entity"]
    if match and match.groupdict().get("label"):
        qualified = [c for c in labels if _key(match["label"]) in _key(c).split()]
        labels = qualified or labels
    metrics = [c for c in numeric if re.search(r"\b(?:marks?|grades?|scores?)\b", c, re.I)] if marks_question else numeric
    if match and len(labels) == 1 and 0 < len(metrics) <= 20:
        return plan("compare_entity", entity_column=labels[0], entity=match["entity"].strip(" \"'"),
                    **({"columns": metrics} if marks_question else {}))

    if not previous or previous.get("operation") != "compare_entity":
        return None
    params = previous["params"].copy()
    match = re.fullmatch(r"what about (?:(?:his|her|their|its) )?(.+)", text, re.I)
    if match and (metric := _column(match[1], numeric)):
        params["columns"] = [metric]
    elif low in {"show this graphically", "chart this comparison", "show this as a chart"}:
        params["visualize"] = True
    elif low in {"now exclude incomplete assessments", "exclude incomplete records", "exclude incomplete assessments"}:
        params["complete_cases"] = numeric[:20]
    elif re.fullmatch(r"compare (?:him|her|them|it) with the top quartile", low):
        metrics = params.get("columns") or numeric
        totals = [c for c in metrics if "total" in _key(c).split()]
        if len(metrics) != 1 and len(totals) != 1:
            return None
        params["top_quartile_of"] = (totals or metrics)[0]
    elif match := re.fullmatch(r"(?:do the same|same comparison) for (.+)", text, re.I):
        params["entity"] = match[1].strip(" \"'")
        params.pop("target_filters", None)
        params.pop("match", None)
    else:
        return None
    return plan("compare_entity", **params)
