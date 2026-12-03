"""Shared aggregation conventions for tables and charts."""

AGGREGATIONS = ("count_rows", "count_valid", "count_missing", "count_distinct", "sum", "mean",
                "median", "min", "max", "std", "quantile")
NUMERIC_AGGREGATIONS = AGGREGATIONS[4:]


def aggregate(series, method: str, quantile: float = .5):
    # A true zero and an unavailable sum carry different information.
    if method == "sum":
        return series.sum(min_count=1)
    if method == "count_rows":
        return series.size() if callable(series.size) else series.size
    if method == "count_missing":
        return aggregate(series, "count_rows") - series.count()
    if method == "count_valid":
        return series.count()
    if method == "count_distinct":
        return series.nunique()
    if method == "quantile":
        return series.quantile(quantile)
    if method not in NUMERIC_AGGREGATIONS:
        raise ValueError("Unknown aggregation.")
    return getattr(series, method)()
