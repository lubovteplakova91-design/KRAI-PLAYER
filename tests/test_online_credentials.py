from types import SimpleNamespace

import pytest

from krai_player.core.online_credentials import OnlineCredentialStore


class FakeKeyring:
    def __init__(self, priority=1):
        self.backend = SimpleNamespace(priority=priority)
        self.values = {}

    def get_keyring(self):
        return self.backend

    def get_password(self, service, key):
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        self.values.pop((service, key), None)


def test_online_credentials_are_stored_in_platform_keyring_not_app_settings():
    backend = FakeKeyring()
    store = OnlineCredentialStore(backend)

    store.set("lastfm_api_key", "secret-value")

    assert store.get("lastfm_api_key") == "secret-value"
    assert store.load() == {"lastfm_api_key": "secret-value"}
    assert backend.values[(store.SERVICE, "lastfm_api_key")] == "secret-value"
    assert not hasattr(store, "settings")
    store.delete("lastfm_api_key")
    assert store.get("lastfm_api_key") == ""


def test_online_credentials_fail_closed_when_no_secure_backend_is_available():
    store = OnlineCredentialStore(FakeKeyring(priority=0))

    assert store.is_available() is False
    assert store.load() == {}
    with pytest.raises(RuntimeError, match="защищённое хранилище"):
        store.set("lastfm_api_key", "secret-value")


def test_unknown_online_credential_names_are_rejected():
    store = OnlineCredentialStore(FakeKeyring())
    with pytest.raises(ValueError, match="Unknown"):
        store.set("arbitrary", "secret")
