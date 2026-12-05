"""The cleaning operations on their own. Expected values are computed with pandas, independently of the application."""

import io

import pandas as pd
import pytest

from app.profile import build_overview
from app.transforms import TransformError, run

MARKS = b"""Name,Roll No,Section,Quiz,Project,Total Marks,Joined,Code,Notes
Maya Rao,001,North,5,20,25,2026-01-03,007,ok
Maya Rao,002,north ,,22,22,2026-01-04,012,ok
Ira Sen,003,South,7,,7,2026-01-05,101,late
Dev Roy,004,South,9,28,37,2026-01-06,102,ok
Dev Roy,004,South,9,28,37,2026-01-06,102,ok
Ana Dsa,005,East,7,25,32,2026-02-01,103,=SUM(A1)
"""


def table() -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(MARKS), dtype={"Roll No": str, "Code": str})


def frame() -> pd.DataFrame:
    """The table as the engine receives it, with the roles the profile gives it."""
    df = table()
    df.attrs["roles"] = {c["name"]: c["kind"] for c in build_overview(df)["column_info"]}
    return df


def step(name, /, **params):
    return {"operation": name, "params": params}


def one(name, /, **params):
    df = frame()
    before = df.copy()
    result, (effect,) = run(df, [step(name, **params)])
    pd.testing.assert_frame_equal(df, before)  # the input is never modified
    return result, effect


# ---- the operations ---------------------------------------------------------------------------------
@pytest.mark.parametrize("method,expected", [("mean", 7.4), ("median", 7.0)])
def test_missing_numbers_are_filled_with_a_stated_value(method, expected):
    result, effect = one("fill_missing", column="Quiz", method=method)
    assert expected == pytest.approx(getattr(table()["Quiz"], method)())
    assert result["Quiz"].iloc[1] == pytest.approx(expected) and effect.values_changed == 1
    assert f"({expected:g})" in effect.title


def test_mode_ties_are_reported_and_entirely_missing_columns_cannot_be_averaged():
    with pytest.raises(TransformError, match="equally frequent"):
        run(frame(), [step("fill_missing", column="Quiz", method="mode")])  # 7 and 9 each appear twice
    empty = frame().assign(Quiz=float("nan"))
    for method in ("mean", "median", "mode"):
        with pytest.raises(TransformError, match="missing"):
            run(empty, [step("fill_missing", column="Quiz", method=method)])


@pytest.mark.parametrize("column,value", [("Quiz", "many"), ("Quiz", float("inf")), ("Joined", "next week"), ("Quiz", "")])
def test_incompatible_replacement_values_are_refused(column, value):
    df = frame()
    df["Joined"] = pd.to_datetime(df["Joined"])
    df.loc[0, column] = None
    with pytest.raises(TransformError):
        run(df, [step("fill_missing", column=column, method="constant", value=value)])


def test_forward_fill_follows_the_chosen_order_not_the_file():
    df = pd.DataFrame({"day": [3, 1, 2, None], "level": [None, 10.0, None, None]})
    result, _ = run(df, [step("fill_missing", column="level", method="ffill", order_by="day")])
    assert result["level"].tolist()[:3] == [10.0, 10.0, 10.0] and pd.isna(result["level"].iloc[3])
    with pytest.raises(TransformError, match="row order"):
        run(df, [step("fill_missing", column="level", method="ffill")])


@pytest.mark.parametrize("keep", ["first", "last", "none"])
def test_exact_duplicates(keep):
    result, effect = one("drop_duplicates", keep=keep)
    expected = table().drop_duplicates(keep=False if keep == "none" else keep)
    assert result.index.tolist() == expected.index.tolist() and len(effect.removed) == len(table()) - len(expected)


def test_repeated_names_are_flagged_before_being_treated_as_duplicates():
    result, effect = one("drop_duplicates", columns=["Name"])
    assert len(result) == table()["Name"].nunique()
    assert effect.risks and "share a name" in effect.risks[0]
    _, by_id = one("drop_duplicates", columns=["Roll No"])
    assert not by_id.risks


def test_text_is_tidied_and_categories_replaced_exactly():
    result, effect = one("standardise_text", column="Section", trim=True, case="title")
    assert result["Section"].tolist() == table()["Section"].str.strip().str.title().tolist()
    assert effect.values_changed == 1
    result, effect = one("replace_values", column="Section", replacements=[{"from": "north ", "to": "North"}])
    assert (result["Section"] == "North").sum() == 2
    with pytest.raises(TransformError, match="matched exactly"):
        run(frame(), [step("replace_values", column="Section", replacements=[{"from": "Nroth", "to": "North"}])])
    with pytest.raises(TransformError, match="identifies records"):
        run(frame(), [step("standardise_text", column="Roll No", case="upper")])


def test_changing_a_number_inside_a_label_must_be_acknowledged():
    df = pd.DataFrame({"s": ["Section 2", "Section 25"]})
    _, (effect,) = run(df, [step("replace_values", column="s", replacements=[{"from": "Section 2", "to": "Section 25"}])])
    assert "differ in a number" in effect.risks[0]


