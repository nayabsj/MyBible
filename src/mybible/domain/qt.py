"""QT domain models. Markdown is always the sole body source."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from mybible.domain.bible import BibleReference

# What a note was written for, in the order offered. The first is a new note's.
QT_CATEGORIES = {"qt": "QT", "worship": "예배", "note": "일반노트"}


@dataclass(frozen=True, slots=True)
class QTDocument:
    qt_id: str
    title: str
    markdown: str
    created_at: datetime
    updated_at: datetime
    visibility: str = "private"
    references: tuple[BibleReference, ...] = ()
    tags: tuple[str, ...] = ()
    category: str = "qt"

    def __post_init__(self) -> None:
        if self.visibility not in {"private", "shared"}:
            raise ValueError("visibility must be private or shared")
        if self.category not in QT_CATEGORIES:
            raise ValueError(f"unknown note category: {self.category}")


@dataclass(frozen=True, slots=True)
class QTSummary:
    qt_id: str
    title: str
    updated_at: datetime
    visibility: str
    snippet: str = ""
    reference: BibleReference | None = None  # the first place it is linked to
    category: str = "qt"
