"""Garmin payload reader.

Garmin posts daily summaries keyed by ``userId`` and ``summaryId``. The
normalizer is added in P3; here we expose just the identity fields the receiver
needs to enqueue and dedupe.
"""

from __future__ import annotations


def external_user_id(payload: dict) -> str:
    return str(payload["userId"])


def event_id(payload: dict) -> str:
    return str(payload["summaryId"])
