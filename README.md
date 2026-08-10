# wearable-ingest

`wearable-ingest` is an executable reliability lab for backend engineers
deciding how to receive retrying wearable webhooks without normalizing on the
request thread. It uses three synthetic, wearable-shaped fixtures to prove the
boundary a direct parse-and-write handler misses: durably enqueue first,
acknowledge, then normalize idempotently in a worker.

## What it does not do

This is not a real provider connector or a production health-data service.

- The three payload shapes are project fixtures. They are not certified
  provider schemas and do not track provider API changes.
- The four-type metric vocabulary is deliberately small. It does not claim
  Open mHealth, IEEE 1752.1, FHIR, or another health-data standard.
- OAuth is simulated. There is no outbound token exchange or webhook signature
  verification.
- Authentication, authorization, tenant isolation, consent, retention,
  deletion, encryption, audit logging, and a reviewed threat model are absent.
- Failed worker jobs are recorded, but there is no retry policy, dead-letter
  queue, redrive command, backpressure control, or production observability.
- Do not use this for personal health information, a regulated workload, or a
  provider integration. Use it to review the queue and dedupe boundary only.

## What it does

- Accepts fixture webhooks and returns `200` after the delivery is durably
  enqueued. If the queue write fails, it returns `503` instead of acknowledging
  data it did not keep.
- Keeps normalization and metric writes off the request thread.
- Buffers every accepted delivery in a durable database queue.
- Processes deliveries idempotently. The dedupe key is the provider plus its
  event id, so a redelivery does not double-count.
- Normalizes each fixture into one common schema for sleep, HRV, heart rate,
  and steps, then writes it to the selected database.
- Exposes a read endpoint with provider, user, metric, and limit filters.
- Returns an exact recovery action with every HTTP, CLI, and smoke-test error.

## Why ack-fast and idempotency matter

These two properties are the whole reason this is a service and not a script.

**Ack-fast.** Providers treat a webhook endpoint as a mailbox. If it is
slow, they time out and retry; if it stays slow or errors, some of them disable
the subscription entirely. The moment you do real work (parse, normalize, write
to a database) on the request thread, you have tied the provider's patience to
your downstream processing. The receiver here validates a bounded JSON body,
extracts two identifiers, writes one queue row, and then returns `200`.
Everything more expensive happens later in a worker. The acknowledgement still
depends on the queue database, so this project does not claim database-independent
latency.

**Idempotency.** Because providers retry, and because at-least-once delivery is
the norm, the same event will arrive more than once. If processing is not
idempotent, every retry inflates the data: a night of sleep counted twice, step
totals that drift. The fix is to make the dedupe key explicit. Here it is
`(provider, event_id)`, enforced by a primary key on a `processed_events` table.
The worker marks an event processed and writes its metrics in a single
transaction, so a redelivery is a clean no-op and the numbers stay stable no
matter how many times an event shows up.

Put together: the request path remains small, and replayed fixture events do not
double-count.

### Why a database queue, not a message broker

This lab keeps the queue beside the dedupe and metric tables. That gives a
stranger one default dependency and makes the transaction boundary inspectable.
The cost is a polling worker and none of the retry, scheduling, backpressure,
or dead-letter tooling a mature broker provides. If those behaviors are the
point of an evaluation, this repository is the wrong reference.

### Why a compact schema, not a health-data standard

The four metric types keep attention on receipt, queueing, and dedupe. The cost
is no standards interoperability, much less context, and no claim that these
rows are clinically meaningful. A real product should start from its exchange
and governance requirements, then select and validate a maintained standard.

## Architecture

```mermaid
flowchart LR
    P["Provider<br/>Garmin / Oura / Whoop"] -->|POST webhook| R["Receiver<br/>validate + enqueue"]
    R -->|200 after durable enqueue| P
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

Every fixture becomes a list of measurements. One row contains:

- `provider`: `garmin`, `oura`, or `whoop`
- `external_user_id`: the fixture's user id
- `event_id`: the fixture's event id and the dedupe key
- `metric_type`: `sleep`, `hrv`, `heart_rate`, or `steps`
- `start_time`: ISO-8601 UTC
- `end_time`: ISO-8601 UTC, or null for an instantaneous value
- `value`: the numeric measurement
- `unit`: `minutes`, `ms`, `bpm`, or `count`

One row per measurement keeps demo queries uniform. The cost is deliberate:
this compact shape is easy to inspect but is not interoperable with a health
data standard and omits most wearable data.

## Quickstart

### Run the tests (no dependencies)

The core service and its tests use only the Python standard library, so the
suite runs on a fresh checkout with nothing installed:

```bash
python3 -m unittest discover -s tests -t .
```

The tests verify that normalization stays off the request thread, redelivery
keeps counts stable, all fixture adapters normalize correctly, read filters
work, and invalid or oversized requests fail closed.

### Run it locally (SQLite)

No configuration is required; the default backend is a local SQLite file. The
example uses port `18080` so it does not compete with the common development
port `8080`.

```bash
# terminal 1: the worker
python3 -m wearable_ingest worker

# terminal 2: the receiver
WEARABLE_INGEST_PORT=18080 python3 -m wearable_ingest web

