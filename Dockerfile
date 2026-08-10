# Keep the readable release line and pin the multi-platform image digest so a
# rebuild cannot silently select a different base. Reviewed 2026-08-10.
FROM python:3.14-alpine@sha256:a1321512d6a287428c50dcdf2ab3857761127e03a23b1f648e9c1c0de59288f8

WORKDIR /app

# Install the optional Postgres driver. The core service needs no third-party
# packages; this layer exists so the container can use the Postgres backend.
COPY requirements.txt ./
# The image does not install packages at runtime. Remove the build-time package
# installer after the exact-pinned driver is present, which also removes its
# unused vendored libraries from the runtime attack surface.
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip uninstall --yes pip

COPY wearable_ingest ./wearable_ingest
COPY fixtures ./fixtures
COPY sql ./sql

RUN adduser -D -u 10001 appuser \
    && chown -R appuser:appuser /app

USER 10001:10001

# Both the web and worker services run from this image; docker-compose picks the
# command. Default to the web receiver.
EXPOSE 8080
CMD ["python", "-m", "wearable_ingest", "web"]
