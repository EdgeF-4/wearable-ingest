"""Normalization correctness, per provider.

Each provider's synthetic daily summary must map to the four common-schema
metrics with the right values, canonical units, and UTC timestamps.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from wearable_ingest.normalize import normalize_payload
from wearable_ingest.schema import CANONICAL_UNITS

from .support import load_fixture, metrics_by_type


class NormalizeMixin:
    def assert_common(self, metrics, provider, uid, eid):
        by_type = metrics_by_type(metrics)
        self.assertEqual(
            set(by_type), {"sleep", "hrv", "heart_rate", "steps"},
            "every provider summary should yield all four metric types",
        )
        for metric in metrics:
            self.assertEqual(metric.provider, provider)
            self.assertEqual(metric.external_user_id, uid)
            self.assertEqual(metric.event_id, eid)
            self.assertEqual(metric.unit, CANONICAL_UNITS[metric.metric_type])
            self.assertTrue(metric.start_time.endswith("+00:00"))
        return by_type


class TestGarmin(NormalizeMixin, unittest.TestCase):
    def test_normalizes_daily_summary(self):
        payload = load_fixture("garmin_daily.json")
        metrics = normalize_payload("garmin", payload)
        by_type = self.assert_common(metrics, "garmin", "garmin-user-001", "garmin-2026-02-23")

        self.assertAlmostEqual(by_type["sleep"].value, 27180 / 60.0)
        self.assertEqual(by_type["hrv"].value, 58.0)
        self.assertEqual(by_type["heart_rate"].value, 52.0)
        self.assertEqual(by_type["steps"].value, 8423.0)

        start = datetime.fromtimestamp(1740351000, tz=timezone.utc)
        end = start + timedelta(seconds=27180)
        self.assertEqual(by_type["sleep"].start_time, start.isoformat())
        self.assertEqual(by_type["sleep"].end_time, end.isoformat())


class TestOura(NormalizeMixin, unittest.TestCase):
    def test_normalizes_daily_summary(self):
        payload = load_fixture("oura_daily.json")
        metrics = normalize_payload("oura", payload)
        by_type = self.assert_common(metrics, "oura", "oura-user-001", "oura-2026-02-23")

        # 23:10 -> 06:45 next day = 7h35m = 455 minutes
        self.assertAlmostEqual(by_type["sleep"].value, 455.0)
        self.assertEqual(by_type["hrv"].value, 61.0)
        self.assertEqual(by_type["heart_rate"].value, 54.0)
        self.assertEqual(by_type["steps"].value, 9120.0)
        self.assertEqual(by_type["sleep"].start_time, "2026-02-23T23:10:00+00:00")
        self.assertEqual(by_type["sleep"].end_time, "2026-02-24T06:45:00+00:00")


class TestWhoop(NormalizeMixin, unittest.TestCase):
    def test_normalizes_daily_summary(self):
        payload = load_fixture("whoop_daily.json")
        metrics = normalize_payload("whoop", payload)
        by_type = self.assert_common(metrics, "whoop", "whoop-user-001", "whoop-2026-02-23")

        # 23:30 -> 07:05 next day = 7h35m = 455 minutes
        self.assertAlmostEqual(by_type["sleep"].value, 455.0)
        self.assertEqual(by_type["hrv"].value, 63.5)
        self.assertEqual(by_type["heart_rate"].value, 50.0)
        self.assertEqual(by_type["steps"].value, 7600.0)
        # trailing Z parsed to +00:00
        self.assertEqual(by_type["sleep"].start_time, "2026-02-23T23:30:00+00:00")
        self.assertEqual(by_type["sleep"].end_time, "2026-02-24T07:05:00+00:00")
        # day-anchored metrics use the sleep-start calendar day
        self.assertEqual(by_type["hrv"].start_time, "2026-02-23T00:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
