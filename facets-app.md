# refapp — deployment requirements

> **For the agent:** this is a requirements spec, not a blueprint. Turn it into a Facets blueprint
> **from scratch** for the user's cloud: choose the resource types/flavors from the project type's
> catalog, wire outputs into workload env vars, and express dev/staging/prod as **one blueprint with
> per-environment overrides**. Explain each choice to the user as you go — they are learning
> blueprints, modules and environments. Do not copy a pre-made blueprint.

## 1. What the app is

A file-processing app: users upload a file through a web UI/API; it is stored in an object store,
recorded in Postgres and queued; a worker checksums it, makes a thumbnail and writes results back;
a scheduled job deletes expired data. One container image runs all three roles:

- Image: `ghcr.io/facets-cloud/reference-app:main` (public; `linux/amd64` + `linux/arm64`)
- `api` — args `["api"]`, HTTP on port **8080**, liveness `GET /healthz`, readiness `GET /healthz`
- `worker` — args `["worker"]`, no ports
- `cleanup` — args `["cron"]`, schedule `0 3 * * *` (daily 03:00 UTC), concurrency: forbid

Success signal: `GET /status` on the public endpoint returns HTTP 200 with every check `ok`
(database, cache, queue, object_store, secret, worker), and `./smoke.sh <public-url>` prints `PASS`.

## 2. Components

| # | Component | Requirement |
|---|---|---|
| 1 | Network + Kubernetes cluster + node pool | Whatever the project type's base provides |
| 2 | Public entry point | HTTP load balancer / ingress routing `/` → `api:8080`. No DNS/TLS for now — the provider-assigned address is fine |
| 3 | Queue **with dead-letter** | One work queue + DLQ; max delivery attempts = `MAX_ATTEMPTS` (default 5); visibility/ack timeout ≥ 30s |
| 4 | Object store | One private bucket/container; no public access |
| 5 | Postgres | Managed Postgres 15+; one database `refapp` |
| 6 | Redis | Managed Redis 6+; used for cache, rate limit and worker heartbeat (data is disposable) |
| 7 | Secret | One secret in the cloud's secret manager, any random string ≥ 32 chars (used as an HMAC signing key) |
| 8 | Workload identity | `api`, `worker`, `cleanup` authenticate to the cloud **without static keys**, least privilege (below) |

## 3. Permissions (least privilege)

| Workload | Object store | Queue | Secret |
|---|---|---|---|
| api | read + write | send | read |
| worker | read + write | receive + delete/ack | read |
| cleanup | delete (read+write role is acceptable) | — | — |

Never grant subscription/project/account-wide admin roles; scope grants to the specific resource.

## 4. Environment variables

Wire these from resource outputs — never hard-code values that a resource produces.

**All workloads**

| Var | Value |
|---|---|
| `CLOUD` | `aws` \| `gcp` \| `azure` |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Postgres writer endpoint + credentials |
| `DB_SSLMODE` | `require` |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD` | Redis endpoint (+ auth if enabled) |
| `REDIS_TLS` | `true` if the Redis endpoint requires TLS |
| `SECRET_NAME` | name/id of the secret |
| `MAX_ATTEMPTS` | same number as the DLQ max deliveries |

**Per cloud**

| AWS | GCP | Azure |
|---|---|---|
| `AWS_REGION` | `GCP_PROJECT` | `KEYVAULT_URL` |
| `QUEUE_URL` (or `QUEUE_NAME`) | `PUBSUB_TOPIC`, `PUBSUB_SUBSCRIPTION` (short names or full paths) | `SERVICEBUS_NAMESPACE` (FQDN), `QUEUE_NAME` |
| `BUCKET_NAME` | `BUCKET_NAME` | `STORAGE_ACCOUNT_URL`, `BUCKET_NAME` (= container name) |

Optional knobs: `RETENTION_HOURS` (24), `RATE_LIMIT_PER_MINUTE` (30), `MAX_UPLOAD_BYTES` (10 MiB).

## 5. Environments — one blueprint, per-environment overrides

| | dev | staging | prod |
|---|---|---|---|
| Purpose | try things, cheapest | prod-shaped rehearsal | real traffic |
| Nodes | smallest; spot/preemptible OK | on-demand, small | on-demand, ≥ 2 zones |
| api replicas | 1 | 2 | 2–6 (HPA on CPU 70%) |
| worker replicas | 1 | 1–3 | 2–10 (autoscale on queue depth if a KEDA-style scaler is available, else CPU) |
| api / worker size | 250m / 256Mi | 500m / 512Mi | 500m–1 CPU / 512Mi–1Gi |
| Postgres | smallest burstable, single instance, 1-day backups | small, single instance, 7-day backups | HA / multi-AZ, 14-day backups, deletion protection |
| Redis | smallest, no replica | small, no replica | with replica / HA |
| `RETENTION_HOURS` | 24 | 72 | 168 |
| Deletion protection | off (must tear down cleanly) | off | on |

Defaults in the blueprint should be the **dev** values; staging and prod change only what the table says.

## 6. Done when (per environment)

1. Release succeeds; all three workloads running (cron job created).
2. `GET http://<public-address>/status` → 200, all checks `ok`.
3. `./smoke.sh http://<public-address>` → `PASS`.
4. For dev: environment destroy completes with nothing left behind (bucket emptied first if the module requires it).

## 7. Known module gaps (Dec 2026)

- **GCP:** Pub/Sub module has no dead-letter option yet; GCS may not be in the `gcp` project type's catalog.
- **Azure:** no Blob / Service Bus / Key Vault modules yet; `service/azure` identity needs Entra Workload Identity support.
- **AWS:** secret-manager module exposes no read policy — create an IAM policy granting `secretsmanager:GetSecretValue` on the secret.

If a gap blocks you, stop and tell the user instead of inventing a workaround.
