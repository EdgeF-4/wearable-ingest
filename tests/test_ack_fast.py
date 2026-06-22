"""Ack-fast: the receiver returns before any processing happens.

The webhook handler only validates and enqueues. It never normalizes or writes
metrics, so the provider's request returns without waiting on the worker. These
tests prove that both structurally (no metrics exist until the worker runs) and
directly (the receiver still returns 200 while a worker is blocked mid-process).
"""

from __future__ import annotations

import threading
import time
import unittest

from wearable_ingest import worker

from .support import fresh_store, http_post, load_fixture, running_server


def _wait_until(predicate, timeout=5.0, interval=0.01):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class TestAckFast(unittest.TestCase):
    def test_receiver_enqueues_without_processing(self):
        store = fresh_store()
        payload = load_fixture("garmin_daily.json")

        with running_server(store) as base:
            status, body = http_post(f"{base}/webhooks/garmin", payload)

        # The receiver has returned. Processing has not happened.
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "accepted")
        self.assertEqual(store.queue_depth("pending"), 1, "delivery is queued")
        self.assertEqual(store.count_metrics(), 0, "nothing normalized or written yet")
        self.assertEqual(store.count_processed_events(), 0)

        # Only the worker turns the queued delivery into metrics.
        worker.drain(store)
        self.assertEqual(store.count_metrics(), 4)
        self.assertEqual(store.queue_depth("pending"), 0)

    def test_many_deliveries_all_accepted_none_processed(self):
        store = fresh_store()
        payloads = [
            ("garmin", load_fixture("garmin_daily.json")),
            ("oura", load_fixture("oura_daily.json")),
            ("whoop", load_fixture("whoop_daily.json")),
        ]
        with running_server(store) as base:
            for provider, payload in payloads:
                status, _ = http_post(f"{base}/webhooks/{provider}", payload)
                self.assertEqual(status, 200)

        self.assertEqual(store.queue_depth("pending"), 3)
        self.assertEqual(store.count_metrics(), 0)

        worker.drain(store)
        self.assertEqual(store.count_metrics(), 12)  # 4 per provider

    def test_receiver_returns_while_worker_blocked(self):
        """Even with a worker stuck mid-processing, the receiver returns fast."""
        store = fresh_store()
        payload = load_fixture("oura_daily.json")

        gate = threading.Event()
        original_normalize = worker.normalize_payload

        def blocking_normalize(provider, raw):
            gate.wait(timeout=5)
            return original_normalize(provider, raw)

        worker.normalize_payload = blocking_normalize
        stop = threading.Event()

        def run_worker():
            while not stop.is_set():
                if not worker.process_one(store):
                    time.sleep(0.005)

        worker_thread = threading.Thread(target=run_worker, daemon=True)
        worker_thread.start()
        try:
            with running_server(store) as base:
                started = time.monotonic()
                status, _ = http_post(f"{base}/webhooks/oura", payload)
                elapsed = time.monotonic() - started

            # The receiver returned promptly while the worker is blocked in
            # normalization, so no metrics exist yet.
            self.assertEqual(status, 200)
            self.assertLess(elapsed, 2.0, "receiver should not wait on the worker")
            self.assertEqual(store.count_metrics(), 0)

            # Release the worker; processing now completes.
            gate.set()
            self.assertTrue(
                _wait_until(lambda: store.count_metrics() == 4),
                "worker should finish once unblocked",
            )
        finally:
            stop.set()
            gate.set()
            worker.normalize_payload = original_normalize
            worker_thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
