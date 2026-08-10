"""Normalization entry point.

Maps a provider's fixture payload into the common schema (a list of
``NormalizedMetric``). The per-provider mapping is the stable seam the worker
calls.
"""

from __future__ import annotations

from typing import List

from . import providers
from .schema import NormalizedMetric


def normalize_payload(provider: str, payload: dict) -> List[NormalizedMetric]:
    module = providers.get(provider)
    normalize = getattr(module, "normalize", None)
    if normalize is None:
        return []
    return normalize(payload)
