from pathlib import Path

import pytest

from mybible.application.bible_reader import BibleReaderService
from mybible.domain.bible import BibleReference, BibleTranslation, BibleVerse
from mybible.errors import BibleImportValidationError
from mybible.storage import SQLiteDatabase
from mybible.storage.bible_import import _ENGLISH_NAMES, BibleArchiveInstaller
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.ui.components.verse_view import PARALLEL_ROLE, SPEAKING_ROLE
from mybible.ui.screens.bible_reader import BibleReaderWidget


def _kjv_file(tmp_path: Path) -> Path:
    lines = ["KJV", "title line", "Genesis 1:1\tIn the [beginning]", "Genesis 1:2\tsecond", "Genesis 1:3\tthird"]
    lines += [f"{name} 1:1\tword" for name in _ENGLISH_NAMES[1:]]
    path = tmp_path / "KJV.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _installed(tmp_path: Path) -> SQLiteBibleRepository:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    BibleArchiveInstaller(database).install_kjv(_kjv_file(tmp_path))
    repository = SQLiteBibleRepository(database)
    repository.upsert_translation(BibleTranslation("KRV", "한글", "ko", "KRV", "personal", "test"))
    repository.upsert_verse(BibleVerse(BibleReference("KRV", "GEN", 1, 1), "태초에"))
    repository.upsert_verse(BibleVerse(BibleReference("KRV", "GEN", 1, 2), "둘째"))
    return repository


def test_korean_stays_the_default_and_brackets_do_not_block_search(tmp_path: Path) -> None:
    repository = _installed(tmp_path)

    assert [t.translation_id for t in repository.list_translations()] == ["KRV", "KJV"]
    assert len(repository.search_verses("KJV", "in the Beginning", 10)) == 1


def test_incomplete_file_installs_nothing(tmp_path: Path) -> None:
    path = tmp_path / "part.txt"
    path.write_text("Genesis 1:1\tonly", encoding="utf-8")
    database = SQLiteDatabase(tmp_path / "db.sqlite3")

    with pytest.raises(BibleImportValidationError):
        BibleArchiveInstaller(database).install_kjv(path)
    database.migrate()
    assert not SQLiteBibleRepository(database).list_translations()


def test_comparison_keeps_every_verse_and_narration_follows_the_screen(qtbot, tmp_path: Path) -> None:
    reader = BibleReaderWidget(BibleReaderService(_installed(tmp_path)))
    qtbot.addWidget(reader)

    reader.parallel_button.setChecked(True)
    texts = [reader.verse_list.item(row).data(PARALLEL_ROLE) for row in range(reader.verse_list.count())]
    assert texts == [("KJV", "In the [beginning]"), ("KJV", "2 second 3 third")]

    reader.translation_combo.setCurrentIndex(1)
    spoken = reader.chapter_verses("GEN", 1)
    assert spoken[0].reference.translation_id == "KJV"
    reader.mark_speaking(spoken[1].reference)
    assert reader.verse_list.item(1).data(SPEAKING_ROLE)
    reader.verse_list.grab()  # both layouts paint without errors
    reader.resize(1200, 700)
    reader.verse_list.grab()


def test_english_search_works_from_the_korean_screen(qtbot, tmp_path: Path) -> None:
    repository = _installed(tmp_path)
    repository.upsert_verse(BibleVerse(BibleReference("KJV", "GEN", 2, 1), "the LORD’s [own]"))
    reader = BibleReaderWidget(BibleReaderService(repository))
    qtbot.addWidget(reader)

    reader.submit_query("lord's own")
    assert reader.translation_combo.currentData() == "KJV" and reader.verse_list.count() == 1

    reader.submit_query("태초")
    assert reader.translation_combo.currentData() == "KRV" and reader.verse_list.count() == 1

    for typed in ("Genesis 1:2", "gen. 1:2", "창 1:2"):
        reader.submit_query(typed)
        assert not reader.showing_results and reader.translation_combo.currentData() == "KRV"
        assert [ref.verse for ref in reader.selected_references()] == [2], typed



def test_third_translation_can_be_compared_and_has_its_own_videos(qtbot, tmp_path: Path) -> None:
    repository = _installed(tmp_path)
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    BibleArchiveInstaller(database).install_niv(_kjv_file(tmp_path))
    reader = BibleReaderWidget(BibleReaderService(repository))
    qtbot.addWidget(reader)

    reader.parallel_button.setChecked(True)
    reader.set_parallel_translation("NIV")
    assert reader.verse_list.item(0).data(PARALLEL_ROLE)[0] == "NIV" and reader.edition() == "ko"

    reader.translation_combo.setCurrentIndex(reader.translation_combo.findData("NIV"))
    assert reader.edition() == "niv"
    assert reader.parallel_combo.currentData() != "NIV"
    assert reader.verse_list.item(0).data(PARALLEL_ROLE)[0] == reader.parallel_combo.currentData()
