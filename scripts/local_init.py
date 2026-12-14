"""Create the queue (+DLQ), bucket and secret in the local emulators. Idempotent. Local only:
in real environments these are created by Facets modules from the blueprint."""

from __future__ import annotations

import json
import os
import sys
import time

CLOUD = os.environ.get("CLOUD", "aws")
MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "3"))


def retry(fn, what: str, tries: int = 60):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # emulator still starting
            if i == tries - 1:
                raise
            print(f"waiting for {what}: {type(e).__name__}", flush=True)
            time.sleep(2)


def aws() -> None:
    import boto3

    sqs, s3, sm = (boto3.client(n) for n in ("sqs", "s3", "secretsmanager"))
    q = os.environ["QUEUE_NAME"]
    dlq_url = retry(lambda: sqs.create_queue(QueueName=f"{q}-dlq")["QueueUrl"], "moto")
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    sqs.create_queue(
        QueueName=q,
        Attributes={
            "VisibilityTimeout": "30",
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(MAX_ATTEMPTS)}),
        },
    )
    try:
        s3.create_bucket(Bucket=os.environ["BUCKET_NAME"])
    except s3.exceptions.BucketAlreadyOwnedByYou:
        pass
    try:
        sm.create_secret(Name=os.environ["SECRET_NAME"], SecretString=os.environ["LOCAL_SECRET_VALUE"])
    except sm.exceptions.ResourceExistsException:
        pass


def gcp() -> None:
    from google.api_core.exceptions import AlreadyExists, Conflict
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import pubsub_v1, storage

    project = os.environ["GCP_PROJECT"]
    pub, sub = pubsub_v1.PublisherClient(), pubsub_v1.SubscriberClient()
    topic = pub.topic_path(project, os.environ["PUBSUB_TOPIC"])
    dl_topic = topic + "-dlq"
    for t in (topic, dl_topic):
        try:
            retry(lambda t=t: pub.create_topic(request={"name": t}), "pubsub emulator")
        except AlreadyExists:
            pass
    try:
        sub.create_subscription(
            request={
                "name": sub.subscription_path(project, os.environ["PUBSUB_SUBSCRIPTION"]),
                "topic": topic,
                "ack_deadline_seconds": 30,
                "dead_letter_policy": {"dead_letter_topic": dl_topic, "max_delivery_attempts": max(5, MAX_ATTEMPTS)},
            }
        )
    except AlreadyExists:
        pass
    gcs = storage.Client(project=project, credentials=AnonymousCredentials())
    try:
        retry(lambda: gcs.create_bucket(os.environ["BUCKET_NAME"]), "fake-gcs")
    except Conflict:
        pass


def azure() -> None:
    from azure.core.exceptions import ResourceExistsError
    from azure.storage.blob import BlobServiceClient

    svc = BlobServiceClient.from_connection_string(os.environ["AZURE_STORAGE_CONNECTION_STRING"])
    try:
        retry(lambda: svc.create_container(os.environ["BUCKET_NAME"]), "azurite")
    except ResourceExistsError:
        pass
    # The Service Bus queue is declared in local/servicebus-config.json; just wait for the emulator.
    from azure.servicebus import ServiceBusClient

    def _peek():
        with ServiceBusClient.from_connection_string(os.environ["SERVICEBUS_CONNECTION_STRING"]) as c:
            with c.get_queue_receiver(os.environ["QUEUE_NAME"]) as r:
                r.peek_messages(max_message_count=1)

    retry(_peek, "service bus emulator", tries=90)


if __name__ == "__main__":
    {"aws": aws, "gcp": gcp, "azure": azure}[CLOUD]()
    print(f"local {CLOUD} resources ready", flush=True)
    sys.exit(0)
