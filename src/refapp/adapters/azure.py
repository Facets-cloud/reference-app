"""Azure: Service Bus, Blob Storage, Key Vault. Credentials via Entra Workload Identity
(DefaultAzureCredential). Connection strings are only for local emulators (Azurite / SB emulator)."""

from __future__ import annotations

import threading
from typing import Any

from ..config import Settings
from .base import Message, decode, encode


def _credential():
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential()


class ServiceBusQueue:
    def __init__(self, s: Settings):
        from azure.servicebus import ServiceBusClient

        if not s.queue_name:
            raise RuntimeError("set QUEUE_NAME")
        if s.servicebus_connection_string:
            self._client = ServiceBusClient.from_connection_string(s.servicebus_connection_string)
        elif s.servicebus_namespace:
            self._client = ServiceBusClient(s.servicebus_namespace, _credential())
        else:
            raise RuntimeError("set SERVICEBUS_NAMESPACE")
        self._queue = s.queue_name
        self._sender = self._client.get_queue_sender(self._queue)
        self._receiver = None  # created lazily: the api only sends
        self._lock = threading.Lock()

    def _rx(self):
        if self._receiver is None:
            self._receiver = self._client.get_queue_receiver(self._queue)
        return self._receiver

    def send(self, body: dict[str, Any]) -> None:
        from azure.servicebus import ServiceBusMessage

        with self._lock:
            self._sender.send_messages(ServiceBusMessage(encode(body), content_type="application/json"))

    def receive(self, max_messages: int, wait_seconds: int) -> list[Message]:
        msgs = self._rx().receive_messages(max_message_count=max_messages, max_wait_time=wait_seconds)
        return [
            Message(body=decode(b"".join(m.body)), handle=m, delivery_count=m.delivery_count or 1) for m in msgs
        ]

    def ack(self, msg: Message) -> None:
        self._rx().complete_message(msg.handle)

    def nack(self, msg: Message) -> None:
        # Service Bus dead-letters natively once delivery_count exceeds the queue's max_delivery_count.
        self._rx().abandon_message(msg.handle)

    def ping(self) -> str:
        # Peek needs only Listen (Azure Service Bus Data Receiver) and does not lock messages.
        with self._client.get_queue_receiver(self._queue) as r:
            r.peek_messages(max_message_count=1)
        return self._queue


class BlobStore:
    def __init__(self, s: Settings):
        from azure.storage.blob import BlobServiceClient

        if not s.bucket_name:
            raise RuntimeError("set BUCKET_NAME (the blob container)")
        if s.storage_connection_string:
            svc = BlobServiceClient.from_connection_string(s.storage_connection_string)
        elif s.storage_account_url:
            svc = BlobServiceClient(s.storage_account_url, credential=_credential())
        else:
            raise RuntimeError("set STORAGE_ACCOUNT_URL")
        self._container = svc.get_container_client(s.bucket_name)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        from azure.storage.blob import ContentSettings

        self._container.upload_blob(
            key, data, overwrite=True, content_settings=ContentSettings(content_type=content_type)
        )

    def get(self, key: str) -> bytes:
        return self._container.download_blob(key).readall()

    def delete(self, key: str) -> None:
        self._container.delete_blob(key, delete_snapshots="include")

    def ping(self) -> str:
        next(iter(self._container.list_blobs(results_per_page=1)), None)
        return self._container.container_name


class KeyVaultStore:
    def __init__(self, s: Settings):
        from azure.keyvault.secrets import SecretClient

        if not s.keyvault_url:
            raise RuntimeError("set KEYVAULT_URL")
        self._client = SecretClient(s.keyvault_url, _credential())

    def get(self, name: str) -> str:
        return self._client.get_secret(name).value


def make_queue(s: Settings) -> ServiceBusQueue:
    return ServiceBusQueue(s)


def make_object_store(s: Settings) -> BlobStore:
    return BlobStore(s)


def make_secret_store(s: Settings) -> KeyVaultStore:
    return KeyVaultStore(s)
