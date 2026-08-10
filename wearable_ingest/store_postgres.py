"""Postgres backend for the store.

Used by docker-compose. The queue and dedupe logic is inherited from ``Store``;
this backend supplies the connection, the dialect details (``%s`` placeholders,
``now()``), schema creation from ``sql/schema.sql``, and a concurrency-safe
``claim_next`` using ``FOR UPDATE SKIP LOCKED`` so concurrent claim transactions
do not select the same pending job.

psycopg2 is imported lazily inside ``__init__`` so this module imports fine even
where the driver is not installed (for example, the SQLite-only test run).
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Optional

from .store import Store

_SCHEMA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "sql", "schema.sql"
)


class PostgresStore(Store):
    ph = "%s"
    now_sql = "now()"

    def __init__(self, dsn: Optional[str]):
        import psycopg2  # lazy: only needed when the Postgres backend is selected

        if not dsn:
            raise ValueError("postgres backend requires a DSN")
        self._conn = psycopg2.connect(dsn)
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
        with open(_SCHEMA_PATH, "r", encoding="utf-8") as handle:
            ddl = handle.read()
        with self._txn() as cur:
            # Web and worker start together in Compose. Serialize their DDL so
            # two CREATE IF NOT EXISTS statements cannot race in the catalogs.
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtext('wearable_ingest_schema'))"
            )
            cur.execute(ddl)

    def close(self) -> None:
        connection = getattr(self, "_conn", None)
        if connection is None:
            return
        with self._lock:
            connection.close()
            self._conn = None

    def claim_next(self) -> Optional[dict]:
        # One atomic statement: pick the oldest pending row that no other worker
        # has locked, move it to processing, and return it.
        with self._txn() as cur:
            cur.execute(
                "UPDATE ingest_queue SET status = 'processing', "
                "attempts = attempts + 1, updated_at = now() "
                "WHERE id = ("
                "  SELECT id FROM ingest_queue WHERE status = 'pending' "
                "  ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1"
                ") RETURNING id, provider, event_id, payload"
            )
            row = cur.fetchone()
            if row is None:
                return None
            return {
                "id": row[0],
                "provider": row[1],
                "event_id": row[2],
                "payload": row[3],
            }
