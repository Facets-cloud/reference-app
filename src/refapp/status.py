"""/status: live check of every dependency. All green == the deployment is correct."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutTimeout
from typing import Any, Callable

from . import adapters, cache, db
from .config import settings

CHECK_TIMEOUT = 8.0
_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="status")


def _secret() -> str:
    v = adapters.secret_store().get(settings().secret_name)
    return f"readable ({len(v)} chars)"


def _worker() -> str:
    age = cache.last_heartbeat_age()
    if age is None:
        raise RuntimeError("no heartbeat — is the worker running?")
    return f"heartbeat {age:.0f}s ago"


CHECKS: dict[str, Callable[[], str]] = {
    "database": db.ping,
    "cache": cache.ping,
    "queue": lambda: adapters.queue().ping(),
    "object_store": lambda: adapters.object_store().ping(),
    "secret": _secret,
    "worker": _worker,
}


def _run(fn: Callable[[], str]) -> tuple[bool, str, float]:
    t = time.monotonic()
    try:
        return True, fn(), time.monotonic() - t
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"[:500], time.monotonic() - t


def run_all() -> dict[str, Any]:
    futures = {name: _executor.submit(_run, fn) for name, fn in CHECKS.items()}
    checks: dict[str, Any] = {}
    for name, f in futures.items():
        try:
            ok, detail, secs = f.result(timeout=CHECK_TIMEOUT)
        except FutTimeout:
            ok, detail, secs = False, f"timed out after {CHECK_TIMEOUT:.0f}s", CHECK_TIMEOUT
        checks[name] = {"ok": ok, "detail": detail, "ms": round(secs * 1000)}
    return {"ok": all(c["ok"] for c in checks.values()), "cloud": settings().cloud, "checks": checks}
