"""The few statistics the results use, written out so each line can be explained.

With 5 runs per scenario a p-value would promise more than the data holds. We report the count (k of n), an
interval that says how wide the doubt is (Wilson's), and say in words whether two intervals overlap.
"""

from __future__ import annotations

import math
import statistics

Z95 = 1.959964  # the normal distribution's 97.5th percentile: a 95 % interval


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """The 95 % Wilson score interval for k successes in n tries, as fractions (0..1).

    Better than "k/n ± something" for small n and for k near 0 or n: it never leaves [0, 1].
    n = 0 knows nothing: (0, 1).
    """
    if n <= 0:
        return (0.0, 1.0)
    if not 0 <= k <= n:
        raise ValueError(f"k={k} must be between 0 and n={n}")
    p = k / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return (max(0.0, centre - half), min(1.0, centre + half))


def overlap(a: tuple[float, float], b: tuple[float, float]) -> bool:
    """Do two intervals share a point? If so the data cannot tell the two proportions apart."""
    return a[0] <= b[1] and b[0] <= a[1]


def median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def mean_sd(values: list[float]) -> tuple[float | None, float | None]:
    """Mean and sample standard deviation; the sd needs two values, else None (one run has no spread to show)."""
    if not values:
        return (None, None)
    return (statistics.fmean(values), statistics.stdev(values) if len(values) > 1 else None)
