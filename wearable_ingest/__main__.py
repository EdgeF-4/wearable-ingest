"""Command-line entry point: ``python -m wearable_ingest [web|worker]``."""

from __future__ import annotations

import sys

from .config import load_config
from .receiver import serve
from .store import open_store
from .worker import run_forever

USAGE = "usage: python -m wearable_ingest [web|worker]"


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else "web"

    config = load_config()
    store = open_store(config)
    store.ensure_schema()

    if command == "web":
        serve(store, config.server.host, config.server.port)
        return 0
    if command == "worker":
        run_forever(store)
        return 0

    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
