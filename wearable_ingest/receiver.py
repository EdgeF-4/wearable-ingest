"""The ack-fast webhook receiver.

A stdlib threaded HTTP server. The webhook path does the least possible work:
parse a bounded JSON body, pull the user id and event id, write one queue row,
and return 200. Normalization and metric writes happen later in the worker. The
acknowledgement still waits for the durable queue insert.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import oauth, providers
from .store import Store

MAX_BODY_BYTES = 1024 * 1024


class _Handler(BaseHTTPRequestHandler):
    server_version = "wearable-ingest"
    protocol_version = "HTTP/1.1"

    # Keep the server quiet; tests and demos do not want per-request noise.
    def log_message(self, *args) -> None:  # noqa: D401
        return

    @property
    def store(self) -> Store:
        return self.server.store  # type: ignore[attr-defined]

    def _send_json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, code: int, error: str, next_step: str) -> None:
        """Return a bounded error plus the exact recovery action."""
        self._send_json(code, {"error": error, "next": next_step})

    def _unknown_provider(self, provider: str) -> bool:
        if provider in providers.SUPPORTED:
            return False
        supported = ", ".join(providers.SUPPORTED)
        self._send_error(
            404,
            f"unknown provider {provider!r}",
            f"Use one of: {supported}.",
        )
        return True

    # -- routing -------------------------------------------------------------

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        segs = [s for s in parsed.path.split("/") if s]
        if segs == ["healthz"]:
            return self._send_json(200, {"status": "ok"})
        if len(segs) == 2 and segs[0] == "connect":
            if self._unknown_provider(segs[1]):
                return None
            return self._send_json(200, oauth.authorize_url(segs[1]))
        if len(segs) == 3 and segs[0] == "oauth" and segs[2] == "callback":
            if self._unknown_provider(segs[1]):
                return None
            code = parse_qs(parsed.query).get("code", ["stub-code"])[0]
            return self._send_json(200, oauth.exchange_code(segs[1], code))
        if segs == ["metrics"]:
            return self._read_metrics(parse_qs(parsed.query))
        return self._send_error(
            404,
            f"route {parsed.path!r} was not found",
            "Use GET /healthz, GET /metrics, or a documented provider route.",
        )

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        segs = [s for s in parsed.path.split("/") if s]
        if len(segs) == 2 and segs[0] == "webhooks":
            return self._accept_webhook(segs[1])
        return self._send_error(
            404,
            f"route {parsed.path!r} was not found",
            "POST fixture deliveries to /webhooks/garmin, /webhooks/oura, or /webhooks/whoop.",
        )

    # -- handlers ------------------------------------------------------------

    def _accept_webhook(self, provider: str) -> None:
        if self._unknown_provider(provider):
            return None

        media_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/json" and not media_type.endswith("+json"):
            return self._send_error(
                415,
                "Content-Type must be JSON",
                "Send the request with Content-Type: application/json.",
            )

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._send_error(
                400,
                "invalid Content-Length",
                "Set Content-Length to the request body's byte count.",
            )
        if length < 0:
            return self._send_error(
                400,
                "Content-Length cannot be negative",
                "Set Content-Length to the request body's non-negative byte count.",
            )
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            return self._send_error(
                413,
                "payload too large",
                f"Send at most {MAX_BODY_BYTES} bytes.",
            )
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._send_error(
                400,
                "invalid JSON body",
                "Send one valid UTF-8 JSON object; compare with the matching file in fixtures/.",
            )
        if not isinstance(payload, dict):
            return self._send_error(
                400,
                "payload must be a JSON object",
                "Wrap the provider fields in one JSON object; compare with the "
                "matching file in fixtures/.",
            )

        try:
            external_user_id, event_id = providers.identify(provider, payload)
        except KeyError as exc:
            return self._send_error(
                400,
                f"missing field {exc}",
                f"Use the required shape in fixtures/{provider}_daily.json.",
            )

        # Ack-fast: enqueue and return. No normalization, no metric writes here.
        try:
            self.store.enqueue(provider, event_id, payload)
        except Exception:  # noqa: BLE001 - keep storage details out of HTTP responses
            return self._send_error(
                503,
                "delivery was not queued",
                "Check the database connection, then retry the same delivery.",
            )
        return self._send_json(
            200,
            {
                "status": "accepted",
                "provider": provider,
                "event_id": event_id,
                "external_user_id": external_user_id,
            },
        )

    def _read_metrics(self, query: dict) -> None:
        provider = query.get("provider", [None])[0]
        external_user_id = query.get("external_user_id", [None])[0]
        metric_type = query.get("metric_type", [None])[0]
        raw_limit = query.get("limit", ["1000"])[0]
        try:
            limit = int(raw_limit)
        except ValueError:
            return self._send_error(
                400,
                f"limit {raw_limit!r} is not an integer",
                "Set limit to an integer from 1 through 10000.",
            )
        if not 1 <= limit <= 10000:
            return self._send_error(
                400,
                f"limit {limit} is outside the supported range",
                "Set limit to an integer from 1 through 10000.",
            )

        try:
            rows = self.store.read_metrics(
                provider=provider,
                external_user_id=external_user_id,
                metric_type=metric_type,
                limit=limit,
            )
        except Exception:  # noqa: BLE001 - keep storage details out of HTTP responses
            return self._send_error(
                503,
                "metrics could not be read",
                "Check the database connection, then retry the request.",
            )
        return self._send_json(200, {"count": len(rows), "metrics": rows})


def make_server(store: Store, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), _Handler)
    httpd.store = store  # type: ignore[attr-defined]
    return httpd


def serve(store: Store, host: str = "127.0.0.1", port: int = 8080) -> None:
    httpd = make_server(store, host, port)
    print(f"receiver listening on {host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
