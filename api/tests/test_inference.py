"""The NumPy-only statistics against reference values computed once with SciPy 1.15.0."""

import numpy as np
import pytest

from app.inference import adjust, association, chi2_sf, kruskal

rng = np.random.default_rng(1)
A, B, C = (np.round(rng.normal(mean, sd, n), 0) for mean, sd, n in ((10, 2, 30), (12, 2, 25), (11, 3, 20)))


@pytest.mark.parametrize("x,dof,expected", [
    (0.5, 1, 0.47950012218695337), (3.84, 1, 0.05004352124870519), (30, 4, 4.894437128029217e-06),
    (2, 10, 0.9963401531726563), (150, 90, 7.457087798458057e-05),
])
def test_chi_square_tail(x, dof, expected):
    assert chi2_sf(x, dof) == pytest.approx(expected, rel=1e-9)


def test_kruskal_wallis_with_ties():
    result = kruskal([A, B, C])
    assert (result["h"], result["p"]) == (pytest.approx(14.81776593935684), pytest.approx(0.0006058470662441052))
    two = kruskal([A, B])
    # SciPy's Mann-Whitney U without continuity correction gives the same p-value and U.
    assert two["p"] == pytest.approx(6.378079749795492e-05, rel=1e-6)
    assert two["rank_biserial"] == pytest.approx(-0.6213333333333333)


def test_contingency_table():
    result = association(np.array([[20, 15, 5], [8, 22, 10]]))
    assert (result["chi2"], result["dof"]) == (pytest.approx(8.133848133848135), 2)
    assert result["p"] == pytest.approx(0.017129998282238646) and result["v"] == pytest.approx(0.27809274951997104)


def test_sparse_tables_report_no_p_value():
    result = association(np.array([[9, 1, 0], [0, 1, 1]]))
    assert not result["reliable"] and result["p"] is None


def test_benjamini_hochberg_ignores_missing_tests():
    assert adjust([0.01, 0.04, None, 0.03, 0.5, 0.001]) == pytest.approx([0.025, 0.05, None, 0.05, 0.5, 0.005])


def test_small_samples_are_not_tested():
    assert kruskal([A[:4], B]) is None and kruskal([np.ones(10), np.ones(10)]) is None
