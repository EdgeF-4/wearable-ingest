"""Provider registry.

Each provider module knows how to read its own webhook payload: the user id,
the event id (the dedupe key), and, from P3 on, how to normalize the payload
into the common schema.
"""

from __future__ import annotations

from typing import Tuple

from . import garmin, oura, whoop

_REGISTRY = {
    "garmin": garmin,
    "oura": oura,
    "whoop": whoop,
}

SUPPORTED = tuple(sorted(_REGISTRY))


class UnknownProvider(Exception):
    """Raised when a provider name has no registered module."""


def get(name: str):
    try:
        return _REGISTRY[name]
    except KeyError as exc:
        raise UnknownProvider(name) from exc


def identify(name: str, payload: dict) -> Tuple[str, str]:
    """Return ``(external_user_id, event_id)`` for a provider's payload."""
    module = get(name)
    return module.external_user_id(payload), module.event_id(payload)
