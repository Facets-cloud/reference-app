"""Select cloud adapters by CLOUD=aws|gcp|azure. Imports are lazy so an image only
needs the SDKs for the cloud it runs on."""

from __future__ import annotations

from functools import lru_cache

from ..config import settings
from .base import Message, ObjectStore, Queue, SecretStore

__all__ = ["Message", "Queue", "ObjectStore", "SecretStore", "queue", "object_store", "secret_store"]


def _module():
    cloud = settings().cloud
    if cloud == "aws":
        from . import aws as m
    elif cloud == "gcp":
        from . import gcp as m
    elif cloud == "azure":
        from . import azure as m
    else:
        raise ValueError(f"CLOUD must be aws, gcp or azure (got {cloud!r})")
    return m


@lru_cache
def queue() -> Queue:
    return _module().make_queue(settings())


@lru_cache
def object_store() -> ObjectStore:
    return _module().make_object_store(settings())


@lru_cache
def secret_store() -> SecretStore:
    s = settings()
    if s.secret_backend == "env":
        from .envsecret import EnvSecretStore

        return EnvSecretStore(s)
    return _module().make_secret_store(s)
