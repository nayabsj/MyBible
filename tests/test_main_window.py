from pathlib import Path

from mybible.application.bible_reader import BibleReaderService
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.ui.screens.main_window import MainWindow
from mybible.application.qt import QTService
from mybible.storage.qt_repository import QTRepository
from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse
from mybible.ui.components.verse_view import LINKED_ROLE


def test_main_window_has_resizable_reader_shell(qtbot, tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    database.migrate()
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)))
    qtbot.addWidget(window)

    assert window.windowTitle() == "MyBible"
    assert window.minimumWidth() == 960
    assert window.centralWidget() is not None


def _window(qtbot, tmp_path: Path) -> MainWindow:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    database.migrate()
    bible = SQLiteBibleRepository(database)
    bible.upsert_translation(BibleTranslation("sample", "검증용 번역", "ko", "TEST", "test-only", "none"))
    bible.upsert_book(BibleBook("GEN", 1, "창세기", "old"))
    for verse in (1, 2, 3):
        bible.upsert_verse(BibleVerse(BibleReference("sample", "GEN", 1, verse), f"검증용 본문 {verse}"))
    repository = QTRepository(database, tmp_path / "qt")
    window = MainWindow(BibleReaderService(bible), qt_service=QTService(repository), qt_repository=repository)
    qtbot.addWidget(window)
    window.qt_panel.editor.ask_unsaved = lambda: "discard"
    return window


def test_unsaved_input_survives_switching_editor_layouts(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    editor = window.qt_panel.editor
    window.open_quick_qt()
    editor.markdown_input.setPlainText("저장 전 입력")
    window.open_full_editor()
    window.side_button.setChecked(False)
    window.open_quick_qt()
    assert window.qt_panel.editor is editor
    assert editor.markdown_input.toPlainText() == "저장 전 입력"


def test_selection_links_saves_marks_and_reopens_a_qt(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    editor = window.qt_panel.editor
    window.reader.submit_query("창 1:2-3")
    assert editor.reference_label.text() == "창세기 1:2-3"

    editor.title_input.setText("첫 QT")
    editor.markdown_input.setPlainText("첫 묵상")
    assert editor.save()
    first_id = editor.qt_id
    assert window.reader.verse_list.item(1).data(LINKED_ROLE)
    assert not window.reader.verse_list.item(0).data(LINKED_ROLE)

    window.new_qt()
    editor.markdown_input.setPlainText("둘째 묵상")
    assert editor.save()
    assert editor.qt_id != first_id

    window.qt_panel.open_qt(first_id)
    assert editor.markdown_input.toPlainText() == "첫 묵상"
    assert editor.references == (BibleReference("sample", "GEN", 1, 2, 3),)


def test_cancelling_keeps_the_unsaved_draft(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    editor = window.qt_panel.editor
    editor.markdown_input.setPlainText("초안")
    editor.ask_unsaved = lambda: "cancel"
    window.new_qt()
    assert not window.close()
    assert editor.markdown_input.toPlainText() == "초안"
    editor.ask_unsaved = lambda: "discard"


def test_reader_searches_text_and_opens_a_result(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    window.reader.submit_query("본문 2")
    assert window.reader.verse_list.count() == 1
    window.reader.verse_list.itemClicked.emit(window.reader.verse_list.item(0))
    assert window.reader.verse_list.count() == 3
    assert window.reader.selected_references() == (BibleReference("sample", "GEN", 1, 2),)
