import pytest

from mybible.errors import BibleImportValidationError
from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase


def _file(path, count):
    lines = ["본문"] * count
    lines[0] = '"[천지 창조] ""`빛이 있으라\' 하셨다."""'
    lines[-1] = ""
    path.write_text("\n".join(lines) + "\n", encoding="cp949")
    return path


def test_hdb_numbers_lines_by_position(tmp_path) -> None:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    installer = BibleArchiveInstaller(database)
    with pytest.raises(BibleImportValidationError):
        installer.install_hdb(_file(tmp_path / "short.txt", 31101))
    assert installer.install_hdb(_file(tmp_path / "all.txt", 31102)).verses == 31102
    bible = SQLiteBibleRepository(database)
    assert bible.list_verses("HDB", "GEN", 1)[0].text == '<천지 창조> "‘빛이 있으라’ 하셨다."'
    assert len(bible.list_verses("HDB", "2CO", 13)) == 13
    assert len(bible.list_verses("HDB", "3JN", 1)) == 15
    assert bible.list_verses("HDB", "REV", 22)[-1].text == "(앞 절에 포함됨)"
