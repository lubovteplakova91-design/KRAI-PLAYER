# Online Music: baseline audit and provider feasibility

Audit date: 2026-12-17  
Repository: `lubovteplakova91-design/KRAI-PLAYER`  
Audited ref: `KRAI-PLAYER` (base commit `e2bc4c20c6e7323f41f3e6f850f11dca982c6a32`)

## 1. Baseline repository audit

The checked-in default-branch tree contains the local media library, a LibVLC playback engine, UI code, and a very small test suite. It does **not** contain an Online Music page, an online provider registry, an online result model, or provider adapters for Audius, Jamendo, Internet Archive, or SoundCloud. Searches of the checked-in Python source for those provider names and online-music terms found no integration code.

| Component | Evidence in source | Status |
|---|---|---|
| Local music library | `main_window.py`, `database.py`, `metadata.py` | Implemented for local files |
| LibVLC | `engine.py`, `python-vlc` in requirements | Initialized; local file playback path exists |
| Online music search | No provider/search implementation found | Absent |
| Audius | No adapter or credentials/configuration | Not connected |
| Jamendo | No adapter or client ID configuration | Not connected |
| Internet Archive | No adapter | Not connected |
| SoundCloud | No adapter or OAuth flow | Not connected |
| Genre/mood discovery | No UI or provider filter model | Absent |
| Unified online-track model | No model/schema found | Absent |
| Online integration tests | None found | Absent |

Consequently, there are no existing online sources that can honestly be marked as passing artist search, title search, stream resolution, or LibVLC playback. The online-source count currently implemented in this repository is zero. This is a source-code audit, not a claim that a running copy of the application has no separately installed plugins or uncommitted code.

### Playback findings

- `KraiPlaybackEngine.load_and_play()` checks `os.path.exists(file_path)`, creates media using `instance.media_new(self.current_path)`, and therefore implements a local-file path rather than a network-URL playback path.
- After `player.play()` returns anything other than -1, it sets logical state to `playing` and emits `state_changed("playing")` immediately. This only confirms that LibVLC accepted the request; it does not confirm that media opened or audio output began.
- The poller later observes VLC states and emits errors, but the initial optimistic state can already have been shown. This is a concrete source-level explanation for false-positive playing UI during failed starts.
- The engine already has a single player, volume, pause/stop, position polling, and end-event infrastructure. A future network-media implementation should extend this engine rather than add a second player window. It needs a URL-specific media-open path, asynchronous open/playing/error state transitions, and request timeouts.

## 2. Provider feasibility and rights

### Audius — recommended first integration

- Official REST API: `https://docs.audius.co/api/`; public read endpoints generally work without credentials, while an API key raises rate limits.
- Supports track search, pagination, genre and mood filters, track metadata, artwork, duration, creator information, canonical permalink, and `/tracks/{track_id}/stream`.
- Track records expose fields including `is_streamable`, `is_downloadable`, `mood`, `genre`, `duration`, artwork, and access/gating information. The adapter must reject non-streamable or gated items and handle stream failures.
- Audius terms describe an Open Music License by default for API-accessible creator content, while creators may select more restrictive Creative Commons licenses or disable API access. Preserve creator attribution and track-level license/access information; do not assume every catalog entry is universally reusable.
- Genre and mood are native search filters. Language and vocal/instrumental are not established as first-class filters in the track-search endpoint reviewed; do not fabricate them. Use explicit tags only where actually present, otherwise label the filter unsupported for Audius.

Status: **API technically suitable; integration not implemented; live playback not tested.**

### Jamendo — recommended second integration, pending app credentials

