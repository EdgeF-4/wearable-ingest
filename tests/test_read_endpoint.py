"""The read endpoint and the Postgres backend's dialect.

The read endpoint returns normalized metrics filtered by provider, user, or
metric type. The Postgres dialect is checked structurally (no live database) so
this stays offline.
"""

from __future__ import annotations

import unittest

from wearable_ingest import worker
from wearable_ingest.store import Store

from .support import fresh_store, http_get, load_fixture, running_server


class TestReadEndpoint(unittest.TestCase):
    def setUp(self):
        self.store = fresh_store()
        self.store.enqueue("garmin", "garmin-2026-02-23", load_fixture("garmin_daily.json"))
        self.store.enqueue("oura", "oura-2026-02-23", load_fixture("oura_daily.json"))
        worker.drain(self.store)

    def test_returns_all_metrics(self):
        with running_server(self.store) as base:
            status, body = http_get(f"{base}/metrics")
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 8)  # 4 garmin + 4 oura
        self.assertEqual(len(body["metrics"]), 8)
        sample = body["metrics"][0]
        self.assertEqual(
            set(sample),
            {
                "provider",
                "external_user_id",
                "event_id",
                "metric_type",
                "start_time",
                "end_time",
                "value",
                "unit",
            },
        )

    def test_filter_by_provider(self):
        with running_server(self.store) as base:
            _, body = http_get(f"{base}/metrics?provider=garmin")
        self.assertEqual(body["count"], 4)
        self.assertTrue(all(m["provider"] == "garmin" for m in body["metrics"]))

    def test_filter_by_metric_type(self):
        with running_server(self.store) as base:
            _, body = http_get(f"{base}/metrics?metric_type=sleep")
        self.assertEqual(body["count"], 2)
        self.assertTrue(all(m["metric_type"] == "sleep" for m in body["metrics"]))

    def test_filter_by_user(self):
        with running_server(self.store) as base:
            _, body = http_get(f"{base}/metrics?external_user_id=oura-user-001")
        self.assertEqual(body["count"], 4)
        self.assertTrue(all(m["external_user_id"] == "oura-user-001" for m in body["metrics"]))


class TestPostgresDialect(unittest.TestCase):
    """Structural checks on the Postgres backend that need no live database."""

    def test_dialect_and_overrides(self):
        from wearable_ingest.store_postgres import PostgresStore

        self.assertTrue(issubclass(PostgresStore, Store))
        self.assertEqual(PostgresStore.ph, "%s")
        self.assertEqual(PostgresStore.now_sql, "now()")
        # claim_next must be overridden for FOR UPDATE SKIP LOCKED.
        self.assertIn("claim_next", PostgresStore.__dict__)
        self.assertIn("ensure_schema", PostgresStore.__dict__)

    def test_schema_creation_is_serialized_for_parallel_services(self):
        import inspect

        from wearable_ingest.store_postgres import PostgresStore

        source = inspect.getsource(PostgresStore.ensure_schema)
        self.assertIn("pg_advisory_xact_lock", source)


if __name__ == "__main__":
    unittest.main()
