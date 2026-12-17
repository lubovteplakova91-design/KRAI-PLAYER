"""OS-backed storage for online provider credentials.

Secrets are delegated to the platform credential vault (Windows Credential Manager
on Windows). They are deliberately not stored in KRAI's SQLite settings database.
"""
from __future__ import annotations

from typing import Any


class OnlineCredentialStore:
    SERVICE = "KRAI-PLAYER"
    KEYS = (
        "audius_api_key",
        "jamendo_client_id",
        "lastfm_api_key",
        "soundcloud_client_id",
        "soundcloud_client_secret",
    )

    def __init__(self, keyring_module: Any | None = None):
        if keyring_module is None:
            import keyring as keyring_module
        self._keyring = keyring_module

    def is_available(self) -> bool:
        try:
            backend = self._keyring.get_keyring()
            return float(getattr(backend, "priority", 0)) > 0
        except Exception:
            return False

    def get(self, key: str) -> str:
        if key not in self.KEYS or not self.is_available():
            return ""
        try:
            return str(self._keyring.get_password(self.SERVICE, key) or "")
        except Exception:
            return ""

    def load(self) -> dict[str, str]:
        return {
            key: value
            for key in self.KEYS
            if (value := self.get(key))
        }

    def set(self, key: str, value: str):
        if key not in self.KEYS:
            raise ValueError("Unknown online credential key.")
        if not self.is_available():
            raise RuntimeError(
                "Системное защищённое хранилище недоступно. Ключи не сохранены."
            )
        self._keyring.set_password(self.SERVICE, key, str(value))

    def delete(self, key: str):
        if key not in self.KEYS:
            raise ValueError("Unknown online credential key.")
        if not self.is_available():
            raise RuntimeError(
                "Системное защищённое хранилище недоступно. Ключи не удалены."
            )
        try:
            self._keyring.delete_password(self.SERVICE, key)
        except Exception as exc:
            # Deleting an absent key is an idempotent operation.
            if "not found" not in str(exc).lower() and "no password" not in str(exc).lower():
                raise

    def clear(self):
        for key in self.KEYS:
            self.delete(key)
