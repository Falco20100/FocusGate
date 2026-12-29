"""Random check interval."""

from __future__ import annotations

import random

MIN_INTERVAL_S = 2
MAX_INTERVAL_S = 300


def next_delay(min_s: float, max_s: float, rng: random.Random | None = None) -> float:
    """Uniform random delay in [min_s, max_s] seconds."""
    if max_s < min_s:
        min_s, max_s = max_s, min_s
    r = rng or random
    return r.uniform(min_s, max_s)


def credit_cap(min_s: float, max_s: float) -> float:
    """Maximum gap (seconds) between two checks that can still earn study credit."""
    return max(max_s * 2.0, 10.0)
