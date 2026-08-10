"""Storage: the durable queue, the dedupe table, and the metrics table.

The store is an abstraction with two backends. SQLite is the default and powers
local runs and the whole test suite, so everything works offline from a clean
checkout. Postgres is used by docker-compose. The queue and dedupe logic is the
same across both; only the connection and a couple of dialect details differ.

The dedupe primitive that makes processing idempotent lives here in
``process_event``: marking an event processed and writing its metrics happen in
one transaction, so a redelivered event is a clean no-op and counts stay stable.
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from typing import Iterable, List, Optional

from .config import Config
from .schema import NormalizedMetric

_METRIC_COLS = (
    "provider",
    "external_user_id",
    "event_id",
    "metric_type",
    "start_time",
    "end_time",
    "value",
    "unit",
)


def _json_safe(value):
    """Make a column value JSON-serializable.

    SQLite stores timestamps as text and returns strings; Postgres returns
    ``datetime`` objects for its ``timestamptz`` columns. Coercing here keeps the
    read endpoint's output identical across both backends.
    """
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


class Store:
    """Backend-neutral operations shared by every store.

    Subclasses provide a connection (``_txn``), the SQL placeholder (``ph``), the
    current-time SQL (``now_sql``), and schema creation (``ensure_schema``).
    """

    ph = "?"
    now_sql = "CURRENT_TIMESTAMP"

    @contextmanager
    def _txn(self):  # pragma: no cover - overridden by subclasses
        raise NotImplementedError

    def ensure_schema(self) -> None:  # pragma: no cover - overridden by subclasses
        raise NotImplementedError

    def close(self) -> None:
        """Release backend resources."""
        return None

    # -- queue ---------------------------------------------------------------

    def enqueue(self, provider: str, event_id: str, payload: dict) -> int:
        """Record one accepted delivery as a pending queue row. Returns its id."""
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        p = self.ph
        with self._txn() as cur:
            cur.execute(
                f"INSERT INTO ingest_queue (provider, event_id, payload, status) "
                f"VALUES ({p}, {p}, {p}, 'pending') RETURNING id",
                (provider, event_id, payload_json),
            )
            return cur.fetchone()[0]

    def claim_next(self) -> Optional[dict]:
        """Atomically claim the oldest pending job, moving it to 'processing'."""
        p = self.ph
        with self._txn() as cur:
            cur.execute(
                "SELECT id, provider, event_id, payload FROM ingest_queue "
                "WHERE status = 'pending' ORDER BY id LIMIT 1"
            )
            row = cur.fetchone()
            if row is None:
                return None
            cur.execute(
                f"UPDATE ingest_queue SET status = 'processing', "
                f"attempts = attempts + 1, updated_at = {self.now_sql} WHERE id = {p}",
                (row[0],),
            )
            return {"id": row[0], "provider": row[1], "event_id": row[2], "payload": row[3]}

    def mark_failed(self, job_id: int, error: str) -> None:
        p = self.ph
        with self._txn() as cur:
            cur.execute(
                f"UPDATE ingest_queue SET status = 'failed', last_error = {p}, "
                f"updated_at = {self.now_sql} WHERE id = {p}",
                (error[:2000], job_id),
            )

    def reset_in_flight(self) -> int:
        """Requeue rows stuck in 'processing' (e.g. after a worker crash)."""
        with self._txn() as cur:
            cur.execute(
                f"UPDATE ingest_queue SET status = 'pending', updated_at = {self.now_sql} "
                "WHERE status = 'processing'"
            )
            return cur.rowcount

    def queue_depth(self, status: str = "pending") -> int:
        p = self.ph
        with self._txn() as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM ingest_queue WHERE status = {p}", (status,)
            )
            return cur.fetchone()[0]

    # -- idempotent processing ----------------------------------------------

    def process_event(self, job: dict, metrics: Iterable[NormalizedMetric]) -> bool:
        """Dedupe and persist a claimed job in a single transaction.

        Inserts the dedupe marker for ``(provider, event_id)``. If the marker is
        new, the normalized metrics are written; if the event was already
        processed, the metric writes are skipped. Either way the queue row is
        marked done. Returns True when this call did the writes (first delivery),
        False when it was a duplicate.
        """
        p = self.ph
        metric_sql = (
            f"INSERT INTO metrics ({', '.join(_METRIC_COLS)}) "
            f"VALUES ({', '.join([p] * len(_METRIC_COLS))})"
        )
        with self._txn() as cur:
            cur.execute(
                f"INSERT INTO processed_events (provider, event_id) VALUES ({p}, {p}) "
                "ON CONFLICT DO NOTHING",
                (job["provider"], job["event_id"]),
            )
            inserted = cur.rowcount == 1
            if inserted:
                for m in metrics:
                    cur.execute(
                        metric_sql,
                        (
                            m.provider,
                            m.external_user_id,
                            m.event_id,
                            m.metric_type,
                            m.start_time,
                            m.end_time,
                            m.value,
                            m.unit,
                        ),
                    )
            cur.execute(
                f"UPDATE ingest_queue SET status = 'done', updated_at = {self.now_sql} "
                f"WHERE id = {p}",
                (job["id"],),
            )
            return inserted

    def count_processed_events(self) -> int:
        with self._txn() as cur:
            cur.execute("SELECT COUNT(*) FROM processed_events")
            return cur.fetchone()[0]

    # -- metrics read --------------------------------------------------------

    def read_metrics(
        self,
        provider: Optional[str] = None,
        external_user_id: Optional[str] = None,
        metric_type: Optional[str] = None,
        limit: int = 1000,
    ) -> List[dict]:
        clauses, params = [], []
        for col, val in (
            ("provider", provider),
            ("external_user_id", external_user_id),
            ("metric_type", metric_type),
        ):
            if val is not None:
                clauses.append(f"{col} = {self.ph}")
                params.append(val)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            f"SELECT {', '.join(_METRIC_COLS)} FROM metrics{where} "
            f"ORDER BY id LIMIT {int(limit)}"
        )
        with self._txn() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return [
            {col: _json_safe(val) for col, val in zip(_METRIC_COLS, row)}
            for row in rows
        ]

    def count_metrics(
        self,
        provider: Optional[str] = None,
        external_user_id: Optional[str] = None,
        metric_type: Optional[str] = None,
    ) -> int:
        clauses, params = [], []
        for col, val in (
            ("provider", provider),
            ("external_user_id", external_user_id),
            ("metric_type", metric_type),
        ):
            if val is not None:
                clauses.append(f"{col} = {self.ph}")
                params.append(val)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._txn() as cur:
            cur.execute(f"SELECT COUNT(*) FROM metrics{where}", params)
            return cur.fetchone()[0]


_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS ingest_queue (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    provider    TEXT NOT NULL,
    event_id    TEXT NOT NULL,
    payload     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    attempts    INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_queue_status ON ingest_queue (status, id);

CREATE TABLE IF NOT EXISTS processed_events (
    provider     TEXT NOT NULL,
    event_id     TEXT NOT NULL,
    processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (provider, event_id)
);

CREATE TABLE IF NOT EXISTS metrics (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    provider         TEXT NOT NULL,
    external_user_id TEXT NOT NULL,
    event_id         TEXT NOT NULL,
    metric_type      TEXT NOT NULL,
    start_time       TEXT NOT NULL,
    end_time         TEXT,
    value            REAL NOT NULL,
    unit             TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_metrics_lookup ON metrics (external_user_id, metric_type);
"""


class SqliteStore(Store):
    ph = "?"
    now_sql = "CURRENT_TIMESTAMP"

    def __init__(self, path: str = "data/wearable.db"):
        import sqlite3

        if path != ":memory:":
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._lock = threading.Lock()

    @contextmanager
    def _txn(self):
        with self._lock:
            cur = self._conn.cursor()
            try:
                yield cur
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cur.close()

    def ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(_SQLITE_SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        connection = getattr(self, "_conn", None)
        if connection is None:
            return
        with self._lock:
            connection.close()
            self._conn = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def open_store(config: Config) -> Store:
    """Build the store named by config. SQLite by default, Postgres on demand."""
    backend = config.database.backend
    if backend == "sqlite":
        return SqliteStore(config.database.path)
    if backend == "postgres":
        from .store_postgres import PostgresStore

        return PostgresStore(config.database.dsn)
    raise ValueError(f"unknown database backend: {backend!r}")
