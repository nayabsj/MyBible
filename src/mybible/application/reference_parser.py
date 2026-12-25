"""Parse typed Bible references such as ``베드로후서 1:7`` or ``벧후1:6-8``."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from mybible.domain.bible import BibleBook

_ABBREVIATIONS = dict(zip(
    "창 출 레 민 신 수 삿 룻 삼상 삼하 왕상 왕하 대상 대하 스 느 에 욥 시 잠 전 아 사 렘 애 겔 단 호 욜 암 옵 욘 미 나 합 습 학 슥 말 "
    "마 막 눅 요 행 롬 고전 고후 갈 엡 빌 골 살전 살후 딤전 딤후 딛 몬 히 약 벧전 벧후 요일 요이 요삼 유 계".split(),
    range(1, 67),
))
_PATTERN = re.compile(
    r"^\s*(?P<book>[가-힣]+?)\s*(?P<chapter>\d+)\s*(?:장|편)?"
    r"(?:\s*[:：]?\s*(?<![\d])(?P<verse>\d+)(?:\s*[-~–]\s*(?P<end>\d+))?\s*절?)?\s*$"
)


@dataclass(frozen=True, slots=True)
class ParsedReference:
    book_id: str
    chapter: int
    verse: int | None = None
    end_verse: int | None = None


def parse_reference(text: str, books: Sequence[BibleBook]) -> ParsedReference | None:
    match = _PATTERN.match(text)
    if match is None:
        return None
    name = match["book"]
    order = _ABBREVIATIONS.get(name)
    book = next((b for b in books if b.name_ko == name or b.canonical_order == order), None)
    if book is None:
        return None
    verse = int(match["verse"]) if match["verse"] else None
    end = int(match["end"]) if match["end"] else None
    if end is not None and (verse is None or end <= verse):
        end = None
    return ParsedReference(book.book_id, int(match["chapter"]), verse, end)
