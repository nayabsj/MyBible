"""Filesystem Markdown source plus SQLite QT metadata repository."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from mybible.domain.bible import BibleReference
from mybible.domain.qt import QTDocument, QTSummary
from mybible.errors import QTSourceChangedError
from mybible.storage.database import SQLiteDatabase


def _canonical(reference: BibleReference | None, books: dict[str, int]) -> tuple[int, int, int]:
    """Sort key in Bible order; notes without a place come last."""
    if reference is None:
        return 999, 0, 0
    return books.get(reference.book_id, 998), reference.chapter, reference.verse


class QTRepository:
    def __init__(self, database: SQLiteDatabase, markdown_root: Path) -> None:
        self._database = database
        self._markdown_root = Path(markdown_root)

    def get(self, qt_id: str | None) -> QTDocument | None:
        if not qt_id:
            return None
        with self._database.connection() as connection:
            row = connection.execute("SELECT * FROM qts WHERE qt_id = ?", (qt_id,)).fetchone()
            if row is None:
                return None
            references = connection.execute(
                "SELECT translation_id, book_id, chapter_start, verse_start, verse_end FROM qt_references WHERE qt_id = ? ORDER BY rowid",
                (qt_id,),
            ).fetchall()
            tags = connection.execute("SELECT tag_name FROM qt_tags WHERE qt_id = ? ORDER BY tag_name", (qt_id,)).fetchall()
        path = Path(row["markdown_path"])
        if not path.exists():
            raise FileNotFoundError(f"QT Markdown source is missing: {path}")
        markdown = self._read(path)
        return QTDocument(
            qt_id=row["qt_id"], title=row["title"], markdown=markdown,
            created_at=datetime.fromisoformat(row["created_at"]), updated_at=datetime.fromisoformat(row["updated_at"]),
            visibility=row["visibility"], category=row["category"],
            references=tuple(BibleReference(item["translation_id"], item["book_id"], item["chapter_start"], item["verse_start"],
                                            item["verse_end"] if item["verse_end"] > item["verse_start"] else None) for item in references),
            tags=tuple(item["tag_name"] for item in tags),
        )

    def list_summaries(
        self, query: str = "", book_id: str | None = None, chapter: int | None = None, order: str = "updated"
    ) -> list[QTSummary]:
        """Search title, body and tags, optionally limited to QTs linked to one chapter."""
        term = f"%{query.strip()}%"
        sql = """SELECT qt_id, title, updated_at, visibility, category, substr(plain_text_index, 1, 80) AS snippet FROM qts
            WHERE (title LIKE ? OR plain_text_index LIKE ?
                   OR EXISTS (SELECT 1 FROM qt_tags t WHERE t.qt_id = qts.qt_id AND t.tag_name LIKE ?))"""
        values: list[object] = [term, term, term]
        if book_id is not None and chapter is not None:
            sql += """ AND EXISTS (SELECT 1 FROM qt_references r WHERE r.qt_id = qts.qt_id
                AND r.book_id = ? AND ? BETWEEN r.chapter_start AND r.chapter_end)"""
            values += [book_id, chapter]
        with self._database.connection() as connection:
            orders = {"updated": "updated_at DESC", "created": "created_at DESC", "title": "title COLLATE NOCASE",
                      "bible": "updated_at DESC"}
            rows = connection.execute(f"{sql} ORDER BY {orders[order]}", values).fetchall()
            firsts: dict[str, BibleReference] = {}
            for item in connection.execute(
                "SELECT qt_id, translation_id, book_id, chapter_start, verse_start, verse_end FROM qt_references ORDER BY rowid"
            ):
                firsts.setdefault(item["qt_id"], BibleReference(
                    item["translation_id"], item["book_id"], item["chapter_start"], item["verse_start"],
                    item["verse_end"] if item["verse_end"] > item["verse_start"] else None,
                ))
            if order == "bible":
                books = {r["book_id"]: r["canonical_order"] for r in connection.execute("SELECT * FROM bible_books")}
                rows = sorted(rows, key=lambda row: _canonical(firsts.get(row["qt_id"]), books))
        return [
            QTSummary(row["qt_id"], row["title"], datetime.fromisoformat(row["updated_at"]), row["visibility"],
                      row["snippet"], firsts.get(row["qt_id"]), row["category"])
            for row in rows
        ]

    def linked_verses(self, book_id: str, chapter: int) -> set[int]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT verse_start, verse_end FROM qt_references WHERE book_id = ? AND chapter_start = ?",
                (book_id, chapter),
            ).fetchall()
        return {verse for row in rows for verse in range(row["verse_start"], row["verse_end"] + 1)}

    def save(self, document: QTDocument, expected_source: str | None = None) -> None:
        """Write the source and its index.

        An existing file is replaced only if it still holds what the caller last
        saw (``expected_source``, or the last saved content when not given).
        """
        self._database.migrate()
        self._markdown_root.mkdir(parents=True, exist_ok=True)
        path = self._markdown_root / f"{document.qt_id}.md"
        if path.exists():
            current = self._read(path)
            if current != document.markdown and not self._is_expected(document.qt_id, current, expected_source):
                raise QTSourceChangedError(f"QT Markdown source was changed outside the editor: {path}")
        self._atomic_write(path, document.markdown)
        source_hash = hashlib.sha256(document.markdown.encode("utf-8")).hexdigest()
        plain_text = self._plain_text(document.markdown)
        with self._database.connection() as connection:
            connection.execute(
                """INSERT INTO qts (qt_id, created_at, updated_at, markdown_path, title, visibility, status, plain_text_index, source_hash, category)
                VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?)
                ON CONFLICT(qt_id) DO UPDATE SET updated_at=excluded.updated_at, markdown_path=excluded.markdown_path,
                title=excluded.title, plain_text_index=excluded.plain_text_index, source_hash=excluded.source_hash, category=excluded.category""",
                (document.qt_id, document.created_at.isoformat(), document.updated_at.isoformat(), str(path), document.title,
                 document.visibility, plain_text, source_hash, document.category),
            )
            connection.execute("DELETE FROM qt_references WHERE qt_id = ?", (document.qt_id,))
            connection.execute("DELETE FROM qt_tags WHERE qt_id = ?", (document.qt_id,))
            connection.executemany(
                """INSERT INTO qt_references (qt_id, translation_id, book_id, chapter_start, verse_start, chapter_end, verse_end)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                [(document.qt_id, ref.translation_id, ref.book_id, ref.chapter, ref.verse, ref.chapter, ref.last_verse) for ref in dict.fromkeys(document.references)],
            )
            tags = sorted({tag.strip() for tag in document.tags if tag.strip()})
            connection.executemany("INSERT OR IGNORE INTO tags (name) VALUES (?)", [(tag,) for tag in tags])
            connection.executemany("INSERT INTO qt_tags (qt_id, tag_name) VALUES (?, ?)", [(document.qt_id, tag) for tag in tags])

    def _is_expected(self, qt_id: str, current: str, expected_source: str | None) -> bool:
        if expected_source is not None:
            return current == expected_source
        with self._database.connection() as connection:
            row = connection.execute("SELECT source_hash FROM qts WHERE qt_id = ?", (qt_id,)).fetchone()
        return row is not None and row["source_hash"] == hashlib.sha256(current.encode("utf-8")).hexdigest()

    @staticmethod
    def _read(path: Path) -> str:
        # newline="" keeps the user's line endings exactly as they are on disk.
        with path.open(encoding="utf-8", newline="") as source:
            return source.read()

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", delete=False, dir=path.parent, suffix=".tmp") as temporary:
            temporary_path = Path(temporary.name)
        try:
            temporary_path.write_text(content, encoding="utf-8", newline="")
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _plain_text(markdown: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[#*_>`\[\]()|-]", " ", markdown)).strip()
