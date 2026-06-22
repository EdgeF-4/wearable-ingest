FROM python:3.12-slim

WORKDIR /app

# Install the optional Postgres driver. The core service needs no third-party
# packages; this layer exists so the container can use the Postgres backend.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY wearable_ingest ./wearable_ingest
COPY fixtures ./fixtures
COPY sql ./sql

# Both the web and worker services run from this image; docker-compose picks the
# command. Default to the web receiver.
EXPOSE 8080
CMD ["python", "-m", "wearable_ingest", "web"]
