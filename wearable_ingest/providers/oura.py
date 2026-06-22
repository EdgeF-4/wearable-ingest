"""Oura payload reader.

Oura posts daily summaries keyed by ``user_id`` and ``event_id``. The normalizer
is added in P3; here we expose just the identity fields the receiver needs.
"""

from __future__ import annotations


def external_user_id(payload: dict) -> str:
    return str(payload["user_id"])


def event_id(payload: dict) -> str:
    return str(payload["event_id"])
