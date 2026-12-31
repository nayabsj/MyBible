import zipfile

import pytest

from mybible.errors import BibleImportValidationError
from mybible.storage.bible_import import _BOOKS, BibleArchiveInstaller
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase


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
