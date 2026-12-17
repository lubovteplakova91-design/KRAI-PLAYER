# ZAYCEV.NET integration assessment

Date: 2026-12-17

## Decision

Use the official ZAYCEV.NET website and its own player inside a dedicated KRAI PLAYER browser page. Do not feed ZAYCEV.NET media URLs into LibVLC, proxy audio, scrape hidden endpoints, or emulate private APIs.

## Publicly documented capabilities observed

- The official About page describes a catalogue of more than 500,000 tracks, online listening without registration, smart search, and its own player technology.
- The live homepage exposes searchable navigation and catalogue entries with title, artist, artwork, and duration. Example homepage entries display duration in mm:ss.
- Individual public track pages expose title, artist, genre, duration, bitrate, and rights-holder metadata.
- ZAYCEV.NET's official subscription page says the paid subscription removes advertising and extends features; official product descriptions state that listening is available without registration/subscription for tracks available in the user's region.
- The official site says availability can vary by region and tracks may be removed when rights agreements expire. ZAYCEV.NET also explains that individual rightsholder contracts can impose limits such as short preview duration, download restrictions, or subscription-only full playback.

## API / partner integration

No public developer API, public SDK, documented catalogue endpoint, or third-party streaming contract was identified in the official public material reviewed. The main portal footer links to a user agreement, privacy policy, recommendation rules, subscription terms, and partner/rights-holder pages; no public third-party player SDK/API is advertised there. Internal website requests are not treated as a supported API. Revisit direct catalogue/API integration only after ZAYCEV.NET supplies written technical documentation and a licence/partner agreement explicitly authorizing third-party use.

Official business/rights-holder contact information is published by ZAYCEV.NET:
- legal@zaycev.net
- support-team@zaycev.net

## Audio URLs, LibVLC, and embedding

A public track page may show metadata and a play control, but that does not establish a right for KRAI PLAYER to extract or reuse its media URL. No official authorization for direct third-party LibVLC playback was found. Therefore direct stream playback is not implemented.

The published embed permission located during research is in rules explicitly scoped to zaycev.net/news and grants embed use for video content on that news site. It is not evidence of an embed licence for music on the main streaming portal. The current integration therefore navigates to the first-party music website in a normal embedded browser view, rather than copying an iframe, extracting audio, or creating a stream relay. This is a browser navigation container, not a claim that the music player has a separate third-party embed licence. If the site blocks its own pages in embedded contexts, use the provided "Open in browser" action.

## Authentication and subscription

The official About page says online listening is available without registration. The official subscription page describes an optional paid subscription, principally removing advertising. Track and regional restrictions can still apply. Users should sign in only through the official site UI if it requests authentication.

## Implemented application behavior

- Adds a dedicated ZAYCEV.NET navigation page.
- Loads https://zaycev.net/ in Qt WebEngine, allowing the official site to render its own search, metadata, cover art, and player.
- Uses an isolated, persistent Qt WebEngine profile under the user's application data directory so the user can retain the site's own session if they choose to sign in.
- Hides KRAI's local-library search/sort controls only while the ZAYCEV page is active; they remain intact on the other KRAI pages.
- The Windows PyInstaller command explicitly collects the Qt WebEngine Core and Widgets packages.
- Provides back, forward, reload, and open-in-default-browser controls.
- Keeps the existing KRAI local search and local audio/video playback code paths unchanged.
- Does not inspect or store audio URLs, authenticate on behalf of the user, bypass DRM, or circumvent access controls.
- Direct LibVLC integration remains intentionally unsupported pending written authorization and a documented API.

## Validation status

Source-level integration has been committed to a feature branch. Real playback must still be verified in the Windows 11 packaged build, because this environment cannot launch the target desktop application, complete any site login/CAPTCHA, or confirm audio output on the user's machine. Do not describe real playback as tested until that manual acceptance test succeeds.

## Sources

- https://zaycev.net/spages/about.shtml
- https://zaycev.net/
- https://subscription.zaycev.net/
- https://zaycev.net/pages/250952/25095245.shtml
- https://label.zaycev.net/
- https://zaycev.net/news/politics/rules_of_use (scope is zaycev.net/news; video embed clause only)
- https://play.google.com/store/apps/details?id=free.zaycev.net (official app listing; subscription/app feature information)
- https://zaycev.net/news/yamyzaicy/2024-22-8/66c577c103d6d2f6e0c0f8df/otkuda_u_zaycev_net_vzyalas_sova_i_kak_ona_chinit_buldozery_ (ZAYCEV.NET explanation of rights-holder-specific playback restrictions)
