"""Parse typed Bible references such as ``베드로후서 1:7``, ``벧후1:6-8`` or ``2 Peter 1:7``."""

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
# In canonical order, without spaces. A name may be shortened from the end;
# where two books start alike the earlier one wins (``Jud`` is Judges).
_ENGLISH = (
    "genesis exodus leviticus numbers deuteronomy joshua judges ruth 1samuel 2samuel 1kings 2kings 1chronicles "
    "2chronicles ezra nehemiah esther job psalms proverbs ecclesiastes songofsolomon isaiah jeremiah lamentations "
    "ezekiel daniel hosea joel amos obadiah jonah micah nahum habakkuk zephaniah haggai zechariah malachi matthew "
    "mark luke john acts romans 1corinthians 2corinthians galatians ephesians philippians colossians "
    "1thessalonians 2thessalonians 1timothy 2timothy titus philemon hebrews james 1peter 2peter 1john 2john 3john "
    "jude revelation"
).split()
_ENGLISH_SHORT = {
    "songofsongs": 22, "mt": 40, "mk": 41, "mrk": 41, "lk": 42, "jn": 43, "jhn": 43, "php": 50,
    "1jn": 62, "2jn": 63, "3jn": 64,
}
_ENGLISH_PATTERN = re.compile(
    r"^\s*(?P<book>(?:[1-3]\s*)?[A-Za-z][A-Za-z .]*?)\.?\s*(?P<chapter>\d+)"
    r"(?:\s*[:：]\s*(?P<verse>\d+)(?:\s*[-~–]\s*(?P<end>\d+))?)?\s*$"
)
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


def _english_order(name: str) -> int | None:
    key = re.sub(r"[ .]", "", name).lower()
    if key in _ENGLISH_SHORT:
        return _ENGLISH_SHORT[key]
    if len(key.lstrip("123")) < 3:
        return None
    return next((order for order, full in enumerate(_ENGLISH, start=1) if full.startswith(key)), None)


def parse_reference(text: str, books: Sequence[BibleBook]) -> ParsedReference | None:
    match = _PATTERN.match(text) or _ENGLISH_PATTERN.match(text)
    if match is None:
        return None
    name = match["book"]
    order = _ABBREVIATIONS.get(name) or _english_order(name)
    book = next((b for b in books if b.name_ko == name or b.canonical_order == order), None)
    if book is None:
        return None
    verse = int(match["verse"]) if match["verse"] else None
    end = int(match["end"]) if match["end"] else None
    if end is not None and (verse is None or end <= verse):
        end = None
    return ParsedReference(book.book_id, int(match["chapter"]), verse, end)
