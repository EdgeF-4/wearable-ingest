"""The queue worker.

Claims pending jobs and processes them. Processing is idempotent: it dedupes on
the provider event id and writes the normalized metrics in one transaction (see
``Store.process_event``). The worker can run as a long-lived loop or be driven
one job at a time, which is what the tests do.
"""

from __future__ import annotations

import json
import time

from .normalize import normalize_payload
from .store import Store


def process_one(store: Store) -> bool:
    """Claim and process a single job. Returns False when the queue is empty."""
    job = store.claim_next()
    if job is None:
        return False
    try:
        payload = json.loads(job["payload"])
        metrics = normalize_payload(job["provider"], payload)
        store.process_event(job, metrics)
    except Exception as exc:  # noqa: BLE001 - record and move on
        store.mark_failed(
            job["id"],
            f"{type(exc).__name__}: {exc}. "
            "Next: fix the fixture payload or its provider adapter, then redeliver the event.",
        )
        raise
    return True


def drain(store: Store) -> int:
    """Process every currently-pending job. Returns how many were processed."""
    processed = 0
    while process_one(store):
        processed += 1
    return processed


def run_forever(store: Store, poll_seconds: float = 1.0) -> None:
    store.reset_in_flight()
    print("worker started")
    while True:
        if not process_one(store):
            time.sleep(poll_seconds)
