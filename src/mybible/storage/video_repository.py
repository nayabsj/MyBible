"""SQLite storage for chapter video links."""

from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

from mybible.domain.video import ChapterVideo
from mybible.storage.database import SQLiteDatabase


_SHIPPED = Path(__file__).with_name("default_videos.csv")
_COLUMNS = "edition, book_id, chapter, video_id, start_seconds"
_SAME_KEY = "u.edition = b.edition AND u.book_id = b.book_id AND u.chapter = b.chapter"
# The user's links laid over the content's.
_EFFECTIVE = f"""(SELECT {_COLUMNS} FROM user_videos WHERE video_id IS NOT NULL
    UNION ALL SELECT {_COLUMNS} FROM chapter_videos b
    WHERE NOT EXISTS (SELECT 1 FROM user_videos u WHERE {_SAME_KEY}))"""
_AT_KEY = "edition = ? AND book_id = ? AND chapter = ?"
Key = tuple[str, str, int]  # edition, book, chapter


class VideoRepository:
    def __init__(self, database: SQLiteDatabase, shipped: Path = _SHIPPED) -> None:
        self._database = database
        self._shipped = shipped

    def get(self, book_id: str, chapter: int, edition: str = "ko") -> ChapterVideo | None:
        with self._database.connection() as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM {_EFFECTIVE} WHERE {_AT_KEY}", (edition, book_id, chapter)
            ).fetchone()
        return _video(row) if row else None

    def all(self) -> dict[Key, ChapterVideo]:
        """Every link, keyed by (edition, book, chapter)."""
        return self._read(_EFFECTIVE)

    def defaults(self) -> dict[Key, ChapterVideo]:
        """The content's links, without the user's changes."""
        return self._read("chapter_videos")

    def timeline(self, video: ChapterVideo) -> list[ChapterVideo]:
        """The chapters of one recording, by the time they begin.

        Of chapters sharing a start (no time of their own yet) the first stands for all.
        """
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""SELECT {_COLUMNS} FROM {_EFFECTIVE} WHERE video_id = ? AND edition = ?
                ORDER BY start_seconds, chapter""",
                (video.video_id, video.edition),
            ).fetchall()
        starts: dict[int, ChapterVideo] = {}
        for row in rows:
            starts.setdefault(row["start_seconds"], _video(row))
        return list(starts.values())

    def save(self, video: ChapterVideo) -> None:
        key = (video.edition, video.book_id, video.chapter)
        with self._database.connection() as connection:
            base = connection.execute(
                f"SELECT video_id, start_seconds FROM chapter_videos WHERE {_AT_KEY}", key
            ).fetchone()
            if base and tuple(base) == (video.video_id, video.start_seconds):
                connection.execute(f"DELETE FROM user_videos WHERE {_AT_KEY}", key)  # nothing of the user's own
            else:
                self._override(connection, key, video.video_id, video.start_seconds)

    def delete(self, book_id: str, chapter: int, edition: str = "ko") -> None:
        key = (edition, book_id, chapter)
        with self._database.connection() as connection:
            if connection.execute(f"SELECT 1 FROM chapter_videos WHERE {_AT_KEY}", key).fetchone():
                self._override(connection, key, None, 0)  # hide the content's link
            else:
                connection.execute(f"DELETE FROM user_videos WHERE {_AT_KEY}", key)

    def differences(self, edition: str | None = None, book_id: str | None = None, chapter: int | None = None) -> dict[Key, ChapterVideo | None]:
        """What restoring would change in that scope; ``None`` means the link is removed."""
        current, defaults = self.all(), self.defaults()
        wanted = (edition, book_id, chapter)
        return {
            key: defaults.get(key)
            for key in current.keys() | defaults.keys()
            if current.get(key) != defaults.get(key) and all(w is None or w == k for w, k in zip(wanted, key))
        }

    def restore(self, changes: dict[Key, ChapterVideo | None]) -> None:
        """Apply ``differences`` all at once, by dropping the user's changes there."""
        with self._database.connection() as connection:
            connection.executemany(f"DELETE FROM user_videos WHERE {_AT_KEY}", list(changes))

    def seed(self) -> None:
        """Take the shipped links into the content when it has none or they were updated."""
        if not self._shipped.is_file():
            return
        text = self._shipped.read_text(encoding="utf-8")  # line endings are normalised
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        with self._database.connection() as connection:
            stored = connection.execute("SELECT value FROM content_info WHERE key = 'videos'").fetchone()
            filled = connection.execute("SELECT 1 FROM chapter_videos LIMIT 1").fetchone()
            if filled and stored and stored["value"] == digest:
                return
            # Links that were there before anything was recorded are kept as they are.
            if stored or not filled:
                rows = [
                    (r["edition"], r["book_id"], int(r["chapter"]), r["video_id"], int(r["start_seconds"]))
                    for r in csv.DictReader(io.StringIO(text))
                ]
                self._replace_content(connection, rows)
            self._record(connection, digest)

    def export(self, target: Path) -> int:
        """Make the links as they are now the content, and write them to ``target``.

        Returns how many there are. Writing to the shipped file makes it the
        list that other installations receive.
        """
        with self._database.connection() as connection:
            rows = [tuple(row) for row in connection.execute(
                f"""SELECT {", ".join("e." + c for c in _COLUMNS.split(", "))} FROM {_EFFECTIVE} e
                LEFT JOIN bible_books b ON b.book_id = e.book_id
                ORDER BY e.edition DESC, b.canonical_order, e.chapter"""
            )]
            buffer = io.StringIO()
            writer = csv.writer(buffer, lineterminator="\n")
            writer.writerow(_COLUMNS.split(", "))
            writer.writerows(rows)
            text = buffer.getvalue()
            Path(target).write_text(text, encoding="utf-8", newline="")
            self._replace_content(connection, rows)
            if Path(target).resolve() == self._shipped.resolve():
                self._record(connection, hashlib.sha256(text.encode("utf-8")).hexdigest())
        return len(rows)

    @property
    def shipped_file(self) -> Path:
        return self._shipped

    @staticmethod
    def _override(connection, key: Key, video_id: str | None, start: int) -> None:
        connection.execute(
            f"INSERT OR REPLACE INTO user_videos ({_COLUMNS}) VALUES (?, ?, ?, ?, ?)", (*key, video_id, start)
        )

    @staticmethod
    def _replace_content(connection, rows: list[tuple]) -> None:
        connection.execute("DELETE FROM chapter_videos")
        connection.executemany(f"INSERT INTO chapter_videos ({_COLUMNS}) VALUES (?, ?, ?, ?, ?)", rows)
        # Changes that now say the same as the content are no longer changes.
        connection.execute(
            f"""DELETE FROM user_videos AS u WHERE
                EXISTS (SELECT 1 FROM chapter_videos b WHERE {_SAME_KEY}
                        AND u.video_id = b.video_id AND u.start_seconds = b.start_seconds)
                OR (u.video_id IS NULL AND NOT EXISTS (SELECT 1 FROM chapter_videos b WHERE {_SAME_KEY}))"""
        )

    @staticmethod
    def _record(connection, digest: str) -> None:
        connection.execute("INSERT OR REPLACE INTO content_info (key, value) VALUES ('videos', ?)", (digest,))

    def _read(self, source: str) -> dict[Key, ChapterVideo]:
        with self._database.connection() as connection:
            rows = connection.execute(f"SELECT {_COLUMNS} FROM {source}").fetchall()
        return {(r["edition"], r["book_id"], r["chapter"]): _video(r) for r in rows}


def _video(row) -> ChapterVideo:
    return ChapterVideo(row["book_id"], row["chapter"], row["video_id"], row["start_seconds"], row["edition"])
