"""The common schema every provider payload is normalized into.

A wearable webhook delivery is reduced to a flat list of measurements. Each
measurement is one ``NormalizedMetric``: a single value of a single type,
attributed to a provider, a user, and the source event. Storing one row per
measurement keeps querying uniform across providers and metric types.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional

# The four metric families this service understands.
METRIC_TYPES = ("sleep", "hrv", "heart_rate", "steps")

# Canonical unit for each metric type. Normalizers must emit these units so a
# downstream consumer never has to know which provider the row came from.
CANONICAL_UNITS = {
    "sleep": "minutes",   # total sleep duration
    "hrv": "ms",          # heart rate variability (rmssd / nightly average)
    "heart_rate": "bpm",  # resting / average heart rate
    "steps": "count",     # step count for the day
}


@dataclass(frozen=True)
class NormalizedMetric:
    """One normalized measurement in the common schema."""

    provider: str
    external_user_id: str
    event_id: str
    metric_type: str
    start_time: str            # ISO-8601, UTC
    end_time: Optional[str]    # ISO-8601, UTC, or None for instantaneous metrics
    value: float
    unit: str

    def __post_init__(self) -> None:
        if self.metric_type not in METRIC_TYPES:
            raise ValueError(
                f"unknown metric_type {self.metric_type!r}; "
                f"expected one of {METRIC_TYPES}"
            )
        expected_unit = CANONICAL_UNITS[self.metric_type]
        if self.unit != expected_unit:
            raise ValueError(
                f"{self.metric_type} must use unit {expected_unit!r}, got {self.unit!r}"
            )

    def as_dict(self) -> dict:
        return asdict(self)
