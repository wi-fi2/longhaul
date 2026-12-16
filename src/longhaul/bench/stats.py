"""Small-sample statistics for the study. Pure Python; the suites here have tens of tasks."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence


def pass_hat_k(n: int, c: int, k: int) -> float:
    """tau-bench's unbiased estimate of the chance that k fresh trials all pass, from c passes in n trials."""
    if k > n:
        raise ValueError(f"need at least k={k} trials, have {n}")
    return math.comb(c, k) / math.comb(n, k)


def bootstrap_ci(values: Sequence[float], *, n_boot: int = 4000, alpha: float = 0.05, seed: int = 0) -> tuple[float, float, float]:
    """Mean with a percentile bootstrap interval. For paired comparisons pass the per-task differences."""
    if not values:
        return 0.0, 0.0, 0.0
    mean = sum(values) / len(values)
    if len(values) == 1:
        return mean, mean, mean
    rng, n = random.Random(seed), len(values)
    means = sorted(sum(rng.choices(values, k=n)) / n for _ in range(n_boot))
    return mean, means[int(alpha / 2 * n_boot)], means[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def sign_test(worse: int, better: int) -> float:
    """Two-sided exact sign test on the pairs that moved; on 0/1 outcomes it is the exact McNemar test."""
    n = worse + better
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(worse, better) + 1)) / 2**n
    return min(1.0, 2 * tail)



def min_tasks_for_significance(n_tasks: int, alpha: float = 0.05) -> int | None:
    """The fewest tasks that must all move one way for a two-sided sign test to reach p < alpha (None: never)."""
    return next((m for m in range(1, n_tasks + 1) if sign_test(0, m) < alpha), None)
