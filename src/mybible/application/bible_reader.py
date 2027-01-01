"""Read-only use cases for Bible reader screens."""

from __future__ import annotations

from typing import Protocol, Sequence

from mybible.domain.bible import BibleBook, BibleTranslation, BibleVerse


class BibleReaderRepository(Protocol):
    def list_translations(self) -> Sequence[BibleTranslation]: ...
    def list_books(self) -> Sequence[BibleBook]: ...
    def list_chapters(self, translation_id: str, book_id: str) -> Sequence[int]: ...
    def list_verses(self, translation_id: str, book_id: str, chapter: int) -> Sequence[BibleVerse]: ...
    def search_verses(self, translation_id: str, query: str, limit: int) -> Sequence[BibleVerse]: ...
    def has_notes(self, translation_id: str) -> bool: ...


class BibleReaderService:
    """Provides stable reader queries without exposing SQL to the UI."""

    def __init__(self, repository: BibleReaderRepository) -> None:
        self._repository = repository

    def translations(self) -> Sequence[BibleTranslation]:
        return self._repository.list_translations()

    def books(self) -> Sequence[BibleBook]:
        return self._repository.list_books()

    def chapters(self, translation_id: str, book_id: str) -> Sequence[int]:
        return self._repository.list_chapters(translation_id, book_id)

    def verses(self, translation_id: str, book_id: str, chapter: int) -> Sequence[BibleVerse]:
        return self._repository.list_verses(translation_id, book_id, chapter)

    def has_notes(self, translation_id: str) -> bool:
        return self._repository.has_notes(translation_id)

    def search(self, translation_id: str, query: str, limit: int = 200) -> Sequence[BibleVerse]:
        query = query.strip()
        return self._repository.search_verses(translation_id, query, limit) if query else []
