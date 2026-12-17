import os
import sqlite3
import json
import time
from pathlib import Path

from .constants import DEFAULT_VOLUME


def get_app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    app_dir = Path(base) / "KRAI_PLAYER"
    app_dir.mkdir(parents=True, exist_ok=True)
    (app_dir / "covers").mkdir(parents=True, exist_ok=True)
    return app_dir


class MediaDatabase:
    def __init__(self, db_path: str | None = None):
        if db_path is None:
            db_path = str(get_app_data_dir() / "krai_library.db")
        self.db_path = db_path
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        cur = self.conn.cursor()
        cur.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;

        CREATE TABLE IF NOT EXISTS media_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_path TEXT UNIQUE NOT NULL,
            media_type TEXT NOT NULL CHECK(media_type IN ('video', 'audio')),
            title TEXT NOT NULL,
            artist TEXT DEFAULT 'Неизвестный исполнитель',
            album TEXT DEFAULT 'Без альбома',
            duration_ms INTEGER DEFAULT 0,
            resolution TEXT DEFAULT '',
            codec TEXT DEFAULT '',
            bitrate INTEGER DEFAULT 0,
            file_size INTEGER DEFAULT 0,
            modified_at_ns INTEGER DEFAULT 0,
            poster_path TEXT DEFAULT '',
            last_position_ms INTEGER DEFAULT 0,
            play_count INTEGER DEFAULT 0,
            last_played_at REAL DEFAULT 0,
            added_at REAL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS excluded_media (
            file_path TEXT PRIMARY KEY,
            media_type TEXT NOT NULL DEFAULT 'video',
            file_size INTEGER DEFAULT 0,
            modified_at_ns INTEGER DEFAULT 0,
            excluded_at REAL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS watched_folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_path TEXT UNIQUE NOT NULL,
            added_at REAL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            cover_path TEXT DEFAULT '',
            created_at REAL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS playlist_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            playlist_id INTEGER NOT NULL,
            media_id INTEGER NOT NULL,
            position INTEGER DEFAULT 0,
            FOREIGN KEY(playlist_id) REFERENCES playlists(id) ON DELETE CASCADE,
            FOREIGN KEY(media_id) REFERENCES media_items(id) ON DELETE CASCADE,
            UNIQUE(playlist_id, media_id)
        );

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS online_play_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            track_id TEXT NOT NULL,
            title TEXT NOT NULL,
            artist TEXT DEFAULT '',
            duration_ms INTEGER DEFAULT 0,
            artwork_url TEXT DEFAULT '',
            source_url TEXT DEFAULT '',
            license_url TEXT DEFAULT '',
            attribution TEXT DEFAULT '',
            played_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_online_play_history_played_at
            ON online_play_history(played_at DESC, id DESC);
        """)
        columns = {
            row["name"] for row in cur.execute("PRAGMA table_info(media_items)").fetchall()
        }
        if "modified_at_ns" not in columns:
            cur.execute("ALTER TABLE media_items ADD COLUMN modified_at_ns INTEGER DEFAULT 0")
        self.conn.commit()
        self._seed_defaults()

    def _seed_defaults(self):
        defaults = {
            "volume": str(DEFAULT_VOLUME),
            "muted": "0",
            "playback_rate": "1.0",
            "shuffle": "0",
            "repeat_mode": "off",  # off, all, one
            "eq_preset": "Flat",
            "eq_preamp": "0.0",
            "eq_custom_presets": "{}",
            "time_display_mode": "elapsed",
            "auto_next_episode": "0",
            "eq_bands": json.dumps([0.0] * 10),
            "ui_scale": "1.0",
            "ui_palette": "silver",
            "ui_gradient": "diagonal",
            "auto_scan_on_start": "1",
            "resume_playback": "1",
            "visualizer_enabled": "1",
        }
        cur = self.conn.cursor()
        for k, v in defaults.items():
            cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
        self.conn.commit()

    # --- Settings ---
    def get_setting(self, key: str, default: str = "") -> str:
        cur = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = cur.fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str):
        self.conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        self.conn.commit()

    # --- Watched Folders ---
    def add_watched_folder(self, folder_path: str):
        norm = os.path.normpath(folder_path)
        self.conn.execute(
            "INSERT OR IGNORE INTO watched_folders (folder_path, added_at) VALUES (?, ?)",
            (norm, time.time()),
        )
        self.conn.commit()

    def remove_watched_folder(self, folder_path: str):
        norm = os.path.normpath(folder_path)
        self.conn.execute("DELETE FROM watched_folders WHERE folder_path = ?", (norm,))
        self.conn.commit()

    def get_watched_folders(self) -> list[str]:
        cur = self.conn.execute("SELECT folder_path FROM watched_folders ORDER BY added_at DESC")
        return [r["folder_path"] for r in cur.fetchall()]

    # --- Media Items ---
    def get_scan_cache(self) -> dict[str, tuple[int, int]]:
        """Return file size and modification time for incremental library scanning."""
        cur = self.conn.execute(
            """
            SELECT file_path, file_size, modified_at_ns FROM media_items
            UNION ALL
            SELECT file_path, file_size, modified_at_ns FROM excluded_media
            """
        )
        cache = {}
        for row in cur.fetchall():
            key = os.path.normcase(os.path.abspath(row["file_path"]))
            cache[key] = (
                int(row["file_size"] or 0),
                int(row["modified_at_ns"] or 0),
            )
        return cache

    def upsert_media(self, item: dict, commit: bool = True) -> int:
        norm_path = os.path.normpath(item["file_path"])
        excluded = self.conn.execute(
            "SELECT 1 FROM excluded_media WHERE file_path = ?",
            (norm_path,),
        ).fetchone()
        if excluded:
            # Keep the exclusion cache current if the file changes on disk.
            self.conn.execute(
                "UPDATE excluded_media SET file_size = ?, modified_at_ns = ? WHERE file_path = ?",
                (
                    item.get("file_size", 0),
                    item.get("modified_at_ns", 0),
                    norm_path,
                ),
            )
            if commit:
                self.conn.commit()
            return 0

        now = time.time()
        cur = self.conn.cursor()
        cur.execute("SELECT id, poster_path FROM media_items WHERE file_path = ?", (norm_path,))
        existing = cur.fetchone()
        if existing:
            poster = existing["poster_path"] or item.get("poster_path", "")
            cur.execute("""
                UPDATE media_items SET
                    media_type = ?,
                    title = ?,
                    artist = ?,
                    album = ?,
                    duration_ms = CASE WHEN ? > 0 THEN ? ELSE duration_ms END,
                    resolution = CASE WHEN ? != '' THEN ? ELSE resolution END,
                    codec = CASE WHEN ? != '' THEN ? ELSE codec END,
                    bitrate = CASE WHEN ? > 0 THEN ? ELSE bitrate END,
                    file_size = ?,
                    modified_at_ns = ?,
                    poster_path = ?
                WHERE id = ?
            """, (
                item["media_type"],
                item["title"],
                item.get("artist", "Неизвестный исполнитель"),
                item.get("album", "Без альбома"),
                item.get("duration_ms", 0), item.get("duration_ms", 0),
                item.get("resolution", ""), item.get("resolution", ""),
                item.get("codec", ""), item.get("codec", ""),
                item.get("bitrate", 0), item.get("bitrate", 0),
                item.get("file_size", 0),
                item.get("modified_at_ns", 0),
                poster,
                existing["id"],
            ))
            if commit:
                self.conn.commit()
            return existing["id"]
        else:
            cur.execute("""
                INSERT INTO media_items (
                    file_path, media_type, title, artist, album,
                    duration_ms, resolution, codec, bitrate, file_size,
                    modified_at_ns, poster_path, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                norm_path,
                item["media_type"],
                item["title"],
                item.get("artist", "Неизвестный исполнитель"),
                item.get("album", "Без альбома"),
                item.get("duration_ms", 0),
                item.get("resolution", ""),
                item.get("codec", ""),
                item.get("bitrate", 0),
                item.get("file_size", 0),
                item.get("modified_at_ns", 0),
                item.get("poster_path", ""),
                now,
            ))
            if commit:
                self.conn.commit()
            return cur.lastrowid

    def upsert_media_batch(self, items: list[dict]):
        """Persist a group of scanned files in one SQLite transaction."""
        if not items:
            return
        try:
            for item in items:
                self.upsert_media(item, commit=False)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def count_media(self, media_type: str | None = None) -> int:
        query = "SELECT COUNT(*) FROM media_items"
        params = ()
        if media_type in ("video", "audio"):
            query += " WHERE media_type = ?"
            params = (media_type,)
        row = self.conn.execute(query, params).fetchone()
        return int(row[0] or 0)

    def get_media_by_path(self, file_path: str) -> dict | None:
        norm_path = os.path.normpath(file_path)
        cur = self.conn.execute("SELECT * FROM media_items WHERE file_path = ?", (norm_path,))
        row = cur.fetchone()
        return dict(row) if row else None

    def get_media_by_id(self, media_id: int) -> dict | None:
        cur = self.conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def get_all_media(
        self,
        media_type: str | None = None,
        search: str = "",
        sort_by: str = "added_at_desc",
    ) -> list[dict]:
        query = "SELECT * FROM media_items WHERE 1=1"
        params: list = []
        if media_type in ("video", "audio"):
            query += " AND media_type = ?"
            params.append(media_type)
        if search.strip():
            like = f"%{search.strip()}%"
            query += " AND (title LIKE ? OR artist LIKE ? OR album LIKE ? OR file_path LIKE ?)"
            params.extend([like, like, like, like])

        order_map = {
            "added_at_desc": "added_at DESC, title COLLATE NOCASE ASC",
            "added_at_asc": "added_at ASC, title COLLATE NOCASE ASC",
            "title_asc": "title COLLATE NOCASE ASC",
            "title_desc": "title COLLATE NOCASE DESC",
            "artist_asc": "artist COLLATE NOCASE ASC, title COLLATE NOCASE ASC",
            "duration_desc": "duration_ms DESC",
            "recent_desc": "last_played_at DESC",
        }
        query += f" ORDER BY {order_map.get(sort_by, 'added_at DESC')}"
        cur = self.conn.execute(query, params)
        return [dict(r) for r in cur.fetchall()]

    def update_playback_progress(self, file_path: str, position_ms: int, duration_ms: int = 0):
        norm_path = os.path.normpath(file_path)
        # If within 5 seconds of end, reset resume position to 0
        if duration_ms > 15000 and position_ms >= duration_ms - 5000:
            position_ms = 0
        self.conn.execute(
            """
            UPDATE media_items
            SET last_position_ms = ?,
                duration_ms = CASE WHEN ? > 0 THEN ? ELSE duration_ms END
            WHERE file_path = ?
            """,
            (max(0, int(position_ms)), int(duration_ms), int(duration_ms), norm_path),
        )
        self.conn.commit()

    def mark_online_played(self, track: dict):
        """Persist a successfully loaded online track without retaining expiring stream URLs."""
        provider = str(track.get("provider") or "").strip()
        track_id = str(track.get("track_id") or "").strip()
        # SoundCloud API Terms prohibit persistent caching of its User Content.
        if provider.casefold() == "soundcloud":
            return
        if not provider or not track_id:
            return
        self.conn.execute(
            """
            INSERT INTO online_play_history (
                provider, track_id, title, artist, duration_ms,
                artwork_url, source_url, license_url, attribution, played_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                provider,
                track_id,
                str(track.get("title") or "Untitled"),
                str(track.get("artist") or "Unknown artist"),
                max(0, int(track.get("duration_ms", 0) or 0)),
                str(track.get("artwork_url") or ""),
                str(track.get("source_url") or ""),
                str(track.get("license_url") or ""),
                str(track.get("attribution") or ""),
                time.time(),
            ),
        )
        self.conn.commit()

    def get_online_play_history(self, limit: int = 100) -> list[dict]:
        limit = max(1, min(1000, int(limit)))
        rows = self.conn.execute(
            """
            SELECT provider, track_id, title, artist, duration_ms,
                   artwork_url, source_url, license_url, attribution, played_at
            FROM online_play_history
            ORDER BY played_at DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def mark_played(self, file_path: str):
        norm_path = os.path.normpath(file_path)
        self.conn.execute(
            "UPDATE media_items SET play_count = play_count + 1, last_played_at = ? WHERE file_path = ?",
            (time.time(), norm_path),
        )
        self.conn.commit()

    def update_poster(self, media_id: int, poster_path: str):
        self.conn.execute("UPDATE media_items SET poster_path = ? WHERE id = ?", (poster_path, media_id))
        self.conn.commit()

    def delete_media(self, media_id: int):
        self.conn.execute("DELETE FROM media_items WHERE id = ?", (media_id,))
        self.conn.commit()

    def _exclude_and_delete_media_rows(self, where_sql: str, params: list) -> int:
        """Remove matching records from the library without deleting disk files."""
        rows = self.conn.execute(
            f"""
            SELECT id, file_path, media_type, file_size, modified_at_ns
            FROM media_items
            WHERE {where_sql}
            """,
            params,
        ).fetchall()
        if not rows:
            return 0

        now = time.time()
        self.conn.executemany(
            """
            INSERT OR REPLACE INTO excluded_media
                (file_path, media_type, file_size, modified_at_ns, excluded_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    os.path.normpath(row["file_path"]),
                    row["media_type"],
                    int(row["file_size"] or 0),
                    int(row["modified_at_ns"] or 0),
                    now,
                )
                for row in rows
            ],
        )
        self.conn.executemany(
            "DELETE FROM media_items WHERE id = ?",
            [(row["id"],) for row in rows],
        )
        self.conn.commit()
        return len(rows)

    def remove_video_media(self, media_ids: list[int]) -> int:
        """Remove selected video entries from the library, preserving their files."""
        ids = sorted({int(media_id) for media_id in media_ids if media_id is not None})
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        return self._exclude_and_delete_media_rows(
            f"media_type = ? AND id IN ({placeholders})",
            ["video", *ids],
        )

    def clear_video_media(self) -> int:
        """Clear all video entries from the library without touching the files."""
        return self._exclude_and_delete_media_rows("media_type = ?", ["video"])

    def restore_excluded_media(self, file_path: str) -> bool:
        """Allow one explicitly opened file to be indexed again."""
        norm_path = os.path.normpath(file_path)
        cur = self.conn.execute(
            "DELETE FROM excluded_media WHERE file_path = ?",
            (norm_path,),
        )
        if cur.rowcount:
            self.conn.commit()
            return True
        return False

    def restore_excluded_media_in_folder(self, folder_path: str) -> int:
        """Allow files under a folder to be indexed when the user adds it again."""
        folder = os.path.normpath(folder_path)
        prefix = folder + os.sep
        cur = self.conn.execute(
            "DELETE FROM excluded_media WHERE substr(file_path, 1, ?) = ?",
            (len(prefix), prefix),
        )
        if cur.rowcount:
            self.conn.commit()
        return max(0, cur.rowcount)

    def prune_missing_files(self) -> int:
        cur = self.conn.execute("SELECT id, file_path FROM media_items")
        removed = 0
        for row in cur.fetchall():
            if not os.path.exists(row["file_path"]):
                self.conn.execute("DELETE FROM media_items WHERE id = ?", (row["id"],))
                removed += 1
        if removed:
            self.conn.commit()
        return removed

    # --- Playlists ---
    def create_playlist(self, name: str) -> int:
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO playlists (name, created_at) VALUES (?, ?)",
            (name.strip(), time.time()),
        )
        self.conn.commit()
        return cur.lastrowid

    def rename_playlist(self, playlist_id: int, new_name: str):
        self.conn.execute("UPDATE playlists SET name = ? WHERE id = ?", (new_name.strip(), playlist_id))
        self.conn.commit()

    def delete_playlist(self, playlist_id: int):
        self.conn.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))
        self.conn.commit()

    def get_playlists(self) -> list[dict]:
        cur = self.conn.execute("""
            SELECT p.*, COUNT(pi.id) AS track_count
            FROM playlists p
            LEFT JOIN playlist_items pi ON p.id = pi.playlist_id
            GROUP BY p.id
            ORDER BY p.created_at DESC
        """)
        return [dict(r) for r in cur.fetchall()]

    def add_to_playlist(self, playlist_id: int, media_id: int):
        cur = self.conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM playlist_items WHERE playlist_id = ?",
            (playlist_id,),
        )
        next_pos = cur.fetchone()["next_pos"]
        self.conn.execute(
            "INSERT OR IGNORE INTO playlist_items (playlist_id, media_id, position) VALUES (?, ?, ?)",
            (playlist_id, media_id, next_pos),
        )
        self.conn.commit()

    def remove_from_playlist(self, playlist_id: int, media_id: int):
        self.conn.execute(
            "DELETE FROM playlist_items WHERE playlist_id = ? AND media_id = ?",
            (playlist_id, media_id),
        )
        self.conn.commit()

    def get_playlist_items(self, playlist_id: int) -> list[dict]:
        cur = self.conn.execute("""
            SELECT m.*
            FROM media_items m
            JOIN playlist_items pi ON m.id = pi.media_id
            WHERE pi.playlist_id = ?
            ORDER BY pi.position ASC
        """, (playlist_id,))
        return [dict(r) for r in cur.fetchall()]