# terminal 3, after the first two say they started
python3 scripts/smoke.py --base-url http://127.0.0.1:18080
curl -s 'http://127.0.0.1:18080/metrics?provider=oura' | python3 -m json.tool
```

The smoke command waits for asynchronous processing and prints:

```text
smoke: 5/5 checks passed
```

The final command returns `"count": 4` and one row for each metric type. Stop
the receiver and worker with `Ctrl+C` when finished.

To change the SQLite path or bind address, copy the example config. It is
git-ignored on purpose. This demo does not read provider credentials:

```bash
cp config.example.json config.json
chmod 600 config.json
git check-ignore config.json
```

### Run the full stack with Docker (Postgres)

```bash
WEARABLE_INGEST_HOST_PORT=18080 docker compose up --build --wait
python3 scripts/smoke.py --base-url http://127.0.0.1:18080
docker compose exec -T web id -u
docker compose exec -T worker id -u
docker compose exec -T db id -u
docker compose ps
docker compose stop
```

This brings up Postgres on its private Compose network, the receiver on loopback
port `18080`, two application processes running as user `10001`, and Postgres
running as user `70`. The `id` commands demonstrate the runtime users.
`docker compose ps` shows that only the receiver has a host port. The smoke
command checks health, enqueue, Postgres-backed processing, all four metric
types, and the simulated OAuth response. The database password in
`docker-compose.yml` is only for this isolated local stack.

## Prove each capability

The full suite is the shortest proof:

```bash
python3 -m unittest discover -s tests -t .
```

The same claims can be checked separately:

```bash
# Enqueue before acknowledgement; keep normalization off the request path.
python3 -m unittest tests.test_ack_fast

# Consume redeliveries without duplicate metric writes.
python3 -m unittest tests.test_idempotency

# Normalize all fixtures and read the common schema through filters.
python3 -m unittest tests.test_normalize tests.test_read_endpoint

# Reject bad requests, refuse a failed queue write, and give recovery actions.
python3 -m unittest tests.test_http_contract tests.test_failure_actions
```

The live smoke command in either Quickstart proves the HTTP path, worker, four
metric types, read API, and credential-free OAuth simulation together.

## Troubleshooting

### `the receiver port is already in use`

Cause: another process owns the configured port. Starting a second receiver on
the same port reproduces it.

Fix: stop that process or choose another port in both the receiver and smoke
commands:

```bash
WEARABLE_INGEST_PORT=18081 python3 -m wearable_ingest web
python3 scripts/smoke.py --base-url http://127.0.0.1:18081
```

### `cannot reach ... /healthz`

Cause: the receiver has not started, has stopped, or the smoke URL uses the
wrong port.

Fix: start the worker and receiver from the SQLite Quickstart. Wait for
`worker started` and `receiver listening`, then use the receiver's port in
`--base-url`.

### `worker produced 0 metrics instead of 4 within 15 seconds`

Cause: acknowledgement and processing are separate. The receiver accepted the
row, but no worker drained the queue. An immediate manual `GET /metrics` can
also return zero while a healthy worker is between polls.

Fix: start `python3 -m wearable_ingest worker`. Keep it running, then rerun the
smoke command. Redelivery is safe because the event id is deduplicated.

### HTTP response contains `Content-Type must be JSON`

Cause: the request did not declare a JSON media type.

Fix: send `Content-Type: application/json`. This command deliberately
reproduces the response and its `next` field:

```bash
curl -sX POST http://127.0.0.1:18080/webhooks/oura \
  -H 'Content-Type: text/plain' --data '{}'
```

### `config.json is not valid JSON`

Cause: the optional local configuration file has invalid JSON.

Fix: correct it, or move it aside to restore the zero-configuration SQLite
defaults. `config.example.json` is the complete supported shape.

## API

- `POST /webhooks/{provider}` accepts one fixture delivery.
- `GET /metrics` reads normalized metrics.
- `GET /connect/{provider}` returns an offline OAuth-shaped stub.
- `GET /oauth/{provider}/callback` simulates an exchange without a network call.
- `GET /healthz` returns receiver readiness.

`GET /metrics` accepts `provider`, `external_user_id`, `metric_type`, and
`limit` query parameters. `limit` must be an integer from 1 through 10000.

Every non-success response is JSON with two fields. `error` says what failed.
`next` says what to do before retrying.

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
Dockerfile           pinned, unprivileged application image
Dockerfile.postgres  pinned, unprivileged database image
```

## Dependency policy

The SQLite service and tests use the Python standard library. The optional
Postgres container installs one exact-pinned package:

- `psycopg2-binary==2.9.12`, the current package-index release when reviewed on
  2026-08-10

The Python and Postgres container references retain readable release tags and
pin reviewed multi-platform digests. Update each tag and digest together.
The application image removes its build-time package installer. The database
image starts as its existing unprivileged user and removes the now-unused
privilege-drop helper, so neither helper's vendored runtime ships in the demo.

These commands show the package index result and the immutable references:

```bash
python3 -m pip index versions psycopg2-binary
grep -nE '^FROM .*@sha256:' Dockerfile Dockerfile.postgres
```

No dependency is deliberately held below a current compatible release. A
container vulnerability scanner is not bundled. Scan both built images in the
review environment before publishing a release. If no scanner is available,
record that check as `cannot verify` rather than treating a digest as a CVE
verdict.

## License

MIT. See [LICENSE](LICENSE).
