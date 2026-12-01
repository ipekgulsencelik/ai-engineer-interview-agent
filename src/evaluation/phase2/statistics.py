"""Agreement statistics for Phase 2 (0-10 rubric scores).

- quadratic_weighted_kappa: Cohen's kappa for ordinal scores (scores are
  rounded to integers 0..10). Disagreeing by 1 point costs far less than by
  7, unlike unweighted kappa, which treats every disagreement alike and is
  therefore uninformative on an 11-point scale.
- band_kappa: unweighted Cohen's kappa on the bands the interview acts on:
  weak (<= 4), medium, strong (>= 8) -- the level-transition thresholds of
  decision 7.
- fleiss_band_kappa: the same bands for 3+ raters.
- pearson / spearman with two-sided p-value; Pearson with a 95% Fisher-z
  confidence interval.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from scipy import stats

WEAK_MAX = 4.0
STRONG_MIN = 8.0
BANDS = ("weak", "medium", "strong")


def band(score: float) -> str:
    if score <= WEAK_MAX:
        return "weak"
    if score >= STRONG_MIN:
        return "strong"
    return "medium"


@dataclass(frozen=True, slots=True)
class Correlation:
    r: float
    p_value: float
    n: int
    ci_low: float | None = None
    ci_high: float | None = None


def _check(x: Sequence[float], y: Sequence[float]) -> None:
    if len(x) != len(y):
        raise ValueError("Score lists must have the same length.")
    if len(x) < 3:
        raise ValueError("At least 3 paired scores are needed.")


def pearson(x: Sequence[float], y: Sequence[float]) -> Correlation:
    _check(x, y)
    if len(set(x)) < 2 or len(set(y)) < 2:
        return Correlation(r=float("nan"), p_value=float("nan"), n=len(x))
    result = stats.pearsonr(x, y)
    r = float(result.statistic)
    low = high = None
    if len(x) > 3 and abs(r) < 1:
        z = math.atanh(r)
        half = 1.959964 / math.sqrt(len(x) - 3)
        low, high = math.tanh(z - half), math.tanh(z + half)
    return Correlation(r=r, p_value=float(result.pvalue), n=len(x), ci_low=low, ci_high=high)


def spearman(x: Sequence[float], y: Sequence[float]) -> Correlation:
    _check(x, y)
    if len(set(x)) < 2 or len(set(y)) < 2:
        return Correlation(r=float("nan"), p_value=float("nan"), n=len(x))
    result = stats.spearmanr(x, y)
    return Correlation(r=float(result.statistic), p_value=float(result.pvalue), n=len(x))


def mean_absolute_error(x: Sequence[float], y: Sequence[float]) -> float:
    _check(x, y)
    return sum(abs(a - b) for a, b in zip(x, y, strict=True)) / len(x)


def mean_difference(x: Sequence[float], y: Sequence[float]) -> float:
    """Mean of y - x: positive when y (e.g. the LLM) scores higher."""
    _check(x, y)
    return sum(b - a for a, b in zip(x, y, strict=True)) / len(x)


def _cohen(a: Sequence[int], b: Sequence[int], categories: int, weighted: bool) -> float:
    n = len(a)
    observed = [[0.0] * categories for _ in range(categories)]
    for i, j in zip(a, b, strict=True):
        observed[i][j] += 1
    row = [sum(observed[i]) for i in range(categories)]
    col = [sum(observed[i][j] for i in range(categories)) for j in range(categories)]

    def weight(i: int, j: int) -> float:
        if not weighted:
            return 0.0 if i == j else 1.0
        return ((i - j) / (categories - 1)) ** 2

    disagreement_observed = sum(
        weight(i, j) * observed[i][j] for i in range(categories) for j in range(categories)
    )
    disagreement_expected = sum(
        weight(i, j) * row[i] * col[j] / n for i in range(categories) for j in range(categories)
    )
    if disagreement_expected == 0:
        return 1.0 if disagreement_observed == 0 else float("nan")
    return 1 - disagreement_observed / disagreement_expected


def quadratic_weighted_kappa(x: Sequence[float], y: Sequence[float]) -> float:
    _check(x, y)
    a = [int(round(v)) for v in x]
    b = [int(round(v)) for v in y]
    return _cohen(a, b, categories=11, weighted=True)


def band_kappa(x: Sequence[float], y: Sequence[float]) -> float:
    _check(x, y)
    index = {name: i for i, name in enumerate(BANDS)}
    return _cohen(
        [index[band(v)] for v in x],
        [index[band(v)] for v in y],
        categories=len(BANDS),
        weighted=False,
    )


def band_agreement(x: Sequence[float], y: Sequence[float]) -> float:
    _check(x, y)
    return sum(band(a) == band(b) for a, b in zip(x, y, strict=True)) / len(x)


def fleiss_band_kappa(ratings: Sequence[Sequence[float]]) -> float:
    """Fleiss' kappa on bands; ratings[i] are all raters' scores for item i."""
    if len(ratings) < 2:
        raise ValueError("At least 2 items are needed.")
    raters = len(ratings[0])
    if raters < 2 or any(len(item) != raters for item in ratings):
        raise ValueError("Every item needs the same number (>= 2) of ratings.")
    counts = [[sum(band(s) == b for s in item) for b in BANDS] for item in ratings]
    n_items = len(counts)
    p_j = [sum(row[j] for row in counts) / (n_items * raters) for j in range(len(BANDS))]
    p_i = [(sum(c * c for c in row) - raters) / (raters * (raters - 1)) for row in counts]
    p_bar = sum(p_i) / n_items
    p_e = sum(p * p for p in p_j)
    if p_e == 1:
        return 1.0 if p_bar == 1 else float("nan")
    return (p_bar - p_e) / (1 - p_e)


def interpret_kappa(kappa: float) -> str:
    """Landis & Koch (1977) bands."""
    if math.isnan(kappa):
        return "undefined"
    if kappa < 0:
        return "poor"
    for limit, label in ((0.2, "slight"), (0.4, "fair"), (0.6, "moderate"), (0.8, "substantial")):
        if kappa <= limit:
            return label
    return "almost perfect"
