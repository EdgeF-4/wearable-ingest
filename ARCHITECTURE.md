# Architecture

This service ingests health data from wearable providers (Garmin, Oura, Whoop),
normalizes it into one common schema, and stores it. It is built around two
properties that matter for any webhook integration with a third party:

- **Ack-fast.** The webhook endpoint does the smallest possible amount of work
  (validate, enqueue, return `200`) and never blocks the provider on database
  writes or normalization. Providers retry or disable webhooks that are slow or
  flaky, so the receiving path must stay fast and predictable.
- **Idempotent.** Providers redeliver events (retries, replays, at-least-once
  delivery). Processing dedupes on the provider's event id, so a redelivered
  event never double-counts.

## Components

```
                 +-------------------+
 provider  --->  |  webhook receiver |  (1) validate + enqueue, return 200 fast
 (Garmin/        |   (http.server)   |
  Oura/Whoop)    +---------+---------+
                           |
                           v
                 +-------------------+
                 |  durable queue    |  (2) one row per delivery, status = pending
                 |  (ingest_queue)   |
                 +---------+---------+
                           |
                           v
                 +-------------------+
                 |     worker        |  (3) claim -> dedupe -> normalize -> write
                 +----+---------+----+
                      |         |
        dedupe on     |         |   normalized rows
   (provider,event_id)|         |
                      v         v
            +----------------+  +----------------+
            | processed_events| |    metrics     |
            |  (unique key)   | | (common schema)|
            +----------------+  +----------------+
                                       ^
                                       |  (4) GET /metrics
                                  read endpoint
```

1. **Webhook receiver** (`receiver.py`). A stdlib `http.server` handler. For
   `POST /webhooks/{provider}` it parses the JSON body, extracts the provider's
   user id and event id, writes one row to the durable queue, and returns `200`.
   It does not normalize or touch the metrics tables. It also serves the OAuth
   connect stubs and the read endpoint.

2. **Durable queue** (`store.py`, table `ingest_queue`). Each accepted delivery
   is one row with `status = pending` and the raw payload. The queue is in the
   database, so it survives a process restart; nothing lives only in memory.

3. **Worker** (`worker.py`). Claims a pending row, then in a single transaction
   dedupes the event and writes the normalized metrics. Claiming uses
   `FOR UPDATE SKIP LOCKED` on Postgres so multiple workers never grab the same
   row.

4. **Read endpoint** (`receiver.py`, `GET /metrics`). Returns normalized rows
   filtered by user, provider, or metric type.

## Idempotency model

The dedupe key is `(provider, event_id)`. The `processed_events` table has that
pair as a primary key. The worker does, in one transaction:

```
INSERT INTO processed_events (provider, event_id) VALUES (...) ON CONFLICT DO NOTHING
  -> rows affected == 0  -> already processed, skip the writes (idempotent no-op)
  -> rows affected == 1  -> first time, insert the normalized metrics
```

Because the marker insert and the metric inserts share one transaction, a crash
mid-way rolls both back, and a redelivery is a clean no-op. Counts stay stable
no matter how many times an event is delivered.

## Common schema

Every provider payload is reduced to a list of `NormalizedMetric` records
(`schema.py`). One record is one measurement: `sleep`, `hrv`, `heart_rate`, or
`steps`, each with a canonical unit (`minutes`, `ms`, `bpm`, `count`). Storing
one row per measurement keeps queries uniform regardless of which provider or
metric produced the row.

| Field              | Meaning                                        |
| ------------------ | ---------------------------------------------- |
| `provider`         | `garmin` \| `oura` \| `whoop`                  |
| `external_user_id` | the provider's user id                         |
| `event_id`         | the provider's event id (dedupe key)           |
| `metric_type`      | `sleep` \| `hrv` \| `heart_rate` \| `steps`    |
| `start_time`       | ISO-8601 UTC                                   |
| `end_time`         | ISO-8601 UTC, or null for instantaneous values |
| `value`            | numeric measurement                            |
| `unit`             | canonical unit for the metric type             |

## Storage backends

The store is an abstraction with two backends selected by config:

- **SQLite** (default): zero dependencies, used by local runs and the entire
  test suite, so everything runs offline from a clean checkout.
- **Postgres**: used by `docker-compose`. Same SQL shape, plus
  `FOR UPDATE SKIP LOCKED` for safe concurrent workers.

The dedupe and queue logic is identical across both backends; only the
connection and a couple of dialect details differ.

## What is in scope

This is an ingestion service with mock provider payloads and fixtures. OAuth is
stubbed: there is no real token exchange and no outbound network. The point is
the ingestion path (ack-fast, durable, idempotent, normalized), which is the
part that is hard to get right and the same regardless of which providers you
wire up for real.
