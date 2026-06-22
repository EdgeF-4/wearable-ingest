"""Wearable data ingestion service.

Ack-fast webhook receiver, durable queue, idempotent worker, and a
per-provider normalizer that maps Garmin, Oura, and Whoop health payloads
into one common schema.
"""

__version__ = "0.1.0"
