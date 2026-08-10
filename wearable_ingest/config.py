"""Configuration loading.

Configuration comes from a JSON file (default ``config.json``) plus a few
environment overrides. This fixture-only service does not consume provider
credentials. Copy ``config.example.json`` to ``config.json`` to change the
local database or bind address.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

DEFAULT_CONFIG_PATH = "config.json"


@dataclass
class DatabaseConfig:
    backend: str = "sqlite"  # "sqlite" or "postgres"
    path: str = "data/wearable.db"
    dsn: Optional[str] = None


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8080


@dataclass
class Config:
    database: DatabaseConfig
    server: ServerConfig
    providers: dict


def load_config(path: Optional[str] = None) -> Config:
    """Load configuration, layering environment overrides on top of the file.

    The file is optional: with no file and no overrides the service runs with a
    local SQLite database, which is what the test suite and a fresh checkout use.
    """
    path = path or os.environ.get("WEARABLE_INGEST_CONFIG", DEFAULT_CONFIG_PATH)
    raw: dict = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    if not isinstance(raw, dict):
        raise ValueError("config root must be a JSON object")

    db = raw.get("database", {})
    if not isinstance(db, dict):
        raise ValueError("config database must be a JSON object")
    database = DatabaseConfig(
        backend=os.environ.get("WEARABLE_INGEST_BACKEND", db.get("backend", "sqlite")),
        path=db.get("path", "data/wearable.db"),
        dsn=os.environ.get("WEARABLE_INGEST_DSN", db.get("dsn")),
    )

    srv = raw.get("server", {})
    if not isinstance(srv, dict):
        raise ValueError("config server must be a JSON object")
    raw_port = os.environ.get("WEARABLE_INGEST_PORT", srv.get("port", 8080))
    try:
        port = int(raw_port)
    except (TypeError, ValueError) as exc:
        raise ValueError("configured receiver port must be an integer") from exc
    if not 1 <= port <= 65535:
        raise ValueError("configured receiver port must be from 1 through 65535")
    server = ServerConfig(
        host=os.environ.get("WEARABLE_INGEST_HOST", srv.get("host", "127.0.0.1")),
        port=port,
    )

    provider_config = raw.get("providers", {})
    if not isinstance(provider_config, dict):
        raise ValueError("config providers must be a JSON object")
    return Config(database=database, server=server, providers=provider_config)
