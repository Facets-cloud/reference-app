"""Cloud-neutral interfaces. Each cloud module implements these three."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class Message:
    body: dict[str, Any]
    handle: Any  # cloud-specific receipt (SQS receipt handle, Pub/Sub ack id, SB message)
    delivery_count: int = 1


class Queue(Protocol):
    def send(self, body: dict[str, Any]) -> None: ...
    def receive(self, max_messages: int, wait_seconds: int) -> list[Message]: ...
    def ack(self, msg: Message) -> None: ...
    def nack(self, msg: Message) -> None: ...
    def ping(self) -> str: ...


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def ping(self) -> str: ...


class SecretStore(Protocol):
    def get(self, name: str) -> str: ...


def encode(body: dict[str, Any]) -> bytes:
    return json.dumps(body, separators=(",", ":")).encode()


def decode(data: bytes | str) -> dict[str, Any]:
    return json.loads(data)
