"""Oura payload reader and normalizer.

Oura posts daily summaries keyed by ``user_id`` and ``event_id``, with sleep as
ISO bedtime start/end plus average HRV and average heart rate, and steps under a
daily activity block.
"""

from __future__ import annotations

from typing import List

from ..schema import NormalizedMetric
from . import _util


def external_user_id(payload: dict) -> str:
    return str(payload["user_id"])


def event_id(payload: dict) -> str:
    return str(payload["event_id"])


def normalize(payload: dict) -> List[NormalizedMetric]:
    uid = external_user_id(payload)
    eid = event_id(payload)
    day = str(payload["day"])
    day_start = _util.day_start_iso(day)
    metrics: List[NormalizedMetric] = []

    sleep = payload.get("sleep") or {}
    if sleep.get("bedtime_start") and sleep.get("bedtime_end"):
        start = _util.parse_iso(sleep["bedtime_start"])
        end = _util.parse_iso(sleep["bedtime_end"])
        metrics.append(
            NormalizedMetric(
                provider="oura",
                external_user_id=uid,
                event_id=eid,
                metric_type="sleep",
                start_time=_util.iso_utc(start),
                end_time=_util.iso_utc(end),
                value=_util.minutes_between(start, end),
                unit="minutes",
            )
        )

    if sleep.get("average_hrv") is not None:
        metrics.append(
            NormalizedMetric(
                provider="oura",
                external_user_id=uid,
                event_id=eid,
                metric_type="hrv",
                start_time=day_start,
                end_time=None,
                value=float(sleep["average_hrv"]),
                unit="ms",
            )
        )

    if sleep.get("average_heart_rate") is not None:
        metrics.append(
            NormalizedMetric(
                provider="oura",
                external_user_id=uid,
                event_id=eid,
                metric_type="heart_rate",
                start_time=day_start,
                end_time=None,
                value=float(sleep["average_heart_rate"]),
                unit="bpm",
            )
        )

    activity = payload.get("daily_activity") or {}
    if activity.get("steps") is not None:
        metrics.append(
            NormalizedMetric(
                provider="oura",
                external_user_id=uid,
                event_id=eid,
                metric_type="steps",
                start_time=day_start,
                end_time=None,
                value=float(activity["steps"]),
                unit="count",
            )
        )

    return metrics
