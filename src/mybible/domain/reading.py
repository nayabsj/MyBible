"""Reading plans: one row per day (Day 1, Day 2 …), each cell naming chapters such as ``창 1-3`` or ``시 18(상)``."""

from __future__ import annotations

import re
from dataclasses import dataclass

from mybible.storage.bible_import import _BOOKS
from mybible.storage.versification import VERSES_PER_CHAPTER

MAX_COUNT = 9
BOOK_IDS = tuple(book_id for book_id, _ in _BOOKS)
BOOK_NAMES = dict(_BOOKS)
SHORT_NAMES = dict(zip(BOOK_IDS, (
    "창 출 레 민 신 수 삿 룻 삼상 삼하 왕상 왕하 대상 대하 스 느 에 욥 시 잠 전 아 사 렘 애 겔 단 호 욜 암 옵 욘 미 나 합 습 "
    "학 슥 말 마 막 눅 요 행 롬 고전 고후 갈 엡 빌 골 살전 살후 딤전 딤후 딛 몬 히 약 벧전 벧후 요일 요이 요삼 유 계").split()))
_BY_NAME = {name: book_id for book_id, name in SHORT_NAMES.items()} | {name: book_id for book_id, name in _BOOKS}
_BY_NAME |= {"시편": "PSA", "마태": "MAT"}

# Ranges offered when a plan is divided into days automatically.
SCOPES = {
    "성경 전체": BOOK_IDS,
    "구약": BOOK_IDS[:39],
    "신약": BOOK_IDS[39:],
    "사복음서": ("MAT", "MRK", "LUK", "JHN"),
    "시편·잠언": ("PSA", "PRO"),
}

_VERSES = re.compile(r"^([가-힣]+)?\s*(\d+)\s*:\s*(\d+)(?:\s*[-~–]\s*(\d+))?\s*절?$")
_PART = re.compile(r"\((상|하)\)$")
_TERM = re.compile(r"^([가-힣]+)?\s*(?:(\d+)\s*장?(?:\s*[-~–]\s*(\d+)\s*장?)?)?$")
# An optional first field naming the day; the order of the lines is what counts.
_HEAD = re.compile(r"^(?:(?:day)?\s*\d+(?:\s*[/.]\s*\d+)?|-)?$", re.IGNORECASE)


@dataclass(frozen=True)
class Chapter:
    book_id: str
    chapter: int
    part: str = ""  # "상", "하" or verses such as "15-23" when only part of the chapter is read


@dataclass(frozen=True)
class Cell:
    text: str
    chapters: tuple[Chapter, ...]


def parse_cell(text: str) -> Cell:
    """``창 1-3``, ``마 1``, ``옵 1, 욘 1``, ``시 18(상)``, ``민 9:15-23``, ``룻`` (the whole book)."""
    chapters: list[Chapter] = []
    book_id = None
    for term in (part.strip() for part in text.split(",")):
        verses = _VERSES.match(term)
        if verses:
            book_id = _BY_NAME.get(verses[1]) if verses[1] else book_id
            number, first, last = int(verses[2]), int(verses[3]), int(verses[4] or verses[3])
            if book_id is None or not 1 <= number <= len(VERSES_PER_CHAPTER[book_id]) or (
                    not 1 <= first <= last <= VERSES_PER_CHAPTER[book_id][number - 1]):
                raise ValueError(f"없는 책이나 절입니다: ‘{text}’")
            chapters.append(Chapter(book_id, number, f"{first}-{last}" if last > first else str(first)))
            continue
        marked = _PART.search(term)
        part = marked.group(1) if marked else ""
        match = _TERM.match(_PART.sub("", term).strip())
        if not term or not match or not (match[1] or match[2]):
            raise ValueError(f"읽을 수 없는 본문입니다: ‘{text}’")
        if match[1]:
            book_id = _BY_NAME.get(match[1])
        if book_id is None:
            raise ValueError(f"알 수 없는 책 이름입니다: ‘{text}’")
        last_chapter = len(VERSES_PER_CHAPTER[book_id])
        first = int(match[2]) if match[2] else 1
        last = int(match[3]) if match[3] else first if match[2] else last_chapter
        if not 1 <= first <= last <= last_chapter:
            raise ValueError(f"{BOOK_NAMES[book_id]}에 없는 장입니다: ‘{text}’")
        chapters.extend(Chapter(book_id, number, part) for number in range(first, last + 1))
    return Cell(text.strip(), tuple(chapters))


def parse_row(line: str) -> tuple[Cell, ...]:
    """``Day 1 | 창 1-3 | 마 1``; the ``Day 1`` may be left out."""
    fields = [field.strip() for field in line.split("|")]
    if _HEAD.match(fields[0]):
        fields = fields[1:]
    cells = tuple(parse_cell(field) for field in fields if field)
    if not cells:
        raise ValueError("읽을 본문을 적어 주세요")
    return cells


def parse_plan(text: str) -> list[tuple[Cell, ...]]:
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            rows.append(parse_row(line))
        except ValueError as error:
            raise ValueError(f"{number}번째 줄: {error}") from None
    if not rows:
        raise ValueError("읽을 본문이 한 줄도 없습니다")
    return rows


def format_row(cells: tuple[Cell, ...], day: int) -> str:
    return " | ".join((f"Day {day}", *(cell.text for cell in cells)))


def _compact(chapters: list[tuple[str, int]]) -> str:
    """[(GEN, 1), (GEN, 2), (EXO, 1)] -> ``창 1-2, 출 1``."""
    spans: list[list] = []
    for book_id, number in chapters:
        if spans and spans[-1][0] == book_id and spans[-1][2] == number - 1:
            spans[-1][2] = number
        else:
            spans.append([book_id, number, number])
    return ", ".join(
        f"{SHORT_NAMES[book_id]} {first}" if first == last else f"{SHORT_NAMES[book_id]} {first}-{last}"
        for book_id, first, last in spans
    )


def generate(scope: str, days: int) -> str:
    """Share the chapters of ``scope`` over ``days`` days by verse count, as plan text."""
    chapters = [(book_id, number, verses) for book_id in SCOPES[scope]
                for number, verses in enumerate(VERSES_PER_CHAPTER[book_id], 1)]
    days = max(1, min(days, len(chapters), 365))
    total = sum(verses for *_, verses in chapters)
    lines, index, done = [], 0, 0
    for day in range(days):
        goal = total * (day + 1) / days
        today = []
        # At least one chapter a day, and enough must be left for the days that follow.
        while index < len(chapters) and len(chapters) - index > days - day - 1:
            book_id, number, verses = chapters[index]
            if today and done + verses / 2 > goal:
                break
            today.append((book_id, number))
            done += verses
            index += 1
        lines.append(f"Day {day + 1} | {_compact(today)}")
    return "\n".join(lines)
