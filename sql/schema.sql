-- Postgres schema for the wearable ingestion service.
-- Applied automatically on startup by the Postgres backend; also safe to run by
-- hand with: psql "$WEARABLE_INGEST_DSN" -f sql/schema.sql

CREATE TABLE IF NOT EXISTS ingest_queue (
    id          BIGSERIAL PRIMARY KEY,
    provider    TEXT NOT NULL,
    event_id    TEXT NOT NULL,
    payload     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    attempts    INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_queue_status ON ingest_queue (status, id);

-- The dedupe table. (provider, event_id) as the primary key is what makes
-- processing idempotent: a redelivered event conflicts here and is skipped.
CREATE TABLE IF NOT EXISTS processed_events (
    provider     TEXT NOT NULL,
    event_id     TEXT NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (provider, event_id)
);

-- The common schema: one row per normalized measurement.
CREATE TABLE IF NOT EXISTS metrics (
    id               BIGSERIAL PRIMARY KEY,
    provider         TEXT NOT NULL,
    external_user_id TEXT NOT NULL,
    event_id         TEXT NOT NULL,
    metric_type      TEXT NOT NULL,
    start_time       TIMESTAMPTZ NOT NULL,
    end_time         TIMESTAMPTZ,
    value            DOUBLE PRECISION NOT NULL,
    unit             TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_metrics_lookup ON metrics (external_user_id, metric_type);