def test_conversions_report_what_they_would_lose():
    with pytest.raises(TransformError, match="No value of Notes can be read as number"):
        run(frame(), [step("convert_type", column="Notes", to="number")])  # nothing converts
    mixed = pd.DataFrame({"v": ["1", "2", "n/a", "1,200"]})
    with pytest.raises(TransformError, match="choose to leave them missing"):
        run(mixed, [step("convert_type", column="v", to="number")])
    result, (effect,) = run(mixed, [step("convert_type", column="v", to="number", invalid="missing")])
    assert result["v"].tolist()[:2] == [1, 2] and pd.isna(result["v"].iloc[2]) and result["v"].iloc[3] == 1200
    assert "become missing" in effect.risks[0]
    _, effect = one("convert_type", column="Code", to="number")
    assert "start with a zero" in effect.risks[-1]
    with pytest.raises(TransformError, match="significant digits"):
        run(pd.DataFrame({"v": ["12345678901234567890"]}), [step("convert_type", column="v", to="number")])


def test_dates_need_an_order_when_ambiguous():
    df = pd.DataFrame({"d": ["03/04/2026", "05/06/2026"]})
    with pytest.raises(TransformError, match="two ways"):
        run(df, [step("convert_type", column="d", to="datetime")])
    result, _ = run(df, [step("convert_type", column="d", to="datetime", date_order="dmy")])
    assert result["d"].tolist() == [pd.Timestamp("2026-04-03"), pd.Timestamp("2026-06-05")]
    result, _ = run(pd.DataFrame({"d": ["2026-01-02", "soon"]}), [step("convert_type", column="d", to="datetime", invalid="missing")])
    assert result["d"].iloc[0] == pd.Timestamp("2026-01-02") and pd.isna(result["d"].iloc[1])


def test_columns_are_renamed_removed_and_reordered():
    result, effect = one("rename_column", column="Total Marks", to="Total")
    assert "Total" in result and effect.renamed == {"Total Marks": "Total"}
    with pytest.raises(TransformError, match="already exists"):
        run(frame(), [step("rename_column", column="Quiz", to="project")])
    result, _ = one("select_columns", columns=["Section", "Name"], mode="keep")
    assert result.columns.tolist() == ["Section", "Name"]
    with pytest.raises(TransformError, match="At least one"):
        run(frame(), [step("select_columns", columns=list(table().columns), mode="remove")])


def test_rows_are_removed_only_by_valid_conditions():
    result, effect = one("filter_rows", filters=[{"column": "Quiz", "op": "lt", "value": 7}], action="remove")
    expected = table()[~(table()["Quiz"] < 7)]
    assert result.index.tolist() == expected.index.tolist()
    assert any("missing value meets no condition" in note for note in effect.notes)  # the row without a quiz is kept, and says so
    with pytest.raises(TransformError, match="every row"):
        run(frame(), [step("filter_rows", filters=[{"column": "Total Marks", "op": "gt", "value": -1}], action="remove")])


@pytest.mark.parametrize("operation,expected", [
    ("sum", lambda t: t.Quiz + t.Project), ("mean", lambda t: (t.Quiz + t.Project) / 2),
    ("difference", lambda t: t.Quiz - t.Project), ("product", lambda t: t.Quiz * t.Project),
    ("ratio", lambda t: t.Quiz / t.Project), ("percent", lambda t: 100 * t.Quiz / t.Project),
])
def test_derived_columns_match_pandas_and_keep_gaps(operation, expected):
    result, _ = one("derive_column", name="New", operation=operation, columns=["Quiz", "Project"])
    pd.testing.assert_series_equal(result["New"].astype(float), expected(table()).astype(float), check_names=False)


def test_division_by_zero_scaling_bands_and_name_clashes():
    df = pd.DataFrame({"a": [1, 2], "b": [0, 4]})
    result, (effect,) = run(df, [step("derive_column", name="r", operation="ratio", columns=["a", "b"])])
    assert pd.isna(result["r"].iloc[0]) and "divide by zero" in effect.notes[0]
    result, _ = run(df, [step("derive_column", name="c", operation="scale", columns=["a"], factor=100, offset=1)])
    assert result["c"].tolist() == [101, 201] and result["c"].dtype == "int64"
    result, _ = run(df, [step("derive_column", name="band", operation="bands", columns=["b"], bin_edges=[0, 2, 4])])
    assert result["band"].nunique() == 2
    with pytest.raises(TransformError, match="already exists"):
        run(df, [step("derive_column", name="A", operation="sum", columns=["a", "b"])])
    with pytest.raises(TransformError, match="too large"):
        run(pd.DataFrame({"a": [2**52], "b": [4]}), [step("derive_column", name="p", operation="product", columns=["a", "b"])])


def test_unusual_values_are_capped_or_removed_only_at_chosen_bounds():
    df = pd.DataFrame({"x": [1, 2, 3, 400, -50]})
    result, _ = run(df, [step("handle_outliers", column="x", action="cap", lower=0, upper=10)])
    assert result["x"].tolist() == df["x"].clip(0, 10).tolist()
    result, _ = run(df, [step("handle_outliers", column="x", action="remove", records=[5])])  # source row 5 is the 4th value
    assert result["x"].tolist() == [1, 2, 3, -50]
    with pytest.raises(TransformError, match="bound"):
        run(df, [step("handle_outliers", column="x", action="cap")])


@pytest.mark.parametrize("bad", [
    [], [step("drop_duplicates")] * 5, [step("eval", code="1")], [step("drop_duplicates", code="__import__('os')")],
    [{"operation": "drop_duplicates"}], [step("derive_column", name="x", operation="formula", columns=["Quiz"])], "drop_duplicates",
])
def test_only_approved_operations_and_parameters_run(bad):
    with pytest.raises(TransformError):
        run(frame(), bad)
