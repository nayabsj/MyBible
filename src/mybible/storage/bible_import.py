"""Private, user-initiated installation of Bible archives.

Archives are read in place: their text is never copied into the source tree or
sent to a network service.  Three regular notations are understood: merged
verses (``18-19``), a verse continued after a paragraph break (no verse number),
and the Psalter's book titles.  Anything else is reported, never guessed.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import zipfile
from dataclasses import dataclass
from pathlib import Path

from mybible.domain.bible import BibleTranslation
from mybible.errors import BibleImportValidationError
from mybible.storage.database import SQLiteDatabase
from mybible.storage.footnotes import separate_notes, separate_starred
from mybible.storage.versification import VERSES_PER_CHAPTER

_LINE = re.compile(r"^(?P<abbr>[가-힣]+)(?P<chapter>\d+):(?P<verse>\d+)(?:-(?P<end>\d+))?\s+(?P<text>.+)$")
_CONTINUATION = re.compile(r"^(?P<abbr>[가-힣]+)(?P<chapter>\d+):(?!\d)\s*(?P<text>.+)$")
_PSALM_BOOK = re.compile(r"^제[일이삼사오]권$")
# The source puts a continuation's first word ahead of its section heading.
_DISPLACED_WORD = re.compile(r"^(?P<word>[^<\s]+)\s+(?P<heading><[^<>]+>)\s*(?P<rest>.*)$")
# "01창 1:1 text": the two digits are the book's place in the canon.
_KLB_LINE = re.compile(r"^(?P<order>\d{2})[가-힣]+ (?P<chapter>\d+):(?P<verse>\d+)\s+(?P<text>.+)$")
_KLB_BOOK_HEADER = re.compile(r"^\d{2}$")
# "[heading] text"; the source has no verse references at all.
_BRACKET_HEADING = re.compile(r"\[([^\[\]<>]*)\]")
_FILENAME = re.compile(r"^(?P<testament>[12])-(?P<order>\d{2}).+\.txt$")
_BOOKS = (
    ("GEN", "창세기"), ("EXO", "출애굽기"), ("LEV", "레위기"), ("NUM", "민수기"), ("DEU", "신명기"),
    ("JOS", "여호수아"), ("JDG", "사사기"), ("RUT", "룻기"), ("1SA", "사무엘상"), ("2SA", "사무엘하"),
    ("1KI", "열왕기상"), ("2KI", "열왕기하"), ("1CH", "역대상"), ("2CH", "역대하"), ("EZR", "에스라"),
    ("NEH", "느헤미야"), ("EST", "에스더"), ("JOB", "욥기"), ("PSA", "시편"), ("PRO", "잠언"),
    ("ECC", "전도서"), ("SNG", "아가"), ("ISA", "이사야"), ("JER", "예레미야"), ("LAM", "예레미야애가"),
    ("EZK", "에스겔"), ("DAN", "다니엘"), ("HOS", "호세아"), ("JOL", "요엘"), ("AMO", "아모스"),
    ("OBA", "오바댜"), ("JON", "요나"), ("MIC", "미가"), ("NAM", "나훔"), ("HAB", "하박국"),
    ("ZEP", "스바냐"), ("HAG", "학개"), ("ZEC", "스가랴"), ("MAL", "말라기"), ("MAT", "마태복음"),
    ("MRK", "마가복음"), ("LUK", "누가복음"), ("JHN", "요한복음"), ("ACT", "사도행전"), ("ROM", "로마서"),
    ("1CO", "고린도전서"), ("2CO", "고린도후서"), ("GAL", "갈라디아서"), ("EPH", "에베소서"),
    ("PHP", "빌립보서"), ("COL", "골로새서"), ("1TH", "데살로니가전서"), ("2TH", "데살로니가후서"),
    ("1TI", "디모데전서"), ("2TI", "디모데후서"), ("TIT", "디도서"), ("PHM", "빌레몬서"),
    ("HEB", "히브리서"), ("JAS", "야고보서"), ("1PE", "베드로전서"), ("2PE", "베드로후서"),
    ("1JN", "요한일서"), ("2JN", "요한이서"), ("3JN", "요한삼서"), ("JUD", "유다서"), ("REV", "요한계시록"),
)


_ENGLISH_NAMES = (
    "Genesis,Exodus,Leviticus,Numbers,Deuteronomy,Joshua,Judges,Ruth,1 Samuel,2 Samuel,1 Kings,2 Kings,"
    "1 Chronicles,2 Chronicles,Ezra,Nehemiah,Esther,Job,Psalm,Proverbs,Ecclesiastes,Song of Solomon,Isaiah,"
    "Jeremiah,Lamentations,Ezekiel,Daniel,Hosea,Joel,Amos,Obadiah,Jonah,Micah,Nahum,Habakkuk,Zephaniah,"
    "Haggai,Zechariah,Malachi,Matthew,Mark,Luke,John,Acts,Romans,1 Corinthians,2 Corinthians,Galatians,"
    "Ephesians,Philippians,Colossians,1 Thessalonians,2 Thessalonians,1 Timothy,2 Timothy,Titus,Philemon,"
    "Hebrews,James,1 Peter,2 Peter,1 John,2 John,3 John,Jude,Revelation"
).split(",")
_ENGLISH_IDS = {name: book_id for name, (book_id, _) in zip(_ENGLISH_NAMES, _BOOKS)}
# "Genesis 1:1<tab>In the beginning ..."; square brackets mark words the translators supplied.
_TAB_LINE = re.compile(r"^(?P<book>.+?) (?P<chapter>\d+):(?P<verse>\d+)\t(?P<text>.+)$")

KJV = BibleTranslation(
    "KJV", "King James Version", "en", "KJV", "public-domain",
    "Pure Cambridge Edition text file (BibleProtector.com); Crown rights apply in the UK",
)
NIV = BibleTranslation(
    "NIV", "New International Ver. (1984)", "en", "NIV (1984)", "user-installed",
    "NIV 1984 © International Bible Society; user-provided file",
)
KLB = BibleTranslation(
    "KLB", "현대인의 성경", "ko", "KLB", "user-installed", "현대인의 성경 © 생명의말씀사; user-provided file",
)

HDB = BibleTranslation(
    "HDB", "현대어성경", "ko", "현대어", "user-installed", "현대어성경; user-provided file",
)

NKSV = BibleTranslation(
    "NKSV", "표준새번역", "ko", "새번역", "user-installed", "표준새번역 © 대한성서공회; user-provided file",
)

EASY = BibleTranslation("EASY", "쉬운성경", "ko", "쉬운", "user-installed", "쉬운성경; user-provided file")
BARUN = BibleTranslation("BARUN", "바른성경", "ko", "바른", "user-installed", "바른성경; user-provided file")


@dataclass(frozen=True, slots=True)
class BibleImportReport:
    archive_hash: str
    files: int
    verses: int
    errors: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.errors


class BibleArchiveInstaller:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    def inspect(self, archive_path: Path) -> tuple[BibleImportReport, list[tuple[str, int, int, int | None, str]]]:
        archive_path = Path(archive_path)
        with archive_path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        rows: list[tuple[str, int, int, int | None, str]] = []
        errors: list[str] = []
        with zipfile.ZipFile(archive_path) as archive:
            entries = [entry for entry in archive.infolist() if entry.filename.endswith(".txt")]
            for entry in entries:
                match = _FILENAME.match(Path(entry.filename).name)
                if not match:
                    errors.append(f"{entry.filename}: unsupported filename")
                    continue
                index = int(match["order"]) - 1 + (39 if match["testament"] == "2" else 0)
                if not 0 <= index < len(_BOOKS):
                    errors.append(f"{entry.filename}: invalid canonical order")
                    continue
                book_id, _ = _BOOKS[index]
                content = archive.read(entry).decode("cp949")
                book_start, pending = len(rows), ""
                for line_number, line in enumerate(content.splitlines(), start=1):
                    if not line.strip():
                        continue
                    verse = _LINE.match(line)
                    if verse is not None:
                        start = int(verse["verse"])
                        end = int(verse["end"]) if verse["end"] else None
                        if end is None or end > start:
                            rows.append((book_id, int(verse["chapter"]), start, end, pending + verse["text"]))
                            pending = ""
                            continue
                    elif continued := _CONTINUATION.match(line):
                        chapter, text = int(continued["chapter"]), continued["text"].strip()
                        if _PSALM_BOOK.match(text):
                            pending = f"<{text}> "
                            continue
                        if len(rows) > book_start and rows[-1][1] == chapter:
                            if displaced := _DISPLACED_WORD.match(text):
                                text = f"{displaced['heading']} {displaced['word']} {displaced['rest']}"
                            rows[-1] = (*rows[-1][:4], f"{rows[-1][4].rstrip()} {text}")
                            continue
                    errors.append(f"{entry.filename}:{line_number}: unsupported verse reference")
        return BibleImportReport(digest, len(entries), len(rows), tuple(errors)), rows

    def install(self, archive_path: Path, translation: BibleTranslation, *, confirm_rights: bool, allow_partial: bool = False) -> BibleImportReport:
        if not confirm_rights:
            raise PermissionError("Import requires explicit confirmation that the user may use this Bible text.")
        self._database.migrate()
        report, rows = self.inspect(archive_path)
        if report.errors and not allow_partial:
            raise BibleImportValidationError(f"Archive has {len(report.errors)} invalid rows; no data was installed.")
        self._store(translation, rows, report)
        return report

    def install_kjv(self, path: Path) -> BibleImportReport:
        """Install the public-domain KJV from a one-verse-per-line text file."""
        return self._install_lines(path, KJV)

    def install_niv(self, path: Path) -> BibleImportReport:
        """Install a personally supplied NIV in the same one-verse-per-line form.

        ``tools/niv_pdf_to_text.py`` makes such a file from a PDF.
        """
        return self._install_lines(path, NIV)

    def install_klb(self, archive_path: Path) -> BibleImportReport:
        """Install a personally supplied 현대인의 성경 ZIP of CP949 ``korKLB*.txt`` files."""
        archive_path = Path(archive_path)
        rows: list[tuple[str, int, int, int | None, str]] = []
        errors: list[str] = []
        seen: set[tuple[str, int, int]] = set()
        with zipfile.ZipFile(archive_path) as archive:
            names = sorted(name for name in archive.namelist() if name.endswith(".txt"))
            for name in names:
                for line_number, line in enumerate(archive.read(name).decode("cp949").splitlines(), start=1):
                    match = _KLB_LINE.match(line)
                    if match is None or not 1 <= int(match["order"]) <= len(_BOOKS):
                        if line.strip() and not _KLB_BOOK_HEADER.match(line.strip()):
                            errors.append(f"{name}:{line_number}: unsupported verse")
                        continue
                    key = (_BOOKS[int(match["order"]) - 1][0], int(match["chapter"]), int(match["verse"]))
                    if key in seen:
                        errors.append(f"{name}:{line_number}: duplicate verse")
                    seen.add(key)
                    # The file writes quotation marks as `like this'.
                    text = match["text"].strip().replace("`", "‘").replace("'", "’")
                    rows.append((*key, None, text))
        if errors or {row[0] for row in rows} != {book_id for book_id, _ in _BOOKS}:
            raise BibleImportValidationError("현대인의 성경 전권 압축 파일이 아닙니다. 아무것도 설치하지 않았습니다.")
        report = BibleImportReport(hashlib.sha256(archive_path.read_bytes()).hexdigest(), len(names), len(rows), ())
        self._database.migrate()
        self._store(KLB, rows, report)
        return report

    def install_hdb(self, path: Path) -> BibleImportReport:
        """Install a personally supplied 현대어성경: CP949, one verse per line, in canonical order."""
        keys, lines, digest = self._numbered_lines(path, HDB)
        rows = [(*key, None, _tidy(line)) for key, line in zip(keys, lines)]
        report = BibleImportReport(digest, 1, len(rows), ())
        self._database.migrate()
        self._store(HDB, rows, report)
        return report

    def install_nksv(self, path: Path) -> BibleImportReport:
        """Install a personally supplied 표준새번역 of the same layout, setting its footnotes aside."""
        keys, lines, digest = self._numbered_lines(path, NKSV)
        # Braces mark passages that old manuscripts lack; two of them are mistyped in the file.
        repairs = {("MRK", 12, 36): ("}", ")"), ("JHN", 5, 4): ("그것은", "{그것은")}
        lines = [line.replace(*repairs[key]) if key in repairs else line for key, line in zip(keys, lines)]
        rows, notes = [], []
        for key, (text, found) in zip(keys, separate_notes([_tidy(line) for line in lines])):
            rows.append((*key, None, text))
            notes += [(*key, number, note.position, note.marker, note.text) for number, note in enumerate(found)]
        report = BibleImportReport(digest, 1, len(rows), ())
        self._database.migrate()
        self._store(NKSV, rows, report, notes)
        return report

    def install_easy(self, path: Path) -> BibleImportReport:
        """Install a personally supplied 쉬운성경 of the same layout."""
        keys, lines, digest = self._numbered_lines(path, EASY)
        text = dict(zip(keys, lines))
        # Slips in the file: a heading left without brackets after (없음), and a stray letter.
        stray = text["MAT", 17, 21].removeprefix("(없음)").strip()
        if stray:
            text["MAT", 17, 21] = "(없음)"
            text["MAT", 17, 22] = f"[{stray}] {text['MAT', 17, 22]}"
        text["ACT", 4, 8] = text["ACT", 4, 8].removeprefix("s")
        rows = [(*key, None, _tidy(text[key])) for key in keys]
        report = BibleImportReport(digest, 1, len(rows), ())
        self._database.migrate()
        self._store(EASY, rows, report)
        return report

    def install_barun(self, path: Path) -> BibleImportReport:
        """Install a personally supplied 바른성경 of the same layout, setting its footnotes aside."""
        keys, lines, digest = self._numbered_lines(path, BARUN)
        rows, notes = [], []
        for key, line in zip(keys, lines):
            text, found = separate_starred(_barun_line(key, line))
            rows.append((*key, None, text))
            notes += [(*key, number, note.position, note.marker, note.text) for number, note in enumerate(found)]
        report = BibleImportReport(digest, 1, len(rows), ())
        self._database.migrate()
        self._store(BARUN, rows, report, notes)
        return report

    def install_klb_notes(self, path: Path) -> int:
        """Add the footnotes ``tools/klb_pdf_notes.py`` placed in the installed 현대인의 성경.

        Each line is ``book, chapter, verse, position, note`` separated by tabs. Installing
        the text again removes them, since the positions belong to one text.
        """
        entries = []
        try:
            for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
                book, chapter, verse, position, note = line.split("\t")
                entries.append(((book, int(chapter), int(verse)), int(position), note))
        except ValueError as error:
            raise BibleImportValidationError("각주 파일의 형식이 아닙니다. 아무것도 설치하지 않았습니다.") from error
        self._database.migrate()
        with self._database.connection() as connection:
            lengths = {
                (row["book_id"], row["chapter"], row["verse"]): len(row["text"])
                for row in connection.execute(
                    "SELECT book_id, chapter, verse, text FROM bible_verses WHERE translation_id = ?", (KLB.translation_id,)
                )
            }
            if not entries or any(position > lengths.get(key, -1) for key, position, _ in entries):
                raise BibleImportValidationError(
                    "각주의 위치가 설치된 현대인의 성경과 맞지 않습니다. 본문을 먼저 설치하세요. 아무것도 설치하지 않았습니다."
                )
            # Notes are numbered through each chapter; those of a verse follow their places in it.
            order = {book_id: index for index, (book_id, _) in enumerate(_BOOKS)}
            entries.sort(key=lambda entry: (order[entry[0][0]], entry[0][1], entry[0][2], entry[1]))
            rows, marks, numbers = [], {}, {}
            for key, position, note in entries:
                marks[key[:2]] = marks.get(key[:2], 0) + 1
                numbers[key] = numbers.get(key, -1) + 1
                rows.append((KLB.translation_id, *key, numbers[key], position, str(marks[key[:2]]), note))
            connection.execute("DELETE FROM verse_notes WHERE translation_id = ?", (KLB.translation_id,))
            connection.executemany(
                "INSERT INTO verse_notes (translation_id, book_id, chapter, verse, number, position, marker, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def _numbered_lines(self, path: Path, translation: BibleTranslation):
        """Verse keys and lines of a file that has no references, refusing any other line count."""
        content = Path(path).read_bytes()
        lines = content.decode("cp949").splitlines()
        keys = [
            (book_id, chapter, verse)
            for book_id, _ in _BOOKS
            for chapter, count in enumerate(VERSES_PER_CHAPTER[book_id], start=1)
            for verse in range(1, count + 1)
        ]
        # Lines are numbered by position alone, so one line too many or too few would shift the text.
        if len(lines) != len(keys):
            raise BibleImportValidationError(
                f"{translation.name} 전권 파일은 {len(keys):,}줄이어야 하는데 {len(lines):,}줄입니다. 아무것도 설치하지 않았습니다."
            )
        return keys, lines, hashlib.sha256(content).hexdigest()

    def _install_lines(self, path: Path, translation: BibleTranslation) -> BibleImportReport:
        content = Path(path).read_bytes()
        rows: list[tuple[str, int, int, int | None, str]] = []
        errors: list[str] = []
        seen: set[tuple[str, int, int]] = set()
        for line_number, line in enumerate(content.decode("utf-8-sig").splitlines(), start=1):
            match = _TAB_LINE.match(line)
            book_id = _ENGLISH_IDS.get(match["book"]) if match else None
            if book_id is None:
                if line.strip() and (rows or match):  # a title may precede the first verse
                    errors.append(f"line {line_number}: unsupported verse")
                continue
            key = (book_id, int(match["chapter"]), int(match["verse"]))
            if key in seen:
                errors.append(f"line {line_number}: duplicate verse")
            seen.add(key)
            rows.append((*key, None, match["text"].strip()))
        report = BibleImportReport(hashlib.sha256(content).hexdigest(), 1, len(rows), tuple(errors))
        if errors or {row[0] for row in rows} != set(_ENGLISH_IDS.values()):
            raise BibleImportValidationError(f"{translation.abbreviation} 전권 텍스트 파일이 아닙니다. 아무것도 설치하지 않았습니다.")
        self._database.migrate()
        self._store(translation, rows, report)
        return report

    def _store(self, translation: BibleTranslation, rows, report: BibleImportReport, notes=()) -> None:
        with self._database.connection() as connection:
            self._upsert_books(connection)
            connection.execute("DELETE FROM bible_verses WHERE translation_id = ?", (translation.translation_id,))
            connection.execute("DELETE FROM verse_notes WHERE translation_id = ?", (translation.translation_id,))
            connection.execute(
                """INSERT INTO bible_translations (translation_id, name, language_code, abbreviation, license_status, source_info, source_hash, is_complete)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(translation_id) DO UPDATE SET name=excluded.name, language_code=excluded.language_code,
                abbreviation=excluded.abbreviation, license_status=excluded.license_status, source_info=excluded.source_info,
                source_hash=excluded.source_hash, is_complete=excluded.is_complete""",
                (translation.translation_id, translation.name, translation.language_code, translation.abbreviation,
                 translation.license_status, translation.source_info, report.archive_hash, int(report.complete)),
            )
            connection.executemany(
                "INSERT INTO bible_verses (translation_id, book_id, chapter, verse, verse_end, text) VALUES (?, ?, ?, ?, ?, ?)",
                [(translation.translation_id, *row) for row in rows],
            )
            connection.executemany(
                "INSERT INTO verse_notes (translation_id, book_id, chapter, verse, number, position, marker, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(translation.translation_id, *note) for note in notes],
            )

    @staticmethod
    def _upsert_books(connection: sqlite3.Connection) -> None:
        connection.executemany(
            """INSERT INTO bible_books (book_id, canonical_order, name_ko, testament) VALUES (?, ?, ?, ?)
            ON CONFLICT(book_id) DO UPDATE SET canonical_order=excluded.canonical_order, name_ko=excluded.name_ko, testament=excluded.testament""",
            [(book_id, index, name, "old" if index <= 39 else "new") for index, (book_id, name) in enumerate(_BOOKS, start=1)],
        )


def _tidy(line: str) -> str:
    text = line.strip()
    if len(text) > 1 and text.startswith('"') and text.endswith('"') and '""' in text:  # quoted as in a CSV field
        text = text[1:-1].replace('""', '"').strip()
    text = _BRACKET_HEADING.sub(r"<\1>", text).replace("`", "‘").replace("'", "’")
    return text.replace("{", "[").replace("}", "]") or "(앞 절에 포함됨)"


def _barun_line(key: tuple[str, int, int], line: str) -> str:
    """Brackets here mark doubtful passages and stay; only the Psalter's titles become headings."""
    text = line.strip().replace("〔", "[").replace("〕", "]")
    if key[0] == "PSA" and key[2] == 1:
        if key[1] == 89 and not text.startswith("["):
            text = "[" + text
        text = re.sub(r"^\{([^{}]*)\}\s*", r"<\1> ", text)
        text = re.sub(r"^((?:<[^<>]*> )?)\[([^\[\]]*)\]", r"\1<\2>", text)
    return text or "(앞 절에 포함됨)"