- Official API v3 documentation: `https://developer.jamendo.com/v3.0/docs`; every read request requires a registered `client_id`. The documentation's sample ID is explicitly for testing read API only and must not be shipped as KRAI's production credential.
- The tracks endpoint supports text search over track, album, artist and tags; `tags` uses AND semantics, while `fuzzytags` uses OR-like matching with relevance ordering. It provides audio URL, artwork, duration, artist/album metadata, music tags, license data, and `audiodownload_allowed`.
- Genre/instrument/theme tags, `vocalinstrumental`, `lang` (two-letter language code), and `speed` are documented. These map well to genre, mood/tag, language, vocal/instrumental and coarse tempo filters.
- The returned `audio` URL is the API's listening stream field; `audiodownload` is separate and must not be used for a no-download streaming implementation. Respect the per-track Creative Commons license and artist attribution.
- Jamendo's API terms state free use for non-commercial applications; commercial use requires a separate licence/quote from Jamendo. The app owner must register the KRAI application and confirm the applicable usage category before production integration.

Status: **API technically suitable; production integration blocked on KRAI-owned client ID and confirmation of non-commercial/commercial usage terms.**

### Internet Archive — supplemental source, rights-gated per item

- Official Advanced Search API and metadata API provide search, pagination, item identifiers, metadata, and file listings.
- Audio items are heterogeneous (music, spoken word, radio, field recordings, historical recordings). A `mediatype:audio` match is not proof of a music track or permission to stream it.
- Rights metadata is item-specific and may be a free-text statement. Only expose playable items when the record has a sufficiently clear public-domain or compatible Creative Commons permission and the relevant file is actually available. Unknown/ambiguous rights must remain metadata-only or be excluded.
- File URLs are item/file-specific; there is no guarantee of a single normalized stream format, duration field, or reliable genre/mood taxonomy. Verify MIME type, size, duration, file availability, and redirects before handing a URL to LibVLC. Never download/store the media file.

Status: **Useful supplemental archive; implementation must be strict about rights and file formats; live API and playback not tested.**

### SoundCloud — do not add as an ordinary multi-source streaming provider without written approval

- SoundCloud has official search, OAuth 2.1, track metadata, stream/transcoding endpoints, and an official Widget API. Track access is differentiated as playable, preview, or blocked; geo-blocked/paywalled tracks may not expose streams.
- The API Terms of Use explicitly restrict creating an alternative on-demand service that aggregates and streams user-uploaded content from multiple users, except where such use is explicitly licensed. That is very close to KRAI's requested multi-source on-demand music aggregator.
- Therefore do not implement a SoundCloud aggregator or custom LibVLC stream path based solely on API availability. Reconsider only after SoundCloud gives written approval for the specific KRAI use case. An official widget for an individual track may be a separate, constrained option, but it does not meet the unified LibVLC player requirement.

Status: **API exists; requested aggregator use is not cleared by the published terms; excluded pending written approval.**

### Other candidates

| Candidate | Search/metadata | Playback | Decision |
|---|---|---|---|
| MusicBrainz | Excellent open metadata search for artists, recordings, releases, durations/tags | No audio hosting or playback API | Optional metadata enrichment only; not a playable source |
| Spotify | Official metadata and playback-control APIs; Web Playback SDK | Requires Premium user session and official Spotify player; streaming app policy says apps may not be commercial | Not a LibVLC source; defer due account and platform restrictions |
| Free Music Archive | Former API has been shut down | FMA explicitly disallows hotlinking its hosted audio and prohibits unapproved query forwarding/HTML scraping | Exclude unless FMA grants approval and a compliant hosting model is agreed |

## 3. Genre and mood mapping

The UI may present the requested Russian categories, but each provider adapter must map them to that provider's actual vocabulary and report unsupported filters. Do not send invented genre or mood labels and do not silently broaden strict filters.

