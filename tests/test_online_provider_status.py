"""Credential status labels must reflect each online provider's actual auth requirements."""
from types import SimpleNamespace

from krai_player.ui.main_window import _online_provider_status_label


def test_audius_and_internet_archive_do_not_claim_user_credentials_are_configured():
    assert _online_provider_status_label("Audius", SimpleNamespace(api_key="")) == (
        "Audius · публичный API (ключ опционален)"
    )
    assert _online_provider_status_label("Internet Archive", SimpleNamespace()) == (
        "Internet Archive · ключ не требуется"
    )


def test_jamendo_requires_client_id():
    assert _online_provider_status_label("Jamendo", SimpleNamespace(client_id="")) == (
        "Jamendo · нужны credentials"
    )
    assert _online_provider_status_label("Jamendo", SimpleNamespace(client_id="client")) == (
        "Jamendo · credentials настроены"
    )


def test_soundcloud_requires_both_application_credentials():
    assert _online_provider_status_label(
        "SoundCloud", SimpleNamespace(client_id="client", client_secret="")
    ) == "SoundCloud · отключён: требуется письменное разрешение"
    assert _online_provider_status_label(
        "SoundCloud", SimpleNamespace(
            client_id="client", client_secret="secret", aggregation_approved=True
        )
    ) == "SoundCloud · credentials настроены"


def test_lastfm_requires_api_key_and_public_catalogs_do_not():
    from krai_player.core.online_music import LastFmProvider, MusicBrainzProvider, AppleItunesProvider

    assert _online_provider_status_label("Last.fm", LastFmProvider(api_key="")) == (
        "Last.fm · нужны credentials"
    )
    assert _online_provider_status_label("Last.fm", LastFmProvider(api_key="configured")) == (
        "Last.fm · credentials настроены"
    )
    assert _online_provider_status_label("MusicBrainz", MusicBrainzProvider()) == (
        "MusicBrainz · ключ не требуется"
    )
    assert _online_provider_status_label("Apple iTunes", AppleItunesProvider()) == (
        "Apple iTunes · ключ не требуется"
    )


def test_ccmixter_is_a_public_catalog_without_credentials():
    from krai_player.core.online_music import CCMixterProvider

    assert _online_provider_status_label("ccMixter", CCMixterProvider()) == (
        "ccMixter · ключ не требуется"
    )
