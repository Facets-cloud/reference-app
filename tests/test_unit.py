import io
import uuid

import pytest
from PIL import Image

from refapp import processing, status, worker
from refapp.adapters import Message


def _png(w=300, h=200) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def test_process_image_makes_thumbnail_and_signature():
    r = processing.process(_png(), "image/png", "k")
    assert r.document["image"] == {"width": 300, "height": 200, "format": "PNG"}
    assert len(r.checksum) == 64 and r.document["signature_hmac_sha256"]
    with Image.open(io.BytesIO(r.thumbnail_png)) as t:
        assert max(t.size) == 128


def test_process_non_image_checksum_only():
    r = processing.process(b"hello", "text/plain", "k")
    assert r.thumbnail_png is None and "image" not in r.document
    assert r.checksum == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"


# ---- worker with fakes ----

class FakeQueue:
    def __init__(self):
        self.acked, self.nacked = [], []

    def ack(self, m):
        self.acked.append(m)

    def nack(self, m):
        self.nacked.append(m)


class FakeStore:
    def __init__(self, objs):
        self.objs = dict(objs)

    def get(self, k):
        return self.objs[k]

    def put(self, k, d, ct):
        self.objs[k] = d


@pytest.fixture
def env(monkeypatch):
    q, store, calls = FakeQueue(), FakeStore({"uploads/x/a.png": _png()}), {}
    job = {"id": uuid.uuid4(), "upload_key": "uploads/x/a.png", "content_type": "image/png", "size_bytes": 1, "attempts": 1}
    monkeypatch.setattr(worker.adapters, "queue", lambda: q)
    monkeypatch.setattr(worker.adapters, "object_store", lambda: store)
    monkeypatch.setattr(worker.db, "mark_processing", lambda jid: calls.get("job", job))
    monkeypatch.setattr(worker.db, "mark_done", lambda *a: calls.setdefault("done", a))
    monkeypatch.setattr(worker.db, "mark_error", lambda jid, err, final: calls.setdefault("error", (err, final)))
    monkeypatch.setattr(worker.cache, "invalidate_job", lambda jid: None)
    return q, store, calls, job


def test_worker_success_writes_results_and_acks(env):
    q, store, calls, job = env
    m = Message({"job_id": str(job["id"])}, "h")
    worker.handle(m, "k")
    assert q.acked == [m] and not q.nacked
    assert f"results/{job['id']}/result.json" in store.objs
    assert f"results/{job['id']}/thumbnail.png" in store.objs
    assert "done" in calls


def test_worker_failure_nacks_and_marks_final_at_max_attempts(env, monkeypatch):
    q, store, calls, job = env
    store.objs.clear()  # object missing -> KeyError
    monkeypatch.setattr(worker, "settings", lambda: type("S", (), {"max_attempts": 3})())
    worker.handle(Message({"job_id": str(job["id"])}, "h", delivery_count=3), "k")
    assert q.nacked and not q.acked
    assert calls["error"][1] is True


def test_worker_drops_unknown_or_finished_job(env):
    q, _, calls, job = env
    calls["job"] = None
    m = Message({"job_id": str(job["id"])}, "h")
    worker.handle(m, "k")
    assert q.acked == [m]


def test_status_aggregates_and_reports_failures(monkeypatch):
    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(status, "CHECKS", {"a": lambda: "fine", "b": boom})
    r = status.run_all()
    assert r["ok"] is False
    assert r["checks"]["a"]["ok"] and not r["checks"]["b"]["ok"]
    assert "down" in r["checks"]["b"]["detail"]


def test_unwrap_json_secret(monkeypatch):
    from refapp.adapters.aws import unwrap_json_secret

    monkeypatch.delenv("SECRET_KEY", raising=False)
    assert unwrap_json_secret("plain") == "plain"
    assert unwrap_json_secret('{"signing_key": "abc"}') == "abc"
    with pytest.raises(RuntimeError):
        unwrap_json_secret('{"a": "1", "b": "2"}')
    monkeypatch.setenv("SECRET_KEY", "b")
    assert unwrap_json_secret('{"a": "1", "b": "2"}') == "2"


def test_split_host_port():
    from refapp.db import split_host_port

    assert split_host_port("db.example.com:5433", 5432) == ("db.example.com", 5433)
    assert split_host_port("db.example.com", 5432) == ("db.example.com", 5432)
    assert split_host_port("::1", 5432) == ("::1", 5432)
