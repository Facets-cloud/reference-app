"""Redis: read-through cache for finished jobs, per-client rate limit, worker heartbeat."""

from __future__ import annotations

import json
import time
from typing import Any

import redis

from .config import settings

HEARTBEAT_KEY = "refapp:worker:heartbeat"
_client: redis.Redis | None = None


def client() -> redis.Redis:
    global _client
    if _client is None:
        s = settings()
        common = dict(socket_timeout=3, socket_connect_timeout=3, decode_responses=True)
        if s.redis_url:
            _client = redis.Redis.from_url(s.redis_url, **common)
        else:
            from .db import split_host_port  # some modules output "host:port" as the endpoint

            host, port = split_host_port(s.redis_host, s.redis_port)
            _client = redis.Redis(host=host, port=port, password=s.redis_password, ssl=s.redis_tls, **common)
    return _client


def ping() -> str:
    client().ping()
    return "pong"


def get_job(job_id: str) -> dict[str, Any] | None:
    raw = client().get(f"refapp:job:{job_id}")
    return json.loads(raw) if raw else None


def put_job(job_id: str, job: dict[str, Any], ttl: int = 300) -> None:
    client().set(f"refapp:job:{job_id}", json.dumps(job, default=str), ex=ttl)


def invalidate_job(job_id: str) -> None:
    client().delete(f"refapp:job:{job_id}")


def allow(key: str, limit: int, window_seconds: int = 60) -> bool:
    """Fixed-window rate limit. Fails open if Redis is down (availability over strictness)."""
    bucket = f"refapp:rl:{key}:{int(time.time() // window_seconds)}"
    try:
        p = client().pipeline()
        p.incr(bucket)
        p.expire(bucket, window_seconds)
        count, _ = p.execute()
        return int(count) <= limit
    except redis.RedisError:
        return True


def heartbeat() -> None:
    client().set(HEARTBEAT_KEY, str(time.time()), ex=settings().heartbeat_ttl_seconds)


def last_heartbeat_age() -> float | None:
    raw = client().get(HEARTBEAT_KEY)
    return None if raw is None else max(0.0, time.time() - float(raw))
