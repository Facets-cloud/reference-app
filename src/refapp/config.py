"""All configuration comes from environment variables (wired from blueprint outputs)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


@dataclass(frozen=True)
class Settings:
    cloud: str = field(default_factory=lambda: (_env("CLOUD", "aws") or "aws").lower())

    # Postgres: either DATABASE_URL or the individual parts.
    database_url: str | None = field(default_factory=lambda: _env("DATABASE_URL"))
    db_host: str = field(default_factory=lambda: _env("DB_HOST", "localhost"))
    db_port: int = field(default_factory=lambda: _int("DB_PORT", 5432))
    db_name: str = field(default_factory=lambda: _env("DB_NAME", "refapp"))
    db_user: str = field(default_factory=lambda: _env("DB_USER", "refapp"))
    db_password: str = field(default_factory=lambda: _env("DB_PASSWORD", ""))
    db_sslmode: str = field(default_factory=lambda: _env("DB_SSLMODE", "prefer"))

    # Redis: either REDIS_URL or the individual parts.
    redis_url: str | None = field(default_factory=lambda: _env("REDIS_URL"))
    redis_host: str = field(default_factory=lambda: _env("REDIS_HOST", "localhost"))
    redis_port: int = field(default_factory=lambda: _int("REDIS_PORT", 6379))
    redis_password: str | None = field(default_factory=lambda: _env("REDIS_PASSWORD"))
    redis_tls: bool = field(default_factory=lambda: _env("REDIS_TLS", "false").lower() == "true")

    # Queue / bucket / secret names (meaning depends on cloud, see adapters/).
    queue_name: str | None = field(default_factory=lambda: _env("QUEUE_NAME"))
    queue_url: str | None = field(default_factory=lambda: _env("QUEUE_URL"))  # AWS
    pubsub_topic: str | None = field(default_factory=lambda: _env("PUBSUB_TOPIC"))  # GCP
    pubsub_subscription: str | None = field(default_factory=lambda: _env("PUBSUB_SUBSCRIPTION"))  # GCP
    servicebus_namespace: str | None = field(default_factory=lambda: _env("SERVICEBUS_NAMESPACE"))  # Azure FQDN
    servicebus_connection_string: str | None = field(
        default_factory=lambda: _env("SERVICEBUS_CONNECTION_STRING")
    )  # Azure, local emulator only

    bucket_name: str | None = field(default_factory=lambda: _env("BUCKET_NAME"))
    storage_account_url: str | None = field(default_factory=lambda: _env("STORAGE_ACCOUNT_URL"))  # Azure
    storage_connection_string: str | None = field(
        default_factory=lambda: _env("AZURE_STORAGE_CONNECTION_STRING")
    )  # Azure, local Azurite only

    secret_backend: str | None = field(default_factory=lambda: _env("SECRET_BACKEND"))  # override: "env"
    secret_name: str = field(default_factory=lambda: _env("SECRET_NAME", "refapp-secret"))
    secret_value: str | None = field(default_factory=lambda: _env("SECRET_VALUE"))  # env backend only
    keyvault_url: str | None = field(default_factory=lambda: _env("KEYVAULT_URL"))  # Azure

    gcp_project: str | None = field(
        default_factory=lambda: _env("GCP_PROJECT", _env("GOOGLE_CLOUD_PROJECT"))
    )
    aws_region: str = field(
        default_factory=lambda: _env("AWS_REGION", _env("AWS_DEFAULT_REGION", "us-east-1"))
    )

    # Behaviour knobs.
    max_upload_bytes: int = field(default_factory=lambda: _int("MAX_UPLOAD_BYTES", 10 * 1024 * 1024))
    rate_limit_per_minute: int = field(default_factory=lambda: _int("RATE_LIMIT_PER_MINUTE", 30))
    retention_hours: int = field(default_factory=lambda: _int("RETENTION_HOURS", 24))
    max_attempts: int = field(default_factory=lambda: _int("MAX_ATTEMPTS", 5))
    heartbeat_ttl_seconds: int = field(default_factory=lambda: _int("HEARTBEAT_TTL_SECONDS", 60))
    worker_poll_seconds: int = field(default_factory=lambda: _int("WORKER_POLL_SECONDS", 10))
    port: int = field(default_factory=lambda: _int("PORT", 8080))


_settings: Settings | None = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
