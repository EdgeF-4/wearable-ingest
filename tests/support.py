"""Shared test helpers."""

from __future__ import annotations

import json
import os

from wearable_ingest.store import SqliteStore

_FIXTURE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "fixtures")


def load_fixture(name: str) -> dict:
    with open(os.path.join(_FIXTURE_DIR, name), "r", encoding="utf-8") as handle:
        return json.load(handle)


def fresh_store() -> SqliteStore:
    store = SqliteStore(":memory:")
    store.ensure_schema()
    return store


def metrics_by_type(metrics):
    return {m.metric_type: m for m in metrics}
