"""Postgres access. Plain SQL over a small psycopg pool."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id              uuid PRIMARY KEY,
    filename        text        NOT NULL,
    content_type    text        NOT NULL,
    size_bytes      bigint      NOT NULL,
    upload_key      text        NOT NULL,
    status          text        NOT NULL DEFAULT 'queued',  -- queued | processing | done | failed
    attempts        integer     NOT NULL DEFAULT 0,
    checksum_sha256 text,
    result_key      text,
    thumbnail_key   text,
    error           text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_expires_at_idx ON jobs (expires_at);
CREATE INDEX IF NOT EXISTS jobs_created_at_idx ON jobs (created_at DESC);
"""

_pool: ConnectionPool | None = None


def _conninfo() -> str:
    s = settings()
    if s.database_url:
        return s.database_url
    from psycopg.conninfo import make_conninfo

    host, port = split_host_port(s.db_host, s.db_port)
    return make_conninfo(
        host=host,
        port=port,
        dbname=s.db_name,
        user=s.db_user,
        password=s.db_password,
        sslmode=s.db_sslmode,
        connect_timeout=5,
        application_name="refapp",
    )


def split_host_port(host: str, default_port: int) -> tuple[str, int]:
    """Some modules output an endpoint as "host:port" (e.g. RDS `endpoint`). Accept both."""
    if host.count(":") == 1:  # not an IPv6 literal
        h, p = host.rsplit(":", 1)
        if p.isdigit():
            return h, int(p)
    return host, default_port


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            _conninfo(), min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=True, timeout=10
        )
    return _pool


def migrate() -> None:
    # Advisory lock: api and worker may start together; concurrent CREATE TABLE IF NOT EXISTS can race.
    with pool().connection() as c, c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(7340001)")
        c.execute(SCHEMA)


def ping() -> str:
    with pool().connection() as c:
        return c.execute("SELECT version() AS v").fetchone()["v"].split(" on ")[0]


def create_job(filename: str, content_type: str, size: int, upload_key: str, job_id: uuid.UUID) -> dict[str, Any]:
    expires = datetime.now(timezone.utc) + timedelta(hours=settings().retention_hours)
    with pool().connection() as c:
        return c.execute(
            """INSERT INTO jobs (id, filename, content_type, size_bytes, upload_key, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""",
            (job_id, filename, content_type, size, upload_key, expires),
        ).fetchone()


def get_job(job_id: uuid.UUID) -> dict[str, Any] | None:
    with pool().connection() as c:
        return c.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()


def list_jobs(limit: int) -> list[dict[str, Any]]:
    with pool().connection() as c:
        return c.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT %s", (limit,)).fetchall()


def mark_processing(job_id: uuid.UUID) -> dict[str, Any] | None:
    with pool().connection() as c:
        return c.execute(
            """UPDATE jobs SET status = 'processing', attempts = attempts + 1, updated_at = now()
               WHERE id = %s AND status NOT IN ('done', 'failed') RETURNING *""",
            (job_id,),
        ).fetchone()


def mark_done(job_id: uuid.UUID, checksum: str, result_key: str, thumbnail_key: str | None) -> None:
    with pool().connection() as c:
        c.execute(
            """UPDATE jobs SET status = 'done', checksum_sha256 = %s, result_key = %s, thumbnail_key = %s,
                      error = NULL, updated_at = now() WHERE id = %s""",
            (checksum, result_key, thumbnail_key, job_id),
        )


def mark_error(job_id: uuid.UUID, error: str, final: bool) -> None:
    with pool().connection() as c:
        c.execute(
            "UPDATE jobs SET status = %s, error = %s, updated_at = now() WHERE id = %s",
            ("failed" if final else "queued", error[:2000], job_id),
        )


def delete_expired(limit: int = 500) -> list[dict[str, Any]]:
    with pool().connection() as c:
        return c.execute(
            """DELETE FROM jobs WHERE id IN (
                   SELECT id FROM jobs WHERE expires_at < now() ORDER BY expires_at LIMIT %s
               ) RETURNING id, upload_key, result_key, thumbnail_key""",
            (limit,),
        ).fetchall()


def close() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None
