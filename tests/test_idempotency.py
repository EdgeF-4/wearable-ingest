"""Idempotency: redelivering the same event never double-counts.

Providers retry and replay webhooks, so the same event id can arrive many times.
Processing must dedupe on ``(provider, event_id)`` and keep metric counts stable.
"""

from __future__ import annotations

import unittest

from wearable_ingest import worker

from .support import fresh_store, load_fixture


class TestIdempotency(unittest.TestCase):
    def test_triple_delivery_writes_once(self):
        store = fresh_store()
        payload = load_fixture("oura_daily.json")

        # The same event delivered three times (provider retries / replays).
        for _ in range(3):
            store.enqueue("oura", "oura-2026-02-23", payload)
        processed = worker.drain(store)

        self.assertEqual(processed, 3, "all three queue jobs are consumed")
        self.assertEqual(store.count_processed_events(), 1, "event recorded once")
        self.assertEqual(store.count_metrics(), 4, "four metrics, written once")
        self.assertEqual(store.count_metrics(metric_type="sleep"), 1)
        self.assertEqual(store.queue_depth("done"), 3, "every delivery acked as done")

    def test_redelivery_after_processing_is_noop(self):
        store = fresh_store()
        payload = load_fixture("whoop_daily.json")

        store.enqueue("whoop", "whoop-2026-02-23", payload)
        worker.drain(store)
        baseline = store.count_metrics()
        self.assertEqual(baseline, 4)

        # Same event arrives again much later.
        store.enqueue("whoop", "whoop-2026-02-23", payload)
        worker.drain(store)

        self.assertEqual(store.count_metrics(), baseline, "counts stay stable")
        self.assertEqual(store.count_processed_events(), 1)

    def test_process_event_returns_false_on_duplicate(self):
        store = fresh_store()
        payload = load_fixture("garmin_daily.json")

        store.enqueue("garmin", "garmin-2026-02-23", payload)
        first = store.claim_next()
        self.assertTrue(store.process_event(first, []))

        store.enqueue("garmin", "garmin-2026-02-23", payload)
        second = store.claim_next()
        self.assertFalse(store.process_event(second, []), "duplicate is a no-op")

    def test_same_event_id_distinct_providers_are_independent(self):
        store = fresh_store()
        # Identical event id strings from two providers must not collide.
        store.enqueue("garmin", "shared-id", load_fixture("garmin_daily.json"))
        store.enqueue("oura", "shared-id", load_fixture("oura_daily.json"))
        worker.drain(store)
        self.assertEqual(store.count_processed_events(), 2)


if __name__ == "__main__":
    unittest.main()
