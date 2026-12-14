"""Queue consumer: fetch upload -> process -> write results -> mark row done.

Failures are nacked; after MAX_ATTEMPTS the row is marked failed and the cloud's
dead-letter policy (SQS redrive / Pub/Sub dead-letter / Service Bus max delivery) moves the message."""

from __future__ import annotations

import json
import logging
import signal
import uuid

from . import adapters, cache, db
from .adapters import Message
from .config import settings
from .processing import process

log = logging.getLogger("refapp.worker")
_stop = False


def _handle_signal(signum, _frame) -> None:
    global _stop
    log.info("signal %s received, finishing current batch", signum)
    _stop = True


def handle(msg: Message, signing_key: str) -> None:
    s = settings()
    job_id = uuid.UUID(msg.body["job_id"])
    job = db.mark_processing(job_id)
    if job is None:
        # Deleted by cron, already done (at-least-once delivery), or already failed and redelivered
        # past MAX_ATTEMPTS (covers queues without a dead-letter policy): drop it.
        adapters.queue().ack(msg)
        return

    try:
        store = adapters.object_store()
        res = process(store.get(job["upload_key"]), job["content_type"], signing_key)
        result_key = f"results/{job_id}/result.json"
        store.put(result_key, json.dumps(res.document, indent=2).encode(), "application/json")
        thumb_key = None
        if res.thumbnail_png:
            thumb_key = f"results/{job_id}/thumbnail.png"
            store.put(thumb_key, res.thumbnail_png, "image/png")
        db.mark_done(job_id, res.checksum, result_key, thumb_key)
        _safe_invalidate(job_id)
        adapters.queue().ack(msg)
        log.info("job %s done (%s bytes)", job_id, job["size_bytes"])
    except Exception as e:
        attempts = max(msg.delivery_count, job["attempts"])
        final = attempts >= s.max_attempts
        log.exception("job %s failed (attempt %s/%s)", job_id, attempts, s.max_attempts)
        db.mark_error(job_id, f"{type(e).__name__}: {e}", final=final)
        _safe_invalidate(job_id)
        adapters.queue().nack(msg)


def _safe_invalidate(job_id: uuid.UUID) -> None:
    try:
        cache.invalidate_job(str(job_id))
    except Exception:
        pass


def run() -> None:
    s = settings()
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    db.migrate()
    signing_key = adapters.secret_store().get(s.secret_name)
    q = adapters.queue()
    log.info("worker started (cloud=%s)", s.cloud)
    while not _stop:
        try:
            cache.heartbeat()
        except Exception:
            log.warning("heartbeat failed", exc_info=True)
        try:
            batch = q.receive(max_messages=5, wait_seconds=s.worker_poll_seconds)
        except Exception:
            log.exception("receive failed")
            continue
        for msg in batch:
            try:
                handle(msg, signing_key)
            except Exception:
                log.exception("unhandled error for message %s", msg.body)
    db.close()
    log.info("worker stopped")
