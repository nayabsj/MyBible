from pathlib import Path

from mybible.application.bible_reader import BibleReaderService
from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.ui.screens.bible_reader import BibleReaderWidget


def test_reader_displays_and_selects_a_verse(qtbot, tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    database.migrate()
    repository = SQLiteBibleRepository(database)
    repository.upsert_translation(BibleTranslation("sample", "검증용 번역", "ko", "TEST", "test-only", "No distributable text"))
    repository.upsert_book(BibleBook("GEN", 1, "창세기", "old"))
    repository.upsert_verse(BibleVerse(BibleReference("sample", "GEN", 1, 1), "검증용 본문"))
    widget = BibleReaderWidget(BibleReaderService(repository))
    qtbot.addWidget(widget)

    assert widget.verse_list.count() == 1
    assert "검증용 본문" in widget.verse_list.item(0).text()
    with qtbot.waitSignal(widget.verse_selected) as signal:
        widget.verse_list.setCurrentRow(0)
    assert signal.args == [BibleReference("sample", "GEN", 1, 1)]