- Audius: use its native `genre` and `mood` arrays. Keep user-facing Russian labels separate from canonical provider values. Verify actual returned values before adding aliases.
- Jamendo: use `tags` for strict AND combinations and `fuzzytags` for broader OR combinations. Use documented `musicinfo` fields for genres, instrumental/vocal, language, and speed. Mood aliases should be based on Jamendo's returned `vartags`/theme vocabulary and tested mappings.
- Internet Archive: map only to explicit item subjects/tags and rank transparently; do not claim structured mood filtering.
- SoundCloud: no integration until written approval; its `genres` field is not a permission grant.
- Multiple genre selections should use provider-supported multi-value filters. If a provider's semantics differ (AND vs OR), expose that difference or merge separate requests and deduplicate.

Suggested internal filter model: `query`, `genres[]`, `moods[]`, `language`, `vocal_mode`, `bpm_min`, `bpm_max`, `page`, `page_size`. Each adapter returns both normalized tracks and a capability report indicating which requested filters it applied, approximated, or could not apply.

## 4. Recommended normalized track contract

Each result should include: `provider`, `provider_track_id`, `title`, `artist`, `album`, `artwork_url`, `duration_ms`, `genres[]`, `moods[]`, `language`, `vocal_mode`, `bpm`, `permalink`, `license`, `availability`, `playback_kind`, and an opaque provider track identifier. Do not persist expiring stream URLs or cache audio. Stream resolution should happen immediately before playback and remain in memory only.

## 5. Baseline CI/build status

The repository has a Windows x64 GitHub Actions workflow at `.github/workflows/windows-build.yml`. The latest observed base-branch run (run 533, commit `e2bc4c2...`) completed with **failure** before tests actually started: dependency installation passed, but the workflow invoked `pytest -q` without installing pytest, so PowerShell reported that the `pytest` command was not recognized. The Windows build and artifact upload were skipped. A prior run (run 523) failed at the same step. The audit branch now adds an explicit `pip install pytest` step; its new run must still confirm that tests execute and that the Windows build succeeds. No successful Windows x64 artifact is currently available.

The checked-in tree also warrants a packaging/import consistency check: `main.py` imports `krai_player.core.*` and `krai_player.ui.*`, while the audited Git tree lists root-level modules and does not list a `krai_player/` package directory. The test configuration adds the repository root to `sys.path`, but no package directory appears in that tree. This should be resolved before treating later integration CI as trustworthy.

## 6. What has and has not been tested

- Source inspection: completed for `main.py`, `main_window.py`, `engine.py`, `metadata.py`, `database.py`, `requirements.txt`, tests and workflow.
- Official API and policy documentation review: completed for Audius, Jamendo, Internet Archive, SoundCloud, Spotify, MusicBrainz and Free Music Archive.
- Live provider API calls: not completed in this environment; direct API URLs were not retrievable through the available web inspection path.
- Real track count: 0 counted. No API results were imported into KRAI or counted as a successful integration test.
- LibVLC network-stream playback: not tested.
- Pause/resume/skip against online streams: not tested.
- Windows x64 build: not successful; CI failed before the build step.

## 7. Implementation order

1. Repair and prove the current repository/package layout and green baseline CI without changing the existing UI.
2. Refactor LibVLC opening into local-file and network-location paths; use actual LibVLC state/events to confirm playback; add timeouts, cancellation and safe error transitions.
3. Add a provider-neutral model and asynchronous provider interface.
4. Implement Audius first, with real API contract tests and a live smoke test using public read endpoints.
5. Register KRAI's Jamendo application and store its client ID through environment/configuration, then implement the Jamendo adapter.
6. Add Internet Archive as a rights-gated supplemental adapter.
7. Add provider capability-aware genre/mood/language/vocal/tempo filters and transparent unsupported-filter messaging.
8. Add UI modes Search / Genres / Mood inside the actual Online Music page after that page's real location in the intended source tree is confirmed.
9. Add real-network integration tests (opt-in), deterministic unit tests, playback tests with a local HTTP fixture, and a manual Windows audio acceptance checklist.
10. Keep SoundCloud excluded until written approval is obtained.

No provider has been connected by this audit commit. No successful audio playback or Windows build is claimed.
