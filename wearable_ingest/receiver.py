"""The ack-fast webhook receiver.

A stdlib threaded HTTP server. The webhook path does the least possible work:
parse the body, pull the user id and event id, write one queue row, return 200.
Normalization and database writes for metrics happen later in the worker, so the
provider is never blocked on them.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import oauth, providers
from .store import Store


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
        self.end_headers()
        self.wfile.write(body)

    # -- routing -------------------------------------------------------------

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        segs = [s for s in parsed.path.split("/") if s]
        if segs == ["healthz"]:
            return self._send_json(200, {"status": "ok"})
        if len(segs) == 2 and segs[0] == "connect":
            return self._send_json(200, oauth.authorize_url(segs[1]))
        if len(segs) == 3 and segs[0] == "oauth" and segs[2] == "callback":
            code = parse_qs(parsed.query).get("code", ["stub-code"])[0]
            return self._send_json(200, oauth.exchange_code(segs[1], code))
        if segs == ["metrics"]:
            return self._read_metrics(parse_qs(parsed.query))
        return self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        segs = [s for s in parsed.path.split("/") if s]
        if len(segs) == 2 and segs[0] == "webhooks":
            return self._accept_webhook(segs[1])
        return self._send_json(404, {"error": "not found"})

    # -- handlers ------------------------------------------------------------

    def _accept_webhook(self, provider: str) -> None:
        if provider not in providers.SUPPORTED:
            return self._send_json(404, {"error": f"unknown provider {provider!r}"})

        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._send_json(400, {"error": "invalid JSON body"})
        if not isinstance(payload, dict):
            return self._send_json(400, {"error": "payload must be a JSON object"})

        try:
            external_user_id, event_id = providers.identify(provider, payload)
        except KeyError as exc:
            return self._send_json(400, {"error": f"missing field {exc}"})

        # Ack-fast: enqueue and return. No normalization, no metric writes here.
        self.store.enqueue(provider, event_id, payload)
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
        try:
            limit = int(query.get("limit", ["1000"])[0])
        except ValueError:
            limit = 1000
        limit = max(1, min(limit, 10000))

        rows = self.store.read_metrics(
            provider=provider,
            external_user_id=external_user_id,
            metric_type=metric_type,
            limit=limit,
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
