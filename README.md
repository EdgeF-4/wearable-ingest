# wearable-ingest

I built this to demonstrate the part of wearable integrations that tends to
fail under real delivery pressure: acknowledge webhooks quickly, retain them
durably, process them outside the request, and make retries harmless.

In 30 seconds: Garmin, Oura, and Whoop-shaped fixtures enter one durable queue;
a worker deduplicates each provider event and writes a common metric schema;
the read endpoint exposes the normalized result. The default path is synthetic,
offline, and standard-library-only.

`wearable-ingest` accepts provider webhooks, acknowledges them before doing
expensive work, and normalizes health measurements into one queryable schema.
Accepted deliveries live in a durable database queue, and repeated provider
events cannot duplicate metrics.

The repository runs end to end with synthetic payloads. The SQLite path uses
only the Python standard library, requires no account or key, and makes the
delivery guarantees easy to test locally.

## Why it exists

Wearable providers retry webhooks. A receiver that normalizes data inside the
request risks timeouts; a worker without a durable dedupe key risks counting the
same sleep session or step total twice.

This service separates those concerns:

- **Acknowledge fast:** validate, enqueue, and return `200` on the request path.
- **Process durably:** workers claim database-backed jobs outside the request.
- **Deduplicate atomically:** `(provider, event_id)` is the processed-event key.
- **Normalize once:** Garmin, Oura, and Whoop become the same metric rows.
- **Stay inspectable:** a small HTTP read API exposes the normalized result.

## What it does

```text
Garmin / Oura / Whoop payload
              |
              v
       webhook receiver -----> immediate 200
              |
              v
         durable queue
              |
              v
            worker -----> processed-event dedupe
              |
              v
      normalized metrics -----> GET /metrics
```

The receiver and worker are separate processes over the same store. SQLite is
the zero-dependency local default; Postgres adds concurrent worker claims with
`FOR UPDATE SKIP LOCKED` for deployed stacks.

## Quickstart

Requirements: Python 3.10+.

```bash
python3 -m unittest discover -s tests -t .
```

The offline suite drives real HTTP requests through the receiver, proves the
response returns before processing, redelivers identical events, drains the
worker, and verifies the normalized read API.

## One clear example

Start the worker and receiver in separate terminals. With no configuration,
both share `data/wearable.db`:

```bash
# terminal 1
python3 -m wearable_ingest worker
```

```bash
# terminal 2
python3 -m wearable_ingest web
```

Post the bundled Oura delivery, then read back only its normalized metrics:

```bash
curl -sX POST http://127.0.0.1:8080/webhooks/oura \
  -H 'content-type: application/json' \
  --data @fixtures/oura_daily.json

curl -s 'http://127.0.0.1:8080/metrics?external_user_id=oura-user-001'
```

The receiver responds immediately:

```json
{
  "status": "accepted",
  "provider": "oura",
  "event_id": "oura-2026-02-23",
  "external_user_id": "oura-user-001"
}
```

After the worker drains the queue, the read endpoint returns four rows—sleep,
HRV, heart rate, and steps—in the common schema. Post the same fixture again and
the metric count stays at four.

## Architecture

The receiver writes through a small store interface and never calls a provider
normalizer. The worker claims queued rows, normalizes their payloads, and asks
the same store to commit the processed-event key and metric rows together. That
boundary keeps SQLite and Postgres behavior aligned while allowing Postgres to
use concurrent, lock-safe claims. See [ARCHITECTURE.md](ARCHITECTURE.md) for the
transaction boundaries and deployment model.

## Common schema

One row is one measurement from one source event:

| Field | Meaning |
| --- | --- |
| `provider` | `garmin`, `oura`, or `whoop` |
| `external_user_id` | User identifier from the provider |
| `event_id` | Provider event identifier and dedupe key |
| `metric_type` | `sleep`, `hrv`, `heart_rate`, or `steps` |
| `start_time` | ISO-8601 UTC start |
| `end_time` | ISO-8601 UTC end, or `null` |
| `value` | Numeric measurement |
| `unit` | `minutes`, `ms`, `bpm`, or `count` |

Uniform rows keep downstream queries independent of each provider's payload
shape while preserving the source and event needed for traceability.

## Delivery guarantees

**Ack-fast request path.** The webhook handler parses the body, identifies the
user and event, inserts one queue row, and returns. It does not normalize or
write metrics.

**At-least-once safe processing.** The worker claims a queued delivery and
inserts its processed-event key and normalized metrics in one transaction. A
redelivery hits the existing key and becomes a no-op.

**Crash recovery.** Queue state is stored in the database. On restart, the
worker resets abandoned in-flight jobs before polling again.

## Run with Docker

```bash
docker compose up --build
```

Compose starts Postgres, the receiver on port `8080`, and a worker. The checked-in
defaults are for local evaluation only. Override the demo database password by
setting `WEARABLE_DB_PASSWORD` before startup.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/webhooks/{provider}` | Validate and enqueue a delivery |
| `GET` | `/metrics` | Read metrics with optional filters |
| `GET` | `/connect/{provider}` | Offline OAuth connect stub |
| `GET` | `/oauth/{provider}/callback` | Offline token-exchange stub |
| `GET` | `/healthz` | Process health check |

`GET /metrics` accepts `provider`, `external_user_id`, `metric_type`, and
`limit` query parameters.

## Configuration

No file is required for SQLite. To customize the database, server, or provider
settings:

```bash
cp config.example.json config.json
chmod 600 config.json
```

`config.json` is ignored by Git. Keep real provider credentials in that local
file. The committed fixtures are synthetic, OAuth is intentionally stubbed,
and the default service makes no outbound network calls.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

The suite covers ack-fast behavior, durable queue processing, replay
idempotency, all three provider normalizers, read filters, and the Postgres
dialect. It runs offline without a database container.

## Honest limitations

- OAuth and token exchange are explicit local stubs. No real provider account,
  consent flow, webhook registration, or token refresh is implemented.
- The receiver identifies fixture events but does not verify production webhook
  signatures or apply a deployment-grade request authentication policy.
- The project does not claim healthcare compliance. Encryption policy, tenant
  isolation, retention controls, audit logging, and incident operations remain
  deployment responsibilities.
- Postgres SQL behavior is covered without launching a live Postgres service;
  the default executable test path uses SQLite.

## Project layout

```text
wearable_ingest/   receiver, worker, stores, schema, and provider normalizers
fixtures/          synthetic Garmin, Oura, and Whoop deliveries
sql/               Postgres schema
tests/             offline HTTP and queue behavior tests
config.example.json
docker-compose.yml
```

## License

MIT. See [LICENSE](LICENSE).
