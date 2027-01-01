"""SQLite implementation of Bible reader storage."""

from __future__ import annotations

from collections.abc import Sequence

from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse, VerseNote
from mybible.storage.database import SQLiteDatabase


class SQLiteBibleRepository:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    def list_translations(self) -> Sequence[BibleTranslation]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT translation_id, name, language_code, abbreviation, license_status, source_info "
                "FROM bible_translations ORDER BY language_code <> 'ko', name"
            ).fetchall()
        return [BibleTranslation(**dict(row)) for row in rows]

    def list_books(self) -> Sequence[BibleBook]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT book_id, canonical_order, name_ko, testament FROM bible_books "
                "ORDER BY canonical_order"
            ).fetchall()
        return [BibleBook(**dict(row)) for row in rows]

    def list_chapters(self, translation_id: str, book_id: str) -> Sequence[int]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT chapter FROM bible_verses WHERE translation_id = ? AND book_id = ? "
                "ORDER BY chapter",
                (translation_id, book_id),
            ).fetchall()
        return [row["chapter"] for row in rows]

    def list_verses(self, translation_id: str, book_id: str, chapter: int) -> Sequence[BibleVerse]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT verse, verse_end, text FROM bible_verses "
                "WHERE translation_id = ? AND book_id = ? AND chapter = ? ORDER BY verse",
                (translation_id, book_id, chapter),
            ).fetchall()
            notes: dict[int, list[VerseNote]] = {}
            for row in connection.execute(
                "SELECT verse, position, marker, note FROM verse_notes "
                "WHERE translation_id = ? AND book_id = ? AND chapter = ? ORDER BY verse, number",
                (translation_id, book_id, chapter),
            ):
                notes.setdefault(row["verse"], []).append(VerseNote(row["position"], row["marker"], row["note"]))
        return [
            BibleVerse(
                BibleReference(translation_id, book_id, chapter, row["verse"], row["verse_end"]), row["text"],
                tuple(notes.get(row["verse"], ())),
            )
            for row in rows
        ]

    def has_notes(self, translation_id: str) -> bool:
        with self._database.connection() as connection:
            return connection.execute(
                "SELECT 1 FROM verse_notes WHERE translation_id = ? LIMIT 1", (translation_id,)
            ).fetchone() is not None

    def search_verses(self, translation_id: str, query: str, limit: int) -> Sequence[BibleVerse]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT v.book_id, v.chapter, v.verse, v.verse_end, v.text FROM bible_verses v "
                "JOIN bible_books b ON b.book_id = v.book_id "
                "WHERE v.translation_id = ? AND instr(lower(replace(replace(replace(v.text, '[', ''), ']', ''), '’', char(39))), lower(?)) > 0 "
                "ORDER BY b.canonical_order, v.chapter, v.verse LIMIT ?",
                (translation_id, query.replace("’", "'"), limit),
            ).fetchall()
        return [
            BibleVerse(BibleReference(translation_id, row["book_id"], row["chapter"], row["verse"], row["verse_end"]), row["text"])
            for row in rows
        ]

    # Import workflows will validate licensing before calling these methods.
    def upsert_translation(self, translation: BibleTranslation) -> None:
        with self._database.connection() as connection:
            connection.execute(
                """INSERT INTO bible_translations
                (translation_id, name, language_code, abbreviation, license_status, source_info)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(translation_id) DO UPDATE SET
                    name=excluded.name, language_code=excluded.language_code,
                    abbreviation=excluded.abbreviation, license_status=excluded.license_status,
                    source_info=excluded.source_info""",
                (translation.translation_id, translation.name, translation.language_code,
                 translation.abbreviation, translation.license_status, translation.source_info),
            )

    def upsert_book(self, book: BibleBook) -> None:
        with self._database.connection() as connection:
            connection.execute(
                """INSERT INTO bible_books (book_id, canonical_order, name_ko, testament)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(book_id) DO UPDATE SET canonical_order=excluded.canonical_order,
                    name_ko=excluded.name_ko, testament=excluded.testament""",
                (book.book_id, book.canonical_order, book.name_ko, book.testament),
            )

    def upsert_verse(self, verse: BibleVerse) -> None:
        ref = verse.reference
        with self._database.connection() as connection:
            connection.execute(
                """INSERT INTO bible_verses (translation_id, book_id, chapter, verse, verse_end, text)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(translation_id, book_id, chapter, verse) DO UPDATE SET text=excluded.text, verse_end=excluded.verse_end""",
                (ref.translation_id, ref.book_id, ref.chapter, ref.verse, ref.end_verse, verse.text),
            )
