"""AWS: SQS, S3, Secrets Manager. Credentials come from IRSA / Pod Identity in-cluster
(boto3 default chain). AWS_ENDPOINT_URL points everything at LocalStack locally."""

from __future__ import annotations

from typing import Any

import boto3

from ..config import Settings
from .base import Message, decode, encode


class SQSQueue:
    def __init__(self, s: Settings):
        self._sqs = boto3.client("sqs", region_name=s.aws_region)
        if s.queue_url:
            self._url = s.queue_url
        elif s.queue_name:
            self._url = self._sqs.get_queue_url(QueueName=s.queue_name)["QueueUrl"]
        else:
            raise RuntimeError("set QUEUE_URL or QUEUE_NAME")

    def send(self, body: dict[str, Any]) -> None:
        self._sqs.send_message(QueueUrl=self._url, MessageBody=encode(body).decode())

    def receive(self, max_messages: int, wait_seconds: int) -> list[Message]:
        r = self._sqs.receive_message(
            QueueUrl=self._url,
            MaxNumberOfMessages=min(max_messages, 10),
            WaitTimeSeconds=min(wait_seconds, 20),
            AttributeNames=["ApproximateReceiveCount"],
        )
        return [
            Message(
                body=decode(m["Body"]),
                handle=m["ReceiptHandle"],
                delivery_count=int(m.get("Attributes", {}).get("ApproximateReceiveCount", 1)),
            )
            for m in r.get("Messages", [])
        ]

    def ack(self, msg: Message) -> None:
        self._sqs.delete_message(QueueUrl=self._url, ReceiptHandle=msg.handle)

    def nack(self, msg: Message) -> None:
        # Make it visible again now; SQS redrive policy moves it to the DLQ after maxReceiveCount.
        self._sqs.change_message_visibility(QueueUrl=self._url, ReceiptHandle=msg.handle, VisibilityTimeout=0)

    def ping(self) -> str:
        a = self._sqs.get_queue_attributes(
            QueueUrl=self._url, AttributeNames=["ApproximateNumberOfMessages"]
        )["Attributes"]
        return f"depth={a.get('ApproximateNumberOfMessages', '?')}"


class S3Store:
    def __init__(self, s: Settings):
        if not s.bucket_name:
            raise RuntimeError("set BUCKET_NAME")
        self._s3 = boto3.client("s3", region_name=s.aws_region)
        self._bucket = s.bucket_name

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self._s3.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)

    def get(self, key: str) -> bytes:
        return self._s3.get_object(Bucket=self._bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        self._s3.delete_object(Bucket=self._bucket, Key=key)

    def ping(self) -> str:
        # ListObjectsV2 needs only s3:ListBucket, which the module's read-only policy grants.
        self._s3.list_objects_v2(Bucket=self._bucket, MaxKeys=1)
        return self._bucket


class SecretsManagerStore:
    def __init__(self, s: Settings):
        self._sm = boto3.client("secretsmanager", region_name=s.aws_region)

    def get(self, name: str) -> str:
        return unwrap_json_secret(self._sm.get_secret_value(SecretId=name)["SecretString"])


def unwrap_json_secret(raw: str) -> str:
    """Facets' aws_secret_manager stores a JSON object of key/value pairs. Accept either a
    plain string or that object: SECRET_KEY picks the key, else a single-key object unwraps."""
    import json
    import os

    try:
        obj = json.loads(raw)
    except ValueError:
        return raw
    if not isinstance(obj, dict):
        return raw
    key = os.environ.get("SECRET_KEY")
    if key:
        return str(obj[key])
    if len(obj) == 1:
        return str(next(iter(obj.values())))
    raise RuntimeError("secret holds several keys; set SECRET_KEY to pick one")


def make_queue(s: Settings) -> SQSQueue:
    return SQSQueue(s)


def make_object_store(s: Settings) -> S3Store:
    return S3Store(s)


def make_secret_store(s: Settings) -> SecretsManagerStore:
    return SecretsManagerStore(s)
