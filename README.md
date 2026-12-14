# refapp — Facets onboarding reference app

A small but realistic app that new Facets users deploy through Raptor/AI on AWS, GCP or Azure.
Upload a file → stored in the object store, row in Postgres, job on a queue → a worker checksums it,
makes a thumbnail, writes a signed `result.json` back → a nightly cron deletes expired jobs.

| Role | Command | Uses |
|---|---|---|
| api | `refapp api` (port 8080) | object store, Postgres, queue (send), Redis (cache + rate limit) |
| worker | `refapp worker` | queue (receive, DLQ after `MAX_ATTEMPTS`), object store, Postgres, secret, Redis heartbeat |
| cron | `refapp cron` | Postgres, object store |

One image, role picked by the command. **`GET /status`** live-checks database, cache, queue, object store,
secret and worker heartbeat — all green means the deployment is wired correctly. `./smoke.sh <url>` checks
that plus a full upload → processed round trip.

## Cloud mapping (`CLOUD=aws|gcp|azure`)

| | AWS | GCP | Azure |
|---|---|---|---|
| Queue | SQS (`QUEUE_URL` or `QUEUE_NAME`) | Pub/Sub (`PUBSUB_TOPIC`, `PUBSUB_SUBSCRIPTION`) | Service Bus (`SERVICEBUS_NAMESPACE`, `QUEUE_NAME`) |
| Object store | S3 (`BUCKET_NAME`) | GCS (`BUCKET_NAME`) | Blob (`STORAGE_ACCOUNT_URL`, `BUCKET_NAME`=container) |
| Secret | Secrets Manager (`SECRET_NAME`) | Secret Manager (`SECRET_NAME`, `GCP_PROJECT`) | Key Vault (`KEYVAULT_URL`, `SECRET_NAME`) |
| Identity | IRSA / Pod Identity | GKE Workload Identity | Entra Workload Identity |

Common: `DB_HOST DB_PORT DB_NAME DB_USER DB_PASSWORD DB_SSLMODE` (or `DATABASE_URL`),
`REDIS_HOST REDIS_PORT REDIS_PASSWORD REDIS_TLS` (or `REDIS_URL`), `MAX_ATTEMPTS` (match the DLQ max deliveries),
`RETENTION_HOURS`, `RATE_LIMIT_PER_MINUTE`, `MAX_UPLOAD_BYTES`. Full list: `src/refapp/config.py`.

Minimum permissions per workload: api — object write/read, queue send, secret read;
worker — object read/write, queue receive/delete, secret read; cron — object delete.

## Local

Requires Docker with the compose plugin.

```sh
./local.sh up aws      # or gcp / azure — emulators: moto | Pub/Sub emulator + fake-gcs | Azurite + Service Bus emulator
./smoke.sh             # PASS
./local.sh cron aws    # run the cleanup job once
./local.sh down aws
```

GCP Secret Manager and Azure Key Vault have no emulators, so locally those profiles use `SECRET_BACKEND=env`.

Unit tests: `python -m venv .venv && .venv/bin/pip install -e '.[all,dev]' && .venv/bin/pytest`

## Layout

```
src/refapp/          api.py worker.py cron.py status.py db.py cache.py processing.py
src/refapp/adapters/ aws.py gcp.py azure.py (+ base.py interfaces)
local/ scripts/      local emulator config + resource bootstrap
facets-app.md        requirements spec the onboarding agent turns into a blueprint
smoke.sh             deployment check
```
