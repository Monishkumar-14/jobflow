"""Exponential backoff with bounded jitter for automatic job retries."""

import random


def compute_backoff_seconds(
    attempt: int,
    *,
    base_delay_seconds: float = 5.0,
    multiplier: float = 2.0,
    max_delay_seconds: float = 300.0,
    jitter_ratio: float = 0.2,
    rng: random.Random | None = None,
) -> float:
    """Compute retry delay in seconds with exponential backoff and additive jitter.

    Example (base=5, multiplier=2, jitter_ratio=0):
        attempt=1 -> 5.0s
        attempt=2 -> 10.0s
        attempt=3 -> 20.0s
    """
    effective_attempt = max(1, attempt)
    raw = base_delay_seconds * (multiplier ** (effective_attempt - 1))
    capped = min(raw, max_delay_seconds)

    if jitter_ratio <= 0:
        return round(capped, 3)

    generator = rng or random.Random()
    jitter_max = capped * jitter_ratio
    jitter = generator.uniform(0.0, jitter_max)
    return round(min(capped + jitter, max_delay_seconds), 3)
