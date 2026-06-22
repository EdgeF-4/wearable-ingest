"""Whoop payload reader and normalizer.

Whoop posts daily summaries keyed by ``user_id`` and ``id``, with sleep as ISO
start/end (trailing ``Z``), HRV as RMSSD in milliseconds and a resting heart
rate under recovery, and steps under a workout block. The calendar day is taken
from the sleep start.
"""

from __future__ import annotations

from typing import List

from ..schema import NormalizedMetric
from . import _util


def external_user_id(payload: dict) -> str:
    return str(payload["user_id"])


def event_id(payload: dict) -> str:
    return str(payload["id"])


def normalize(payload: dict) -> List[NormalizedMetric]:
    uid = external_user_id(payload)
    eid = event_id(payload)
    metrics: List[NormalizedMetric] = []

    sleep = payload.get("sleep") or {}
    day_start = None
    if sleep.get("start") and sleep.get("end"):
        start = _util.parse_iso(sleep["start"])
        end = _util.parse_iso(sleep["end"])
        day_start = _util.day_start_iso(start.date().isoformat())
        metrics.append(
            NormalizedMetric(
                provider="whoop",
                external_user_id=uid,
                event_id=eid,
                metric_type="sleep",
                start_time=_util.iso_utc(start),
                end_time=_util.iso_utc(end),
                value=_util.minutes_between(start, end),
                unit="minutes",
            )
        )
    if day_start is None:
        day_start = _util.day_start_iso(str(payload.get("day", "1970-01-01")))

    recovery = payload.get("recovery") or {}
    if recovery.get("hrv_rmssd_milli") is not None:
        metrics.append(
            NormalizedMetric(
                provider="whoop",
                external_user_id=uid,
                event_id=eid,
                metric_type="hrv",
                start_time=day_start,
                end_time=None,
                value=float(recovery["hrv_rmssd_milli"]),
                unit="ms",
            )
        )

    if recovery.get("resting_heart_rate") is not None:
        metrics.append(
            NormalizedMetric(
                provider="whoop",
                external_user_id=uid,
                event_id=eid,
                metric_type="heart_rate",
                start_time=day_start,
                end_time=None,
                value=float(recovery["resting_heart_rate"]),
                unit="bpm",
            )
        )

    workout = payload.get("workout") or {}
    if workout.get("steps") is not None:
        metrics.append(
            NormalizedMetric(
                provider="whoop",
                external_user_id=uid,
                event_id=eid,
                metric_type="steps",
                start_time=day_start,
                end_time=None,
                value=float(workout["steps"]),
                unit="count",
            )
        )

    return metrics
