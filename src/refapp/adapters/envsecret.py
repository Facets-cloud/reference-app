"""Local-only secret backend (GCP Secret Manager and Azure Key Vault have no emulators)."""

from __future__ import annotations

from ..config import Settings


class EnvSecretStore:
    def __init__(self, s: Settings):
        self._value = s.secret_value

    def get(self, name: str) -> str:
        if self._value is None:
            raise RuntimeError("SECRET_BACKEND=env but SECRET_VALUE is not set")
        return self._value
