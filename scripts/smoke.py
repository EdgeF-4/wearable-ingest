#!/usr/bin/env python3
"""Exercise the public Compose demo without third-party host dependencies."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXPECTED_TYPES = {"sleep", "hrv", "heart_rate", "steps"}


class SmokeFailure(RuntimeError):
    """A failed public proof with a recovery action."""


class ActionableArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(
            2,
            f"smoke: argument error: {message}. "
            "Next: run 'python3 scripts/smoke.py --help' and correct the command.\n",
        )


def fail(error: str, next_step: str) -> None:
    raise SmokeFailure(f"{error} Next: {next_step}")


def request_json(request: str | urllib.request.Request) -> dict:
    method = request.get_method() if isinstance(request, urllib.request.Request) else "GET"
    url = request.full_url if isinstance(request, urllib.request.Request) else request
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            status = response.status
            raw = response.read()
    except urllib.error.HTTPError as exc:
        with exc:
            try:
                problem = json.loads(exc.read())
            except (json.JSONDecodeError, UnicodeDecodeError):
                problem = {}
        detail = problem.get("error", f"HTTP {exc.code}")
        next_step = problem.get("next", "Check README.md, correct the request, and retry.")
        fail(f"{method} {url} failed: {detail}.", next_step)
    except urllib.error.URLError:
        fail(
            f"cannot reach {url}.",
            "start both the receiver and worker from the Quickstart, then rerun this command.",
        )
    except TimeoutError:
        fail(
            f"request to {url} timed out.",
            "check the receiver and worker output, then retry after they are ready.",
        )
    except OSError as exc:
        fail(
            f"connection to {url} ended before a valid response ({type(exc).__name__}).",
            "inspect the receiver output, restore the service, then rerun this command.",
        )
    except ValueError:
        fail(
            f"base URL {url!r} is invalid.",
            "pass a complete HTTP URL such as http://127.0.0.1:18080.",
        )

    if status != 200:
        fail(
            f"{method} {url} returned HTTP {status}.",
            "check the receiver output and the Troubleshooting section in README.md.",
        )
    try:
        result = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        fail(
            f"{method} {url} did not return valid JSON.",
            "check that this repository's receiver owns the configured port, then retry.",
        )
    if not isinstance(result, dict):
        fail(
            f"{method} {url} returned JSON that is not an object.",
            "check that this repository's receiver owns the configured port, then retry.",
        )
    return result


def require(condition: bool, error: str, next_step: str) -> None:
    if not condition:
        fail(error, next_step)


def main() -> int:
    parser = ActionableArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    checks = 0
    health = request_json(f"{base}/healthz")
    require(
        health == {"status": "ok"},
        f"health check returned {health!r}.",
        "check that this repository's receiver owns the configured port.",
    )
    checks += 1

    fixture = ROOT / "fixtures" / "oura_daily.json"
    try:
        payload = fixture.read_bytes()
    except OSError:
        fail(
            f"cannot read {fixture.relative_to(ROOT)}.",
            "run the smoke command from a complete repository checkout.",
        )
    request = urllib.request.Request(
        f"{base}/webhooks/oura",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    accepted = request_json(request)
    require(
        accepted.get("status") == "accepted",
        f"webhook response did not confirm acceptance: {accepted!r}.",
        "check the receiver output and retry with fixtures/oura_daily.json.",
    )
    checks += 1

    query = urllib.parse.urlencode(
        {"provider": "oura", "external_user_id": "oura-user-001"}
    )
    deadline = time.monotonic() + 15
    metrics = {"count": 0, "metrics": []}
    while time.monotonic() < deadline:
        metrics = request_json(f"{base}/metrics?{query}")
        if metrics.get("count") == 4:
            break
        time.sleep(0.25)
    require(
        metrics.get("count") == 4,
        f"worker produced {metrics.get('count', 0)!r} metrics instead of 4 within 15 seconds.",
        "make sure 'python3 -m wearable_ingest worker' is running and inspect its output.",
    )
    checks += 1

    actual_types = {row.get("metric_type") for row in metrics.get("metrics", [])}
    require(
        actual_types == EXPECTED_TYPES,
        f"normalized metric types were {sorted(str(value) for value in actual_types)!r}.",
        "run the unit tests to identify the fixture adapter that failed.",
    )
    checks += 1

    exchange = request_json(f"{base}/oauth/oura/callback?code=fixture-code")
    require(
        exchange.get("exchange_status") == "simulated",
        f"OAuth stub returned an unexpected result: {exchange!r}.",
        "run the HTTP contract tests and inspect wearable_ingest/oauth.py.",
    )
    require(
        "access_token" not in exchange,
        "OAuth stub returned a token-shaped field.",
        "stop the demo and inspect wearable_ingest/oauth.py before using it again.",
    )
    checks += 1

    print(f"smoke: {checks}/5 checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SmokeFailure as exc:
        print(f"smoke: failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
