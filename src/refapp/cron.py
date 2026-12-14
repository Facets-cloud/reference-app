"""Scheduled cleanup: delete expired rows and their objects. Runs once and exits (k8s CronJob)."""

from __future__ import annotations

import logging

from . import adapters, db

log = logging.getLogger("refapp.cron")


def run() -> int:
    db.migrate()
    store = adapters.object_store()
    total = 0
    while True:
        rows = db.delete_expired(limit=500)
        if not rows:
            break
        for r in rows:
            for key in (r["upload_key"], r["result_key"], r["thumbnail_key"]):
                if not key:
                    continue
                try:
                    store.delete(key)
                except Exception as e:  # already gone is fine
                    log.warning("could not delete %s: %s", key, e)
        total += len(rows)
    log.info("cleanup removed %d expired jobs", total)
    db.close()
    return total
