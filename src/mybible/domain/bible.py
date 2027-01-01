"""Stable, translation-independent Bible domain models."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BibleTranslation:
    translation_id: str
    name: str
    language_code: str
    abbreviation: str
    license_status: str
    source_info: str


@dataclass(frozen=True, slots=True)
class BibleBook:
    book_id: str
    canonical_order: int
    name_ko: str
    testament: str

    def __post_init__(self) -> None:
        if not 1 <= self.canonical_order <= 66:
            raise ValueError("canonical_order must be between 1 and 66")
        if self.testament not in {"old", "new"}:
            raise ValueError("testament must be 'old' or 'new'")


@dataclass(frozen=True, slots=True)
class BibleReference:
    translation_id: str
    book_id: str
    chapter: int
    verse: int
    end_verse: int | None = None

    def __post_init__(self) -> None:
        if self.chapter < 1 or self.verse < 1:
            raise ValueError("chapter and verse must be positive")
        if self.end_verse is not None and self.end_verse <= self.verse:
            raise ValueError("end_verse must be greater than verse")

    @property
    def last_verse(self) -> int:
        return self.end_verse or self.verse

    @property
    def verse_label(self) -> str:
        return f"{self.verse}-{self.end_verse}" if self.end_verse else str(self.verse)

    def overlaps(self, first: int, last: int) -> bool:
        return self.verse <= last and first <= self.last_verse


@dataclass(frozen=True, slots=True)
class VerseNote:
    """A footnote, kept apart from the verse so that reading, search and quoting skip it."""

    position: int  # where its mark goes in the verse text
    marker: str
    text: str


@dataclass(frozen=True, slots=True)
class BibleVerse:
    reference: BibleReference
    text: str
    notes: tuple[VerseNote, ...] = ()


def split_headings(text: str) -> list[tuple[str, str]]:
    """Split ``<section heading>`` markers into (heading, body) parts for display.

    A heading usually leads a verse, but can also fall in the middle of one.
    """
    pieces = re.split(r"<([^<>]*)>", text)
    parts = [("", pieces[0].strip())] if pieces[0].strip() else []
    parts += [(heading.strip(), body.strip()) for heading, body in zip(pieces[1::2], pieces[2::2])]
    return parts or [("", text)]
