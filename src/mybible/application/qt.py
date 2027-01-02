"""Explicit QT save use case; no AI component receives write access here."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from mybible.domain.bible import BibleReference
from mybible.domain.qt import QTDocument
from mybible.storage.qt_repository import QTRepository


class QTService:
    def __init__(self, repository: QTRepository) -> None:
        self._repository = repository

    def save(self, *, markdown: str, title: str, references: tuple[BibleReference, ...] = (), tags: tuple[str, ...] = (), qt_id: str | None = None, expected_source: str | None = None, category: str | None = None) -> QTDocument:
        """Save user-supplied Markdown only after an explicit UI action."""
        now = datetime.now(UTC)
        existing = self._repository.get(qt_id) if qt_id else None
        document = QTDocument(
            qt_id=qt_id or str(uuid4()), title=title.strip() or "제목 없는 노트", markdown=markdown,
            created_at=existing.created_at if existing else now, updated_at=now,
            visibility=existing.visibility if existing else "private", references=references, tags=tags,
            category=category or (existing.category if existing else "qt"),
        )
        self._repository.save(document, expected_source)
        return document

    def get(self, qt_id: str) -> QTDocument | None:
        return self._repository.get(qt_id)

    def import_markdown(self, path: Path) -> QTDocument:
        """Copy an external Markdown file into a new QT; the original is only read."""
        data = Path(path).read_bytes()
        try:
            markdown = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            markdown = data.decode("cp949")
        return self.save(markdown=markdown, title=Path(path).stem)
