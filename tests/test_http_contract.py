"""HTTP boundary checks for the public fixture service."""

from __future__ import annotations

import http.client
import json
import unittest
import urllib.error
import urllib.request
from urllib.parse import urlparse

from wearable_ingest.receiver import MAX_BODY_BYTES

from .support import fresh_store, running_server


def get_error(url: str) -> tuple[int, dict]:
    try:
        urllib.request.urlopen(url, timeout=5)
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, json.loads(exc.read())
    raise AssertionError("request unexpectedly succeeded")


def post_error(url: str, data: bytes, content_type="application/json") -> tuple[int, dict]:
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": content_type},
        method="POST",
    )
    try:
        urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, json.loads(exc.read())
    raise AssertionError("request unexpectedly succeeded")


class TestHttpContract(unittest.TestCase):
    def setUp(self):
        self.store = fresh_store()

    def assert_actionable(self, body):
        self.assertTrue(body.get("error"), body)
        self.assertTrue(body.get("next"), body)

    def test_json_responses_are_not_cached_or_sniffed(self):
        with running_server(self.store) as base:
            with urllib.request.urlopen(f"{base}/healthz", timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_unknown_connect_provider_is_rejected(self):
        with running_server(self.store) as base:
            status, body = get_error(f"{base}/connect/not-a-provider")
        self.assertEqual(status, 404)
        self.assertIn("unknown provider", body["error"])
        self.assert_actionable(body)

    def test_oauth_stub_never_returns_token_shaped_values(self):
        with running_server(self.store) as base:
            with urllib.request.urlopen(
                f"{base}/oauth/oura/callback?code=fixture-code", timeout=5
            ) as response:
                body = json.loads(response.read())
        self.assertEqual(body["exchange_status"], "simulated")
        self.assertNotIn("access_token", body)
        self.assertNotIn("refresh_token", body)

    def test_webhook_requires_json_content_type(self):
        with running_server(self.store) as base:
            request = urllib.request.Request(
                f"{base}/webhooks/oura",
                data=b"{}",
                headers={"Content-Type": "text/plain"},
                method="POST",
            )
            try:
                urllib.request.urlopen(request, timeout=5)
            except urllib.error.HTTPError as exc:
                with exc:
                    status = exc.code
                    body = json.loads(exc.read())
            else:
                self.fail("request unexpectedly succeeded")
        self.assertEqual(status, 415)
        self.assertIn("Content-Type", body["error"])
        self.assert_actionable(body)

    def test_webhook_rejects_oversized_body_before_reading_it(self):
        with running_server(self.store) as base:
            parsed = urlparse(base)
            connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
            connection.putrequest("POST", "/webhooks/oura")
            connection.putheader("Content-Type", "application/json")
            connection.putheader("Content-Length", str(MAX_BODY_BYTES + 1))
            connection.endheaders()
            response = connection.getresponse()
            body = json.loads(response.read())
            connection.close()
        self.assertEqual(response.status, 413)
        self.assertEqual(body["error"], "payload too large")
        self.assert_actionable(body)

    def test_webhook_rejects_negative_content_length(self):
        with running_server(self.store) as base:
            parsed = urlparse(base)
            connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
            connection.putrequest("POST", "/webhooks/oura")
            connection.putheader("Content-Type", "application/json")
            connection.putheader("Content-Length", "-1")
            connection.endheaders()
            response = connection.getresponse()
            body = json.loads(response.read())
            connection.close()
        self.assertEqual(response.status, 400)
        self.assert_actionable(body)
        self.assertIn("non-negative", body["next"])

    def test_malformed_json_explains_the_recovery(self):
        with running_server(self.store) as base:
            status, body = post_error(f"{base}/webhooks/oura", b"{")
        self.assertEqual(status, 400)
        self.assert_actionable(body)
        self.assertIn("fixtures/", body["next"])

    def test_non_object_json_explains_the_recovery(self):
        with running_server(self.store) as base:
            status, body = post_error(f"{base}/webhooks/oura", b"[]")
        self.assertEqual(status, 400)
        self.assert_actionable(body)

    def test_missing_fixture_field_names_the_example(self):
        with running_server(self.store) as base:
            status, body = post_error(f"{base}/webhooks/oura", b"{}")
        self.assertEqual(status, 400)
        self.assert_actionable(body)
        self.assertIn("fixtures/oura_daily.json", body["next"])

    def test_unknown_route_lists_valid_routes(self):
        with running_server(self.store) as base:
            status, body = get_error(f"{base}/missing")
        self.assertEqual(status, 404)
        self.assert_actionable(body)
        self.assertIn("/healthz", body["next"])

    def test_invalid_read_limit_is_rejected_with_valid_range(self):
        with running_server(self.store) as base:
            status, body = get_error(f"{base}/metrics?limit=many")
        self.assertEqual(status, 400)
        self.assert_actionable(body)
        self.assertIn("1 through 10000", body["next"])

    def test_out_of_range_read_limit_is_rejected_with_valid_range(self):
        with running_server(self.store) as base:
            status, body = get_error(f"{base}/metrics?limit=0")
        self.assertEqual(status, 400)
        self.assert_actionable(body)
        self.assertIn("1 through 10000", body["next"])

    def test_storage_failure_is_not_acknowledged(self):
        class UnavailableStore:
            def enqueue(self, *args, **kwargs):
                raise RuntimeError("database unavailable")

        with running_server(UnavailableStore()) as base:
            status, body = post_error(
                f"{base}/webhooks/oura",
                json.dumps(
                    {
                        "user_id": "test-user",
                        "event_id": "test-event",
                    }
                ).encode(),
            )
        self.assertEqual(status, 503)
        self.assert_actionable(body)
        self.assertIn("retry", body["next"])

    def test_read_storage_failure_has_a_retry_action(self):
        class UnavailableStore:
            def read_metrics(self, *args, **kwargs):
                raise RuntimeError("database unavailable")

        with running_server(UnavailableStore()) as base:
            status, body = get_error(f"{base}/metrics")
        self.assertEqual(status, 503)
        self.assert_actionable(body)
        self.assertIn("retry", body["next"])


if __name__ == "__main__":
    unittest.main()
