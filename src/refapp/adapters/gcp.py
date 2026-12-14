"""GCP: Pub/Sub, GCS, Secret Manager. Credentials via GKE Workload Identity (ADC).
PUBSUB_EMULATOR_HOST / STORAGE_EMULATOR_HOST are honoured by the client libraries."""

from __future__ import annotations

import os
from typing import Any

from google.cloud import pubsub_v1, storage

from ..config import Settings
from .base import Message, decode, encode


def _project(s: Settings) -> str:
    if s.gcp_project:
        return s.gcp_project
    import google.auth

    _, project = google.auth.default()
    if not project:
        raise RuntimeError("set GCP_PROJECT")
    return project


def _path(kind: str, project: str, name: str) -> str:
    # Accept either a short name or a full "projects/<p>/<kind>/<name>" path (module outputs vary).
    return name if name.startswith("projects/") else f"projects/{project}/{kind}/{name}"


class PubSubQueue:
    def __init__(self, s: Settings):
        if not (s.pubsub_topic and s.pubsub_subscription):
            raise RuntimeError("set PUBSUB_TOPIC and PUBSUB_SUBSCRIPTION")
        project = _project(s)
        self._pub = pubsub_v1.PublisherClient()
        self._sub = pubsub_v1.SubscriberClient()
        self._topic = _path("topics", project, s.pubsub_topic)
        self._subscription = _path("subscriptions", project, s.pubsub_subscription)

    def send(self, body: dict[str, Any]) -> None:
        self._pub.publish(self._topic, encode(body)).result(timeout=30)

    def receive(self, max_messages: int, wait_seconds: int) -> list[Message]:
        try:
            r = self._sub.pull(
                request={"subscription": self._subscription, "max_messages": max_messages},
                timeout=wait_seconds + 5,
            )
        except Exception as e:  # DeadlineExceeded on an empty subscription is normal
            if type(e).__name__ == "DeadlineExceeded":
                return []
            raise
        return [
            Message(
                body=decode(m.message.data),
                handle=m.ack_id,
                delivery_count=m.delivery_attempt or 1,  # only populated when a dead-letter policy is set
            )
            for m in r.received_messages
        ]

    def ack(self, msg: Message) -> None:
        self._sub.acknowledge(request={"subscription": self._subscription, "ack_ids": [msg.handle]})

    def nack(self, msg: Message) -> None:
        self._sub.modify_ack_deadline(
            request={"subscription": self._subscription, "ack_ids": [msg.handle], "ack_deadline_seconds": 0}
        )

    def ping(self) -> str:
        # Seeking/peeking needs more than subscriber role; get_subscription needs pubsub.subscriptions.get
        # which roles/pubsub.subscriber includes.
        sub = self._sub.get_subscription(request={"subscription": self._subscription})
        return sub.name.rsplit("/", 1)[-1]


class GCSStore:
    def __init__(self, s: Settings):
        if not s.bucket_name:
            raise RuntimeError("set BUCKET_NAME")
        if os.environ.get("STORAGE_EMULATOR_HOST"):
            from google.auth.credentials import AnonymousCredentials

            client = storage.Client(project=s.gcp_project or "local", credentials=AnonymousCredentials())
        else:
            client = storage.Client(project=s.gcp_project)
        self._bucket = client.bucket(s.bucket_name)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self._bucket.blob(key).upload_from_string(data, content_type=content_type)

    def get(self, key: str) -> bytes:
        return self._bucket.blob(key).download_as_bytes()

    def delete(self, key: str) -> None:
        self._bucket.blob(key).delete()

    def ping(self) -> str:
        # objects.list only; roles/storage.objectViewer does not include buckets.get.
        list(self._bucket.client.list_blobs(self._bucket, max_results=1))
        return self._bucket.name


class GCPSecretStore:
    def __init__(self, s: Settings):
        from google.cloud import secretmanager

        self._client = secretmanager.SecretManagerServiceClient()
        self._project = _project(s)

    def get(self, name: str) -> str:
        path = _path("secrets", self._project, name)
        if "/versions/" not in path:
            path += "/versions/latest"
        return self._client.access_secret_version(request={"name": path}).payload.data.decode()


def make_queue(s: Settings) -> PubSubQueue:
    return PubSubQueue(s)


def make_object_store(s: Settings) -> GCSStore:
    return GCSStore(s)


def make_secret_store(s: Settings) -> GCPSecretStore:
    return GCPSecretStore(s)
