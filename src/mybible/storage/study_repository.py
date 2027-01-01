"""The reader's own marks: highlights, bookmarks and visit history (user database)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from mybible.storage.database import SQLiteDatabase

HIGHLIGHT_COLORS = {"yellow": "노랑", "green": "초록", "blue": "파랑", "pink": "분홍"}
_HISTORY_KEPT = 500


@dataclass(frozen=True, slots=True)
class Highlight:
    """A marked stretch of one verse.

    ``start`` and ``end`` count characters of the text on screen, so a partial
    mark belongs to one translation.  ``0, 0`` marks the whole verse, in every
    translation.
    """

    book_id: str
    chapter: int
    verse: int
    translation_id: str
    start: int
    end: int
    color: str
    text: str
    created_at: str = ""

    @property
    def whole(self) -> bool:
        return self.start == 0 and self.end == 0


@dataclass(frozen=True, slots=True)
class Place:
    book_id: str
    chapter: int
    verse: int
    created_at: str


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class StudyRepository:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    # -- highlights -------------------------------------------------------
    def highlights(self, book_id: str, chapter: int, translation_id: str) -> list[Highlight]:
        """Marks to show on a chapter of one translation."""
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM highlights WHERE book_id = ? AND chapter = ? "
                "AND (translation_id = ? OR (start_pos = 0 AND end_pos = 0)) ORDER BY verse, start_pos",
                (book_id, chapter, translation_id),
            ).fetchall()
        return [self._highlight(row) for row in rows]

    def all_highlights(self, limit: int = 500) -> list[Highlight]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM highlights ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._highlight(row) for row in rows]

    def add_highlight(self, mark: Highlight) -> None:
        """Save a mark, replacing those it covers."""
        with self._database.connection() as connection:
            self._clear(connection, mark.book_id, mark.chapter, mark.verse, mark.translation_id, mark.start, mark.end)
            connection.execute(
                "INSERT INTO highlights (book_id, chapter, verse, translation_id, start_pos, end_pos, color, text, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (mark.book_id, mark.chapter, mark.verse, mark.translation_id, mark.start, mark.end, mark.color,
                 mark.text, mark.created_at or _now()),
            )

    def remove_highlights(
        self, book_id: str, chapter: int, verse: int, translation_id: str, start: int = 0, end: int = 0
    ) -> None:
        """Erase the marks touching a stretch; ``0, 0`` erases everything shown on the verse."""
        with self._database.connection() as connection:
            self._clear(connection, book_id, chapter, verse, translation_id, start, end)

    @staticmethod
    def _clear(connection, book_id, chapter, verse, translation_id, start, end) -> None:
        sql = ("DELETE FROM highlights WHERE book_id = ? AND chapter = ? AND verse = ? "
               "AND (translation_id = ? OR (start_pos = 0 AND end_pos = 0))")
        values = [book_id, chapter, verse, translation_id]
        if end:
            sql += " AND ((start_pos = 0 AND end_pos = 0) OR (start_pos < ? AND end_pos > ?))"
            values += [end, start]
        connection.execute(sql, values)

    @staticmethod
    def _highlight(row) -> Highlight:
        return Highlight(row["book_id"], row["chapter"], row["verse"], row["translation_id"], row["start_pos"],
                         row["end_pos"], row["color"], row["text"], row["created_at"])

    # -- bookmarks --------------------------------------------------------
    def toggle_bookmark(self, book_id: str, chapter: int, verse: int) -> bool:
        """Add or remove a bookmark; return whether it is set now."""
        with self._database.connection() as connection:
            removed = connection.execute(
                "DELETE FROM bookmarks WHERE book_id = ? AND chapter = ? AND verse = ?", (book_id, chapter, verse)
            ).rowcount
            if not removed:
                connection.execute("INSERT INTO bookmarks VALUES (?, ?, ?, ?)", (book_id, chapter, verse, _now()))
        return not removed

    def bookmarked_verses(self, book_id: str, chapter: int) -> set[int]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT verse FROM bookmarks WHERE book_id = ? AND chapter = ?", (book_id, chapter)
            ).fetchall()
        return {row[0] for row in rows}

    def bookmarks(self) -> list[Place]:
        with self._database.connection() as connection:
            rows = connection.execute("SELECT * FROM bookmarks ORDER BY created_at DESC, rowid DESC").fetchall()
        return [Place(row["book_id"], row["chapter"], row["verse"], row["created_at"]) for row in rows]

    # -- history ----------------------------------------------------------
    def visit(self, book_id: str, chapter: int) -> None:
        with self._database.connection() as connection:
            last = connection.execute("SELECT book_id, chapter FROM history ORDER BY id DESC LIMIT 1").fetchone()
            if last and (last["book_id"], last["chapter"]) == (book_id, chapter):
                return
            connection.execute(
                "INSERT INTO history (book_id, chapter, visited_at) VALUES (?, ?, ?)", (book_id, chapter, _now())
            )
            connection.execute("DELETE FROM history WHERE id <= (SELECT MAX(id) FROM history) - ?", (_HISTORY_KEPT,))

    def history(self, limit: int = 30) -> list[Place]:
        """Chapters visited, newest first."""
        with self._database.connection() as connection:
            rows = connection.execute("SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [Place(row["book_id"], row["chapter"], 1, row["visited_at"]) for row in rows]
