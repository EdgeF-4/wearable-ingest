# wearable-ingest

A small, reusable service for ingesting health data from wearable providers
(Garmin, Oura, Whoop) through an ack-fast webhook, a durable queue, an
idempotent worker, and a normalizer that maps each provider's payload into one
common schema.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design. Full usage docs and a
quickstart land with the rest of the build.
