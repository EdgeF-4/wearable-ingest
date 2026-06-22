"""Normalization entry point.

Maps a provider's raw webhook payload into the common schema (a list of
``NormalizedMetric``). The per-provider mapping is implemented in P3; this is
the stable seam the worker calls.
"""

from __future__ import annotations

from typing import List

from . import providers
from .schema import NormalizedMetric


def normalize_payload(provider: str, payload: dict) -> List[NormalizedMetric]:
    module = providers.get(provider)
    normalize = getattr(module, "normalize", None)
    if normalize is None:
        # Per-provider normalization lands in P3.
        return []
    return normalize(payload)
