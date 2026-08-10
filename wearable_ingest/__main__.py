"""Command-line entry point: ``python -m wearable_ingest [web|worker]``."""

from __future__ import annotations

import errno
import json
import sys

from .config import load_config
from .receiver import serve
from .store import open_store
from .worker import run_forever

USAGE = "usage: python -m wearable_ingest [web|worker]"


def actionable_error(exc: Exception, command: str) -> str:
    """Translate startup and runtime failures into a safe recovery action."""
    if isinstance(exc, json.JSONDecodeError):
        return (
            "config.json is not valid JSON. "
            "Next: fix the reported JSON syntax or move config.json aside to use defaults."
        )
    if isinstance(exc, PermissionError):
        return (
            "the process cannot write its data file or open its local socket. "
            "Next: run from a writable checkout that permits loopback sockets, or set a writable "
            "database path in config.json."
        )
    if isinstance(exc, OSError) and exc.errno == errno.EADDRINUSE:
        return (
            "the receiver port is already in use. "
            "Next: stop the process using that port or retry with "
            "WEARABLE_INGEST_PORT=18081."
        )
    if isinstance(exc, ModuleNotFoundError) and exc.name == "psycopg2":
        return (
            "the optional Postgres driver is not installed. "
            "Next: run python3 -m pip install -r requirements.txt, or use the "
            "default SQLite backend."
        )

    detail = str(exc)
    if "unknown database backend" in detail:
        return (
            f"{detail}. Next: set WEARABLE_INGEST_BACKEND to sqlite or postgres."
        )
    if "postgres backend requires a DSN" in detail:
        return (
            "the Postgres backend has no DSN. "
            "Next: set WEARABLE_INGEST_DSN or use the default SQLite backend."
        )
    if isinstance(exc, ValueError) and "configured receiver port" in detail:
        return (
            f"{detail}. "
            "Next: set WEARABLE_INGEST_PORT to a number from 1 through 65535."
        )
    if isinstance(exc, ValueError) and detail.startswith("config "):
        return (
            f"{detail}. Next: compare config.json with config.example.json, "
            "or move config.json aside to use defaults."
        )

    role = "worker" if command == "worker" else "receiver"
    return (
        f"the {role} stopped after {type(exc).__name__}. "
        "Next: check the database settings and the Troubleshooting section in README.md, "
        "then retry."
    )


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else "web"

    if command not in {"web", "worker"}:
        print(
            f"error: unknown command {command!r}. "
            "Next: run 'python3 -m wearable_ingest web' or "
            "'python3 -m wearable_ingest worker'.",
            file=sys.stderr,
        )
        print(USAGE, file=sys.stderr)
        return 2

    store = None
    try:
        config = load_config()
        store = open_store(config)
        store.ensure_schema()
        if command == "web":
            serve(store, config.server.host, config.server.port)
            return 0
        run_forever(store)
        return 0
    except KeyboardInterrupt:
        print(f"{command} stopped")
        return 0
    except Exception as exc:  # noqa: BLE001 - CLI boundary produces a safe message
        print(f"error: {actionable_error(exc, command)}", file=sys.stderr)
        return 1
    finally:
        if store is not None:
            store.close()


if __name__ == "__main__":
    raise SystemExit(main())
