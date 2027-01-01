import zipfile

import pytest

from mybible.errors import BibleImportValidationError
from mybible.storage.bible_import import _BOOKS, BibleArchiveInstaller
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.storage.video_repository import VideoRepository


def _archive(path, books):
    lines = [f"{number:02d}창 1:1 `빛이 있으라' 하셨다. " for number in books]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("korKLB1.txt", "\n".join(["01", *lines]).encode("cp949"))
    return path


def test_klb_installs_only_when_all_books_are_there(tmp_path) -> None:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    installer = BibleArchiveInstaller(database)
    with pytest.raises(BibleImportValidationError):
        installer.install_klb(_archive(tmp_path / "part.zip", range(1, 10)))
    assert installer.install_klb(_archive(tmp_path / "all.zip", range(1, len(_BOOKS) + 1))).verses == 66
    bible = SQLiteBibleRepository(database)
    assert [t.abbreviation for t in bible.list_translations()] == ["KLB"]
    assert bible.list_verses("KLB", "REV", 1)[0].text == "‘빛이 있으라’ 하셨다."


def test_klb_ships_a_video_for_every_chapter(tmp_path) -> None:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    videos = VideoRepository(database)
    videos.seed()
    klb = [video for (edition, _, _), video in videos.all().items() if edition == "klb"]
    assert len(klb) == 1189


def test_klb_footnotes_need_the_text_and_are_numbered_by_chapter(tmp_path) -> None:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    installer = BibleArchiveInstaller(database)
    notes = tmp_path / "notes.tsv"
    notes.write_text("REV\t1\t1\t3\t뒤\nREV\t1\t1\t0\t앞\n", encoding="utf-8")
    with pytest.raises(BibleImportValidationError):
        installer.install_klb_notes(notes)
    installer.install_klb(_archive(tmp_path / "all.zip", range(1, len(_BOOKS) + 1)))
    assert installer.install_klb_notes(notes) == 2
    verse = SQLiteBibleRepository(database).list_verses("KLB", "REV", 1)[0]
    assert [(note.marker, note.position, note.text) for note in verse.notes] == [("1", 0, "앞"), ("2", 3, "뒤")]
