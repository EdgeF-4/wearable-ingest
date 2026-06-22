"""Garmin payload reader and normalizer.

Garmin posts daily summaries keyed by ``userId`` and ``summaryId``, with sleep
expressed as an epoch start plus a duration in seconds, HRV in milliseconds, a
resting heart rate, and a step count.
"""

from __future__ import annotations

from typing import List

from ..schema import NormalizedMetric
from . import _util


def external_user_id(payload: dict) -> str:
    return str(payload["userId"])


def event_id(payload: dict) -> str:
    return str(payload["summaryId"])


def normalize(payload: dict) -> List[NormalizedMetric]:
    uid = external_user_id(payload)
    eid = event_id(payload)
    day = str(payload["calendarDate"])
    day_start = _util.day_start_iso(day)
    metrics: List[NormalizedMetric] = []

    sleep = payload.get("sleep")
    if sleep is not None:
        start = _util.from_epoch(sleep["startTimeInSeconds"])
        duration_seconds = float(sleep["durationInSeconds"])
        end = _util.from_epoch(sleep["startTimeInSeconds"] + duration_seconds)
        metrics.append(
            NormalizedMetric(
                provider="garmin",
                external_user_id=uid,
                event_id=eid,
                metric_type="sleep",
                start_time=_util.iso_utc(start),
                end_time=_util.iso_utc(end),
                value=duration_seconds / 60.0,
                unit="minutes",
            )
        )

    hrv = payload.get("hrv")
    if hrv is not None and hrv.get("lastNightAvgMillis") is not None:
        metrics.append(
            NormalizedMetric(
                provider="garmin",
                external_user_id=uid,
                event_id=eid,
                metric_type="hrv",
                start_time=day_start,
                end_time=None,
                value=float(hrv["lastNightAvgMillis"]),
                unit="ms",
            )
        )

    if payload.get("restingHeartRateInBeatsPerMinute") is not None:
        metrics.append(
            NormalizedMetric(
                provider="garmin",
                external_user_id=uid,
                event_id=eid,
                metric_type="heart_rate",
                start_time=day_start,
                end_time=None,
                value=float(payload["restingHeartRateInBeatsPerMinute"]),
                unit="bpm",
            )
        )

    if payload.get("steps") is not None:
        metrics.append(
            NormalizedMetric(
                provider="garmin",
                external_user_id=uid,
                event_id=eid,
                metric_type="steps",
                start_time=day_start,
                end_time=None,
                value=float(payload["steps"]),
                unit="count",
            )
        )

    return metrics
