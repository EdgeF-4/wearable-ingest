"""Failure paths tell an operator what to do next."""

from __future__ import annotations

import errno
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

from scripts import smoke
from wearable_ingest import worker
from wearable_ingest.__main__ import actionable_error
from wearable_ingest.config import load_config
from wearable_ingest.store import SqliteStore

from .support import fresh_store, load_fixture


class TestCliFailureActions(unittest.TestCase):
    def test_occupied_port_names_an_alternate_port(self):
        message = actionable_error(OSError(errno.EADDRINUSE, "occupied"), "web")
        self.assertIn("already in use", message)
        self.assertIn("WEARABLE_INGEST_PORT=18081", message)

    def test_unknown_backend_names_the_valid_values(self):
        message = actionable_error(
            ValueError("unknown database backend: 'memory'"),
            "worker",
        )
        self.assertIn("sqlite or postgres", message)

    def test_bad_config_explains_how_to_restore_defaults(self):
        error = json.JSONDecodeError("bad", "{", 1)
        message = actionable_error(error, "web")
        self.assertIn("config.json", message)
        self.assertIn("Next:", message)

    def test_config_rejects_out_of_range_port_with_action(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"server": {"port": 70000}}, handle)
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(ValueError) as caught:
                    load_config(path)
        message = actionable_error(caught.exception, "web")
        self.assertIn("1 through 65535", message)
        self.assertIn("Next:", message)


class TestSmokeFailureActions(unittest.TestCase):
    def test_unreachable_receiver_names_the_startup_action(self):
        with mock.patch.object(
            smoke.urllib.request,
            "urlopen",
            side_effect=urllib.error.URLError("connection refused"),
        ):
            with self.assertRaises(smoke.SmokeFailure) as caught:
                smoke.request_json("http://127.0.0.1:18080/healthz")
        self.assertIn("start both the receiver and worker", str(caught.exception))

    def test_dropped_connection_names_the_recovery_action(self):
        with mock.patch.object(
            smoke.urllib.request,
            "urlopen",
            side_effect=ConnectionResetError("peer reset"),
        ):
            with self.assertRaises(smoke.SmokeFailure) as caught:
                smoke.request_json("http://127.0.0.1:18080/healthz")
        message = str(caught.exception)
        self.assertIn("ConnectionResetError", message)
        self.assertIn("Next:", message)
        self.assertIn("inspect the receiver output", message)


class TestWorkerFailureActions(unittest.TestCase):
    def test_bad_job_is_marked_failed_with_redelivery_action(self):
        store = fresh_store()
        store.enqueue("unsupported", "bad-event", {})

        with self.assertRaises(Exception):
            worker.process_one(store)

        with store._txn() as cursor:
            cursor.execute(
                "SELECT status, last_error FROM ingest_queue WHERE event_id = ?",
                ("bad-event",),
            )
            status, last_error = cursor.fetchone()
        self.assertEqual(status, "failed")
        self.assertIn("Next:", last_error)
        self.assertIn("redeliver", last_error)

    def test_sqlite_queue_survives_process_store_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "wearable.db")
            first = SqliteStore(path)
            first.ensure_schema()
            payload = load_fixture("oura_daily.json")
            first.enqueue("oura", payload["event_id"], payload)
            first.close()

            reopened = SqliteStore(path)
            reopened.ensure_schema()
            self.assertEqual(reopened.queue_depth("pending"), 1)
            worker.drain(reopened)
            self.assertEqual(reopened.queue_depth("done"), 1)
            self.assertEqual(reopened.count_metrics(), 4)
            reopened.close()


if __name__ == "__main__":
    unittest.main()
