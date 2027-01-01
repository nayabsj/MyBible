"""QT domain models. Markdown is always the sole body source."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from mybible.domain.bible import BibleReference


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

    def __post_init__(self) -> None:
        if self.visibility not in {"private", "shared"}:
            raise ValueError("visibility must be private or shared")


@dataclass(frozen=True, slots=True)
class QTSummary:
    qt_id: str
    title: str
    updated_at: datetime
    visibility: str
    snippet: str = ""
    reference: BibleReference | None = None  # the first place it is linked to
