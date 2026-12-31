"""SQLite storage for hymn numbers, titles and their videos. No lyrics or scores."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass

from mybible.storage.database import SQLiteDatabase


@dataclass(frozen=True, slots=True)
class Hymn:
    number: int
    title: str


@dataclass(frozen=True, slots=True)
class HymnVideo:
    number: int
    video_id: str
    label: str
    is_default: bool = False


_VIDEO_COLUMNS = "number, video_id, label, is_default"
# A hymn the user changed replaces the content's; without videos it is gone.
_HYMNS = """(SELECT number, title FROM user_hymns u
    WHERE EXISTS (SELECT 1 FROM user_hymn_videos v WHERE v.number = u.number)
    UNION ALL SELECT number, title FROM hymns b
    WHERE NOT EXISTS (SELECT 1 FROM user_hymns u WHERE u.number = b.number))"""


class HymnRepository:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    def search(self, text: str = "") -> list[Hymn]:
        """All hymns, or those whose number or title matches."""
        text = text.strip().removesuffix("장")
        where, values = "", ()
        if text.isdigit():
            where, values = "WHERE number = ?", (int(text),)
        elif text:
            where, values = "WHERE instr(replace(title, ' ', ''), ?) > 0", (text.replace(" ", ""),)
        with self._database.connection() as connection:
            rows = connection.execute(f"SELECT number, title FROM {_HYMNS} {where} ORDER BY number", values).fetchall()
        return [Hymn(row["number"], row["title"]) for row in rows]

    def videos(self, number: int) -> list[HymnVideo]:
        with self._database.connection() as connection:
            table = "user_hymn_videos" if self._is_changed(connection, number) else "hymn_videos"
            rows = connection.execute(
                f"SELECT video_id, label, is_default FROM {table} WHERE number = ? ORDER BY is_default DESC, rowid",
                (number,),
            ).fetchall()
        return [HymnVideo(number, r["video_id"], r["label"], bool(r["is_default"])) for r in rows]

    def add(self, hymn: Hymn, video: HymnVideo) -> None:
        """Add a video, creating the hymn if needed. An existing title is kept."""
        with self._changing(hymn.number) as connection:
            connection.execute("INSERT OR IGNORE INTO user_hymns (number, title) VALUES (?, ?)", (hymn.number, hymn.title))
            # A hymn whose videos were all deleted comes back under the new title.
            connection.execute(
                "UPDATE user_hymns SET title = ? WHERE number = ? "
                "AND NOT EXISTS (SELECT 1 FROM user_hymn_videos WHERE number = ?)",
                (hymn.title, hymn.number, hymn.number),
            )
            connection.execute(
                """INSERT INTO user_hymn_videos (number, video_id, label) VALUES (?, ?, ?)
                ON CONFLICT(number, video_id) DO UPDATE SET label=excluded.label""",
                (hymn.number, video.video_id, video.label),
            )
            self._ensure_default(connection, hymn.number)

    def set_default(self, number: int, video_id: str) -> None:
        with self._changing(number) as connection:
            connection.execute("UPDATE user_hymn_videos SET is_default = (video_id = ?) WHERE number = ?", (video_id, number))

    def delete(self, number: int, video_id: str) -> None:
        with self._changing(number) as connection:
            connection.execute("DELETE FROM user_hymn_videos WHERE number = ? AND video_id = ?", (number, video_id))
            self._ensure_default(connection, number)

    @contextmanager
    def _changing(self, number: int):
        """Edit the user's copy of one hymn, and drop it if it ends up as the content has it."""
        with self._database.connection() as connection:
            if not self._is_changed(connection, number):
                connection.execute("INSERT INTO user_hymns SELECT number, title FROM hymns WHERE number = ?", (number,))
                connection.execute(
                    f"INSERT INTO user_hymn_videos ({_VIDEO_COLUMNS}) "
                    f"SELECT {_VIDEO_COLUMNS} FROM hymn_videos WHERE number = ? ORDER BY rowid",
                    (number,),
                )
            yield connection
            if self._rows(connection, "hymn_videos", number) == self._rows(connection, "user_hymn_videos", number):
                connection.execute("DELETE FROM user_hymns WHERE number = ?", (number,))

    @staticmethod
    def _is_changed(connection, number: int) -> bool:
        return connection.execute("SELECT 1 FROM user_hymns WHERE number = ?", (number,)).fetchone() is not None

    @staticmethod
    def _rows(connection, table: str, number: int) -> list[tuple]:
        return sorted(tuple(row) for row in connection.execute(f"SELECT {_VIDEO_COLUMNS} FROM {table} WHERE number = ?", (number,)))

    @staticmethod
    def _ensure_default(connection, number: int) -> None:
        connection.execute(
            """UPDATE user_hymn_videos SET is_default = 1 WHERE rowid = (
                SELECT rowid FROM user_hymn_videos WHERE number = ? ORDER BY rowid LIMIT 1
            ) AND NOT EXISTS (SELECT 1 FROM user_hymn_videos WHERE number = ? AND is_default = 1)""",
            (number, number),
        )
