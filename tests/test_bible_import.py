from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from mybible.domain.bible import BibleTranslation
from mybible.errors import BibleImportValidationError
from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase


def _archive(path: Path, content: str) -> Path:
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("1-01창세기.txt", content.encode("cp949"))
    return path


def _translation() -> BibleTranslation:
    return BibleTranslation("krv-local", "성경전서 개역개정판", "ko", "KRV", "user-installed", "User-provided local archive")


def test_installer_rejects_malformed_archive_without_partial_option(tmp_path: Path) -> None:
    installer = BibleArchiveInstaller(SQLiteDatabase(tmp_path / "mybible.sqlite3"))
    archive = _archive(tmp_path / "bible.zip", "창1:1 정상 절\n형식이 다른 줄")

    with pytest.raises(BibleImportValidationError):
        installer.install(archive, _translation(), confirm_rights=True)


def test_installer_imports_user_archive_only_after_rights_confirmation(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    installer = BibleArchiveInstaller(database)
    archive = _archive(tmp_path / "bible.zip", "창1:1 첫 절\n창1:2 둘째 절")

    report = installer.install(archive, _translation(), confirm_rights=True)

    assert report.complete
    with database.connection() as connection:
        stored = connection.execute("SELECT COUNT(*) FROM bible_verses WHERE translation_id = 'krv-local'").fetchone()[0]
        status = connection.execute("SELECT is_complete FROM bible_translations WHERE translation_id = 'krv-local'").fetchone()[0]
    assert stored == 2
    assert status == 1


def test_installer_reads_merged_continued_and_book_title_lines(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    installer = BibleArchiveInstaller(database)
    archive = _archive(tmp_path / "bible.zip", "창1:제일권\n창1:1 첫 절\n창1:이어 <소제목> 지는 말\n창1:2-3 묶은 절")

    report = installer.install(archive, _translation(), confirm_rights=True)

    assert report.complete
    verses = SQLiteBibleRepository(database).list_verses("krv-local", "GEN", 1)
    assert [(v.reference.verse_label, v.text) for v in verses] == [
        ("1", "<제일권> 첫 절 <소제목> 이어 지는 말"),
        ("2-3", "묶은 절"),
    ]
