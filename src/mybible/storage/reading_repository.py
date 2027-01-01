"""Reading plans and what has been read, kept in the user database."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from mybible.domain.reading import MAX_COUNT, VERSES_PER_CHAPTER, Cell, Chapter, format_row, generate, parse_plan, parse_row
from mybible.storage.database import SQLiteDatabase

_EXAMPLE = Path(__file__).with_name("default_plan_365.txt")
_WEEKS17 = Path(__file__).with_name("default_plan_17weeks.txt")


@dataclass(frozen=True)
class Plan:
    plan_id: int
    name: str


@dataclass(frozen=True)
class DayStat:
    day: str  # "YYYY-MM-DD"
    times: int  # how many times something was marked as read
    chapters: int


@dataclass(frozen=True)
class Progress:
    done: int  # chapters read at least once
    total: int
    rounds: int  # times the whole plan has been read
    marks: int  # every reading, repeats included


def _chapters_of(text: str) -> list[tuple[int, int, Chapter]]:
    return [(cell_number, index, chapter)
            for cell_number, cell in enumerate(parse_row(text))
            for index, chapter in enumerate(cell.chapters)]


class ReadingRepository:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    # -- plans -------------------------------------------------------------
    def plans(self) -> list[Plan]:
        with self._database.connection() as connection:
            found = connection.execute("SELECT plan_id, name FROM reading_plans ORDER BY plan_id").fetchall()
        return [Plan(row["plan_id"], row["name"]) for row in found]

    def rows(self, plan_id: int) -> list[tuple[int, tuple[Cell, ...]]]:
        """(position, cells) for every day; position 0 is Day 1."""
        with self._database.connection() as connection:
            found = connection.execute(
                "SELECT seq, line FROM reading_rows WHERE plan_id = ? ORDER BY seq", (plan_id,)
            ).fetchall()
        return [(row["seq"], parse_row(row["line"])) for row in found]

    def text(self, plan_id: int) -> str:
        return "\n".join(format_row(cells, seq + 1) for seq, cells in self.rows(plan_id))

    def counts(self, plan_id: int) -> dict[tuple[int, int, int], int]:
        """(row, cell, position in the cell) -> times read."""
        with self._database.connection() as connection:
            found = connection.execute(
                "SELECT seq, cell, idx, count FROM reading_marks WHERE plan_id = ?", (plan_id,)
            ).fetchall()
        return {(row["seq"], row["cell"], row["idx"]): row["count"] for row in found}

    def save(self, name: str, text: str, plan_id: int | None = None) -> int:
        """Create a plan or rewrite one; chapters that stay in the plan keep their records."""
        name = name.strip()
        if not name:
            raise ValueError("통독표 이름을 적어 주세요")
        rows = parse_plan(text)
        with self._database.connection() as connection:
            kept: dict[tuple, int] = {}
            moved: dict[tuple, tuple] = {}
            if plan_id is not None:
                old = connection.execute(
                    "SELECT seq, line FROM reading_rows WHERE plan_id = ? ORDER BY seq", (plan_id,)
                ).fetchall()
                marks = {(m["seq"], m["cell"], m["idx"]): m["count"] for m in connection.execute(
                    "SELECT seq, cell, idx, count FROM reading_marks WHERE plan_id = ?", (plan_id,))}
                seen: dict[tuple, int] = defaultdict(int)
                for row in old:
                    for cell, index, chapter in _chapters_of(row["line"]):
                        kept[(chapter, seen[chapter])] = marks.get((row["seq"], cell, index), 0)
                        moved[(chapter, seen[chapter])] = (row["seq"], cell, index)
                        seen[chapter] += 1
                connection.execute("UPDATE reading_plans SET name = ? WHERE plan_id = ?", (name, plan_id))
                connection.execute("DELETE FROM reading_rows WHERE plan_id = ?", (plan_id,))
                connection.execute("DELETE FROM reading_marks WHERE plan_id = ?", (plan_id,))
            else:
                plan_id = connection.execute(
                    "INSERT INTO reading_plans (name, year, created_at) VALUES (?, 0, ?)",  # year: unused
                    (name, datetime.now().isoformat(timespec="seconds")),
                ).lastrowid
            relocated: dict[tuple, tuple] = {}
            seen = defaultdict(int)
            for seq, row in enumerate(rows):
                connection.execute("INSERT INTO reading_rows (plan_id, seq, line) VALUES (?, ?, ?)",
                                   (plan_id, seq, format_row(row, seq + 1)))
                for cell, index, chapter in _chapters_of(format_row(row, seq + 1)):
                    identity = (chapter, seen[chapter])
                    seen[chapter] += 1
                    if identity in moved:
                        relocated[moved[identity]] = (seq, cell, index)
                    if kept.get(identity):
                        connection.execute("INSERT INTO reading_marks VALUES (?, ?, ?, ?, ?)",
                                           (plan_id, seq, cell, index, kept[identity]))
            # Point the log at the new places; what was removed from the plan stays as plain history.
            entries = connection.execute(
                "SELECT id, seq, cell, idx FROM reading_log WHERE plan_id = ?", (plan_id,)
            ).fetchall()
            for entry in entries:
                place = relocated.get((entry["seq"], entry["cell"], entry["idx"]))
                connection.execute(
                    "UPDATE reading_log SET plan_id = ?, seq = ?, cell = ?, idx = ? WHERE id = ?",
                    (plan_id if place else None, *(place or (None, None, None)), entry["id"]),
                )
        return plan_id

    def copy(self, plan_id: int, name: str) -> int:
        return self.save(name, self.text(plan_id))

    def delete(self, plan_id: int) -> None:
        self.reset(plan_id)
        with self._database.connection() as connection:
            connection.execute("DELETE FROM reading_rows WHERE plan_id = ?", (plan_id,))
            connection.execute("DELETE FROM reading_plans WHERE plan_id = ?", (plan_id,))

    def reset(self, plan_id: int) -> None:
        """Clear one plan's records; readings also marked in another plan remain there."""
        with self._database.connection() as connection:
            connection.execute("DELETE FROM reading_marks WHERE plan_id = ?", (plan_id,))
            connection.execute("DELETE FROM reading_log WHERE plan_id = ?", (plan_id,))

    def seed_examples(self) -> None:
        """Add the example plans once; deleting them is permanent."""
        self._upgrade_dated_plans()
        if self._first_time("examples"):
            if _EXAMPLE.is_file():
                self.save("365일 1독 성경읽기표", _EXAMPLE.read_text("utf-8"))
            self.save("신약 90일", generate("신약", 90))
            self.save("시편,잠언 31일", generate("시편·잠언", 31))
        if self._first_time("examples-17weeks") and _WEEKS17.is_file():
            self.save("어? 성경이 읽어지네! 17주", _WEEKS17.read_text("utf-8"))

    def _first_time(self, key: str) -> bool:
        """True once per key, so that a deleted example does not come back."""
        with self._database.connection() as connection:
            return connection.execute("INSERT OR IGNORE INTO reading_meta VALUES (?, '1')", (key,)).rowcount == 1

    def _upgrade_dated_plans(self) -> None:
        """Plans used to be dated, with Sunday rows of their own: number the days and join those rows.

        A Sunday row goes into the day that follows it, column by column, and its records move along.
        """
        renamed = {"온누리 공동체 성경읽기표 1독": "365일 1독 성경읽기표", "신약 90일 (예제)": "신약 90일",
                   "시편·잠언 31일 (예제)": "시편,잠언 31일"}
        with self._database.connection() as connection:
            for plan in connection.execute("SELECT plan_id, name FROM reading_plans").fetchall():
                old = connection.execute(
                    "SELECT seq, line FROM reading_rows WHERE plan_id = ? ORDER BY seq", (plan["plan_id"],)
                ).fetchall()
                if not old or old[0]["line"].startswith("Day "):
                    continue
                days: list[list[str]] = []
                moved: dict[tuple, tuple] = {}
                waiting: list[tuple] = []  # rows without a date, for the next dated one
                for number, row in enumerate(old):
                    head, *cells = [field.strip() for field in row["line"].split("|")]
                    waiting.append((row["seq"], cells))
                    if not head[:1].isdigit() and number < len(old) - 1:
                        continue
                    joined: list[str] = []
                    sizes: list[int] = []
                    for seq, parts in waiting:
                        for column, text in enumerate(parts):
                            if column == len(joined):
                                joined.append("")
                                sizes.append(0)
                            for index in range(len(parse_row(text)[0].chapters)):
                                moved[(seq, column, index)] = (len(days), column, sizes[column] + index)
                            sizes[column] += len(parse_row(text)[0].chapters)
                            joined[column] = f"{joined[column]}, {text}" if joined[column] else text
                    days.append(joined)
                    waiting = []
                self._rewrite(connection, plan["plan_id"], days, moved)
                connection.execute("UPDATE reading_plans SET name = ? WHERE plan_id = ?",
                                   (renamed.get(plan["name"], plan["name"]), plan["plan_id"]))

    @staticmethod
    def _rewrite(connection, plan_id: int, days: list[list[str]], moved: dict) -> None:
        marks = connection.execute("SELECT seq, cell, idx, count FROM reading_marks WHERE plan_id = ?",
                                   (plan_id,)).fetchall()
        entries = connection.execute("SELECT id, seq, cell, idx FROM reading_log WHERE plan_id = ?",
                                     (plan_id,)).fetchall()
        connection.execute("DELETE FROM reading_rows WHERE plan_id = ?", (plan_id,))
        connection.execute("DELETE FROM reading_marks WHERE plan_id = ?", (plan_id,))
        for seq, cells in enumerate(days):
            connection.execute("INSERT INTO reading_rows (plan_id, seq, line) VALUES (?, ?, ?)",
                               (plan_id, seq, " | ".join((f"Day {seq + 1}", *cells))))
        for mark in marks:
            place = moved[(mark["seq"], mark["cell"], mark["idx"])]
            connection.execute("INSERT INTO reading_marks VALUES (?, ?, ?, ?, ?)", (plan_id, *place, mark["count"]))
        for entry in entries:
            place = moved[(entry["seq"], entry["cell"], entry["idx"])]
            connection.execute("UPDATE reading_log SET seq = ?, cell = ?, idx = ? WHERE id = ?", (*place, entry["id"]))

    # -- recording ---------------------------------------------------------
    def read_cell(self, plan_id: int, seq: int, cell: int, sync: bool = True) -> int:
        """Mark one cell as read once more; returns the number of chapters marked."""
        batch = uuid.uuid4().hex
        with self._database.connection() as connection:
            row = connection.execute(
                "SELECT line FROM reading_rows WHERE plan_id = ? AND seq = ?", (plan_id, seq)
            ).fetchone()
            chapters = parse_row(row["line"])[cell].chapters
            counts = [self._count(connection, plan_id, seq, cell, index) for index in range(len(chapters))]
            lowest = min(counts)
            if lowest >= MAX_COUNT:
                return 0
            # Chapters that are behind catch up first, so a half-read cell becomes whole.
            chosen = [index for index, count in enumerate(counts) if count == lowest]
            read: set[Chapter] = set()
            for index in chosen:
                self._mark(connection, batch, plan_id, seq, cell, index, chapters[index])
                read.add(chapters[index])
            if sync:
                read |= self._completed_chapters(connection, plan_id, read)
                for other in connection.execute("SELECT plan_id FROM reading_plans WHERE plan_id != ?",
                                                (plan_id,)).fetchall():
                    for chapter in read:
                        self._record_in(connection, batch, other["plan_id"], chapter)
        return len(chosen)

    def read_chapter(self, book_id: str, chapter: int) -> int:
        """A chapter read in the Bible view is marked in every plan that has it; returns how many."""
        batch = uuid.uuid4().hex
        whole = Chapter(book_id, chapter)
        with self._database.connection() as connection:
            marked = 0
            for plan in connection.execute("SELECT plan_id FROM reading_plans").fetchall():
                marked += self._record_in(connection, batch, plan["plan_id"], whole)
            if not marked:  # still part of the day's reading
                self._log(connection, batch, None, None, None, None, whole)
        return marked

    def set_cell(self, plan_id: int, seq: int, cell: int, count: int) -> None:
        """Correct one plan's record. Lowering it also removes the latest readings from the log."""
        count = max(0, min(count, MAX_COUNT))
        with self._database.connection() as connection:
            row = connection.execute(
                "SELECT line FROM reading_rows WHERE plan_id = ? AND seq = ?", (plan_id, seq)
            ).fetchone()
            for index in range(len(parse_row(row["line"])[cell].chapters)):
                extra = self._count(connection, plan_id, seq, cell, index) - count
                self._store(connection, plan_id, seq, cell, index, count)
                if extra > 0:
                    connection.execute(
                        "DELETE FROM reading_log WHERE id IN (SELECT id FROM reading_log WHERE plan_id = ? "
                        "AND seq = ? AND cell = ? AND idx = ? ORDER BY id DESC LIMIT ?)",
                        (plan_id, seq, cell, index, extra),
                    )

    def undo(self) -> bool:
        """Take back the most recent reading, in every plan it was marked in."""
        with self._database.connection() as connection:
            last = connection.execute("SELECT batch FROM reading_log ORDER BY id DESC LIMIT 1").fetchone()
            if last is None:
                return False
            for entry in connection.execute("SELECT plan_id, seq, cell, idx FROM reading_log WHERE batch = ?",
                                            (last["batch"],)).fetchall():
                if entry["plan_id"] is not None:
                    place = (entry["plan_id"], entry["seq"], entry["cell"], entry["idx"])
                    self._store(connection, *place, self._count(connection, *place) - 1)
            connection.execute("DELETE FROM reading_log WHERE batch = ?", (last["batch"],))
        return True

    # -- statistics --------------------------------------------------------
    def day_stats(self) -> list[DayStat]:
        with self._database.connection() as connection:
            found = connection.execute(
                "SELECT substr(read_at, 1, 10) AS day, COUNT(DISTINCT batch) AS times, "
                "COUNT(DISTINCT batch || ':' || book_id || ':' || chapter || ':' || part) AS chapters "
                "FROM reading_log GROUP BY day ORDER BY day DESC"
            ).fetchall()
        return [DayStat(row["day"], row["times"], row["chapters"]) for row in found]

    def progress(self, plan_id: int) -> Progress:
        counts = self.counts(plan_id)
        values = [counts.get((seq, cell_number, index), 0)
                  for seq, row in self.rows(plan_id)
                  for cell_number, cell in enumerate(row)
                  for index in range(len(cell.chapters))]
        return Progress(sum(value > 0 for value in values), len(values), min(values, default=0), sum(values))

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _count(connection, plan_id: int, seq: int, cell: int, index: int) -> int:
        row = connection.execute(
            "SELECT count FROM reading_marks WHERE plan_id = ? AND seq = ? AND cell = ? AND idx = ?",
            (plan_id, seq, cell, index),
        ).fetchone()
        return row["count"] if row else 0

    @staticmethod
    def _store(connection, plan_id: int, seq: int, cell: int, index: int, count: int) -> None:
        connection.execute("DELETE FROM reading_marks WHERE plan_id = ? AND seq = ? AND cell = ? AND idx = ?",
                           (plan_id, seq, cell, index))
        if count > 0:
            connection.execute("INSERT INTO reading_marks VALUES (?, ?, ?, ?, ?)", (plan_id, seq, cell, index, count))

    @staticmethod
    def _log(connection, batch, plan_id, seq, cell, index, chapter: Chapter) -> None:
        connection.execute(
            "INSERT INTO reading_log (batch, plan_id, seq, cell, idx, book_id, chapter, part, read_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (batch, plan_id, seq, cell, index, chapter.book_id, chapter.chapter, chapter.part,
             datetime.now().isoformat(timespec="seconds")),
        )

    def _mark(self, connection, batch, plan_id, seq, cell, index, chapter: Chapter) -> None:
        self._store(connection, plan_id, seq, cell, index, self._count(connection, plan_id, seq, cell, index) + 1)
        self._log(connection, batch, plan_id, seq, cell, index, chapter)

    def _places(self, connection, plan_id: int, book_id: str, chapter: int):
        for row in connection.execute("SELECT seq, line FROM reading_rows WHERE plan_id = ? ORDER BY seq",
                                      (plan_id,)).fetchall():
            for cell, index, found in _chapters_of(row["line"]):
                if (found.book_id, found.chapter) == (book_id, chapter):
                    yield row["seq"], cell, index, found

    def _record_in(self, connection, batch: str, plan_id: int, read: Chapter) -> int:
        """Mark one occurrence of ``read`` in a plan: the least read one, the earliest first.

        A whole chapter covers both halves; a half never marks a whole chapter.
        """
        by_part: dict[str, list[tuple]] = defaultdict(list)
        for seq, cell, index, found in self._places(connection, plan_id, read.book_id, read.chapter):
            if read.part and found.part != read.part:
                continue
            count = self._count(connection, plan_id, seq, cell, index)
            by_part[found.part].append((count, seq, cell, index, found))
        marked = 0
        for places in by_part.values():
            count, seq, cell, index, found = min(places, key=lambda place: place[:4])
            if count < MAX_COUNT:
                self._mark(connection, batch, plan_id, seq, cell, index, found)
                marked = 1
        return marked

    def _completed_chapters(self, connection, plan_id: int, read: set[Chapter]) -> set[Chapter]:
        """Whole chapters finished by reading the last of the pieces a plan divides them into."""
        whole = set()
        for chapter in (c for c in read if c.part):
            totals: dict[str, int] = defaultdict(int)  # times each piece has been read
            for seq, cell, index, found in self._places(connection, plan_id, chapter.book_id, chapter.chapter):
                if found.part:
                    totals[found.part] += self._count(connection, plan_id, seq, cell, index)
            if _covers(chapter, totals) and min(totals.values()) >= totals[chapter.part]:
                whole.add(Chapter(chapter.book_id, chapter.chapter))
        return whole


def _covers(chapter: Chapter, parts) -> bool:
    """Whether the pieces add up to the whole chapter."""
    if {"상", "하"} <= set(parts):
        return True
    verses: set[int] = set()
    for part in parts:
        if part not in ("상", "하"):
            first, _, last = part.partition("-")
            verses.update(range(int(first), int(last or first) + 1))
    return len(verses) == VERSES_PER_CHAPTER[chapter.book_id][chapter.chapter - 1]
