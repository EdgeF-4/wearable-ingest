"""Small time helpers shared by the provider normalizers.

Everything is emitted as ISO-8601 in UTC so the common schema never carries a
provider's local-time quirks downstream.
"""

from __future__ import annotations

from datetime import datetime, timezone


def from_epoch(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, tz=timezone.utc)


def parse_iso(value: str) -> datetime:
    """Parse an ISO-8601 timestamp, tolerating a trailing ``Z`` and naive times."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def day_start_iso(day: str) -> str:
    """ISO-8601 UTC midnight for a ``YYYY-MM-DD`` calendar day."""
    return f"{day}T00:00:00+00:00"


def minutes_between(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() / 60.0
