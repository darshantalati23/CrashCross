"""A few standard tests and effect sizes in NumPy, so the free-tier server needs no SciPy.

p-values use the usual large-sample approximations (chi-square, normal); each function returns
None when the sample is too small for its approximation. Values are checked against SciPy in
api/tests/test_inference.py.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def normal_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2))


def chi2_sf(x: float, df: int) -> float:
    """Upper tail of the chi-square distribution: the regularised incomplete gamma Q(df/2, x/2)."""
    if x <= 0 or df < 1:
        return 1.0
    a, x = df / 2, x / 2
    log_front = -x + a * math.log(x) - math.lgamma(a)
    if x < a + 1:  # series for the lower tail
        term = total = 1 / a
        for n in range(1, 500):
            term *= x / (a + n)
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return max(0.0, 1 - total * math.exp(log_front))
    b, c = x + 1 - a, 1e300  # continued fraction for the upper tail (Lentz)
    d = h = 1 / b
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1 / (d if abs(d) > 1e-300 else 1e-300)
        c = b + an / c
        c = c if abs(c) > 1e-300 else 1e-300
        h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return min(1.0, h * math.exp(log_front))


def _tie_term(values: np.ndarray) -> float:
    counts = np.unique(values, return_counts=True)[1].astype(float)
    return float((counts ** 3 - counts).sum())


def correlation_p(r: float, n: int) -> float | None:
    """Two-sided p-value for a correlation, by Fisher's z transformation."""
    if r is None or n < 10:
        return None
    if abs(r) >= 1:
        return 0.0
    return 2 * normal_sf(abs(math.atanh(r)) * math.sqrt(n - 3))


def correlation_interval(r: float, n: int, z: float = 1.959964) -> tuple[float, float] | None:
    """A 95% confidence interval for Pearson r, by the same transformation."""
    if r is None or n < 10 or abs(r) >= 1:
        return None
    centre, spread = math.atanh(r), z / math.sqrt(n - 3)
    return math.tanh(centre - spread), math.tanh(centre + spread)


def kruskal(groups: list[np.ndarray]) -> dict | None:
    """Kruskal-Wallis H with tie correction; epsilon-squared is the share of rank variation between groups.

    With two groups this is the Mann-Whitney test, and `rank_biserial` is added: the chance a value
    from the first group exceeds one from the second, minus the reverse.
    """
    groups = [np.asarray(g, dtype=float) for g in groups]
    sizes = np.array([len(g) for g in groups])
    n = int(sizes.sum())
    if len(groups) < 2 or sizes.min() < 5:
        return None
    pooled = np.concatenate(groups)
    ranks = pd.Series(pooled).rank().to_numpy()
    totals = np.array([part.sum() for part in np.split(ranks, np.cumsum(sizes)[:-1])])
    correction = 1 - _tie_term(pooled) / (n ** 3 - n)
    if correction <= 0:
        return None  # every value is identical
    h = (12 / (n * (n + 1)) * float((totals ** 2 / sizes).sum()) - 3 * (n + 1)) / correction
    result = {"h": h, "p": chi2_sf(h, len(groups) - 1), "epsilon_squared": max(0.0, h / (n - 1)), "n": n}
    if len(groups) == 2:
        u = totals[0] - sizes[0] * (sizes[0] + 1) / 2
        result["rank_biserial"] = float(2 * u / (sizes[0] * sizes[1]) - 1)
    return result


def association(table: np.ndarray) -> dict | None:
    """Cramér's V (bias corrected) for a contingency table, with a chi-square test when counts allow."""
    table = np.asarray(table, dtype=float)
    table = table[table.sum(axis=1) > 0][:, table.sum(axis=0) > 0]
    n = table.sum()
    if min(table.shape) < 2 or n < 10:
        return None
    expected = np.outer(table.sum(axis=1), table.sum(axis=0)) / n
    chi2 = float(((table - expected) ** 2 / expected).sum())
    rows, cols = table.shape
    dof = (rows - 1) * (cols - 1)
    phi2 = max(0.0, chi2 / n - dof / (n - 1))
    r, k = rows - (rows - 1) ** 2 / (n - 1), cols - (cols - 1) ** 2 / (n - 1)
    v = math.sqrt(phi2 / min(r - 1, k - 1)) if min(r, k) > 1 else 0.0
    reliable = bool((expected >= 5).mean() >= 0.8 and expected.min() >= 1)
    return {"v": min(1.0, v), "chi2": chi2, "dof": dof, "p": chi2_sf(chi2, dof) if reliable else None,
            "reliable": reliable, "n": int(n)}


def adjust(p_values: list[float | None]) -> list[float | None]:
    """Benjamini-Hochberg adjustment across the tests that were actually run."""
    known = sorted((p, i) for i, p in enumerate(p_values) if p is not None)
    adjusted: list[float | None] = [None] * len(p_values)
    running = 1.0
    for rank in range(len(known), 0, -1):
        p, i = known[rank - 1]
        running = min(running, p * len(known) / rank)
        adjusted[i] = running
    return adjusted
