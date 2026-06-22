# wearable-ingest

I built this as a small, reusable service for pulling health data out of wearable
providers (Garmin, Oura, Whoop) and landing it in one normalized shape I can
actually query. It is the ingestion layer I wanted for my own multi-wearable
health tracking, written so it would also drop into a health or wellness product
without much fuss.

The whole thing runs offline against mock provider payloads. There is no real
OAuth and no outbound network. The interesting part is the ingestion path, and
that path is the same whether the payloads are fixtures or the real thing.

## What it does

- Accepts provider webhooks on an **ack-fast** endpoint that returns `200`
  immediately and never blocks the provider on processing.
- Buffers every accepted delivery in a **durable queue** in the database, so
  nothing important lives only in memory.
- Processes deliveries with a worker that is **idempotent**: it dedupes on the
  provider's event id, so a redelivered event never double-counts.
- **Normalizes** each provider's payload into one common schema (sleep, HRV,
  heart rate, steps) and writes it to Postgres.
- Exposes a tiny read endpoint to pull the normalized metrics back out.

## Why ack-fast and idempotency matter

These two properties are the whole reason this is a service and not a script.

**Ack-fast.** Providers treat your webhook endpoint as a dumb mailbox. If it is
slow, they time out and retry; if it stays slow or errors, some of them disable
the subscription entirely. The moment you do real work (parse, normalize, write
to a database) on the request thread, you have tied the provider's patience to
your database's worst day. So the receiver here does the minimum: validate the
body, pull out the user id and event id, write one row to a queue, return `200`.
Everything expensive happens later, on a worker, off the request path. The
provider sees a fast, boring endpoint, which is exactly what it wants.

**Idempotency.** Because providers retry, and because at-least-once delivery is
the norm, the same event will arrive more than once. If processing is not
idempotent, every retry inflates the data: a night of sleep counted twice, step
totals that drift. The fix is to make the dedupe key explicit. Here it is
`(provider, event_id)`, enforced by a primary key on a `processed_events` table.
The worker marks an event processed and writes its metrics in a single
transaction, so a redelivery is a clean no-op and the numbers stay stable no
matter how many times an event shows up.

Put together: the provider gets a fast endpoint, and I get data that does not
double-count when the provider inevitably resends.

## Architecture

```mermaid
flowchart LR
    P["Provider<br/>Garmin / Oura / Whoop"] -->|POST webhook| R["Receiver<br/>validate + enqueue"]
    R -->|200 immediately| P
    R --> Q[("ingest_queue<br/>durable")]
    Q --> W["Worker<br/>claim, dedupe, normalize"]
    W --> D[("processed_events<br/>dedupe key")]
    W --> M[("metrics<br/>common schema")]
    M --> A["GET /metrics"]
```

The receiver and the worker are separate processes that share the database. The
queue is the seam between them, which is what keeps the receiver fast and lets
the worker be restarted, scaled, or crash without losing accepted deliveries.

## Webhook flow

```mermaid
sequenceDiagram
    participant Pr as Provider
    participant Rc as Receiver
    participant Q as Queue (DB)
    participant Wk as Worker
    participant DB as metrics + processed_events

    Pr->>Rc: POST /webhooks/{provider}
    Rc->>Q: INSERT pending (provider, event_id, payload)
    Rc-->>Pr: 200 accepted
    Note over Pr,Rc: Provider is done. No processing on this path.
    loop drain queue
        Wk->>Q: claim oldest pending, move to processing
        Wk->>DB: INSERT processed_events ON CONFLICT DO NOTHING
        alt new event
            Wk->>DB: INSERT normalized metrics
        else duplicate redelivery
            Note over Wk,DB: skip writes, idempotent no-op
        end
        Wk->>Q: mark done
    end
```

## The common schema

Every provider payload is reduced to a list of measurements. One row is one
measurement of one type, attributed to a provider, a user, and the source event.

| Field              | Meaning                                        |
| ------------------ | ---------------------------------------------- |
| `provider`         | `garmin`, `oura`, or `whoop`                   |
| `external_user_id` | the provider's user id                         |
| `event_id`         | the provider's event id (the dedupe key)       |
| `metric_type`      | `sleep`, `hrv`, `heart_rate`, or `steps`       |
| `start_time`       | ISO-8601 UTC                                   |
| `end_time`         | ISO-8601 UTC, or null for instantaneous values |
| `value`            | numeric measurement                            |
| `unit`             | `minutes`, `ms`, `bpm`, or `count`             |

Storing one row per measurement keeps queries uniform: I never have to remember
which provider a row came from to read it.

## Quickstart

### Run the tests (no dependencies)

The core service and its tests use only the Python standard library, so the
suite runs on a fresh checkout with nothing installed:

```bash
python3 -m unittest discover -s tests -t .
```

The tests prove the three properties that matter: the receiver returns before
any processing happens, redelivering an event keeps counts stable, and each
provider normalizes correctly.

### Run it locally (SQLite)

No configuration is required; the default backend is a local SQLite file.

```bash
# terminal 1: the worker
python3 -m wearable_ingest worker

# terminal 2: the receiver
python3 -m wearable_ingest web

# terminal 3: send a mock delivery, then read it back
curl -sX POST http://localhost:8080/webhooks/oura \
  -H 'Content-Type: application/json' --data @fixtures/oura_daily.json
curl -s 'http://localhost:8080/metrics?provider=oura'
```

To set real provider values, copy the example config and lock it down. It is
git-ignored on purpose:

```bash
cp config.example.json config.json
chmod 600 config.json
```

### Run the full stack with Docker (Postgres)

```bash
docker compose up --build
```

This brings up Postgres, the receiver on port `8080`, and the worker. The same
`curl` calls above work against it. The Postgres password in `docker-compose.yml`
is a throwaway local-demo value; real provider values stay in `config.json`.

## API

| Method | Path                          | Purpose                                   |
| ------ | ----------------------------- | ----------------------------------------- |
| `POST` | `/webhooks/{provider}`        | ack-fast webhook intake (returns `200`)   |
| `GET`  | `/metrics`                    | read normalized metrics (filterable)      |
| `GET`  | `/connect/{provider}`         | OAuth connect stub (no network)           |
| `GET`  | `/oauth/{provider}/callback`  | OAuth token-exchange stub (no network)    |
| `GET`  | `/healthz`                    | health check                              |

`GET /metrics` accepts `provider`, `external_user_id`, `metric_type`, and
`limit` query parameters.

## Project layout

```
wearable_ingest/
  receiver.py        ack-fast HTTP receiver and the read endpoint
  worker.py          durable-queue worker
  store.py           SQLite store, durable queue, and the dedupe primitive
  store_postgres.py  Postgres backend (FOR UPDATE SKIP LOCKED)
  normalize.py       normalization entry point
  providers/         per-provider readers and normalizers
  schema.py          the NormalizedMetric common schema
  oauth.py           offline OAuth connect stubs
fixtures/            synthetic provider payloads
sql/schema.sql       Postgres schema
tests/               offline test suite
```

## Scope and data

This is an ingestion service built around mock payloads. OAuth is stubbed, so
there is no token exchange and no outbound network. All fixtures are synthetic;
no real personal health data is included. The parts that are genuinely hard to
get right (fast intake, durability, idempotency, a clean normalized schema) are
the parts that are real here, and they are the same regardless of which
providers you wire up for production.

## License

MIT. See [LICENSE](LICENSE).
