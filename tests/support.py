"""Shared test helpers."""

from __future__ import annotations

import contextlib
import json
import os
import threading
import urllib.request

from wearable_ingest import receiver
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


@contextlib.contextmanager
def running_server(store, host="127.0.0.1"):
    """Run the receiver on an ephemeral port for the duration of the block."""
    httpd = receiver.make_server(store, host, 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://{host}:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def http_get(url):
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, json.loads(response.read())


def http_post(url, body):
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status, json.loads(response.read())
