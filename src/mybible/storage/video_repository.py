"""SQLite storage for chapter video links."""

from __future__ import annotations

from mybible.domain.video import ChapterVideo
from mybible.storage.database import SQLiteDatabase


class VideoRepository:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    def get(self, book_id: str, chapter: int) -> ChapterVideo | None:
        with self._database.connection() as connection:
            row = connection.execute(
                "SELECT video_id, start_seconds FROM chapter_videos WHERE book_id = ? AND chapter = ?",
                (book_id, chapter),
            ).fetchone()
        return ChapterVideo(book_id, chapter, row["video_id"], row["start_seconds"]) if row else None

    def end_of(self, video: ChapterVideo) -> int | None:
        """Where the next registered chapter begins within the same video."""
        with self._database.connection() as connection:
            row = connection.execute(
                "SELECT MIN(start_seconds) AS end FROM chapter_videos WHERE video_id = ? AND start_seconds > ?",
                (video.video_id, video.start_seconds),
            ).fetchone()
        return row["end"]

    def save(self, video: ChapterVideo) -> None:
        with self._database.connection() as connection:
            connection.execute(
                """INSERT INTO chapter_videos (book_id, chapter, video_id, start_seconds) VALUES (?, ?, ?, ?)
                ON CONFLICT(book_id, chapter) DO UPDATE SET video_id=excluded.video_id, start_seconds=excluded.start_seconds""",
                (video.book_id, video.chapter, video.video_id, video.start_seconds),
            )

    def delete(self, book_id: str, chapter: int) -> None:
        with self._database.connection() as connection:
            connection.execute("DELETE FROM chapter_videos WHERE book_id = ? AND chapter = ?", (book_id, chapter))
