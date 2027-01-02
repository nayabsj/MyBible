import sqlite3
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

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
    window.close_side(0)
    window.open_quick_qt()
    assert window.qt_panel.editor is editor
    assert editor.markdown_input.toPlainText() == "저장 전 입력"


def test_selection_links_saves_marks_and_reopens_a_qt(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    editor = window.qt_panel.editor
    window.reader.submit_query("창 1:2-3")
    assert editor.selection_label.text() == "선택 구절: 창세기 1:2-3"
    assert editor.reference_label.text() == "연결됨: 창세기 1:2-3"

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


def test_escape_leaves_the_wide_editor_then_closes_the_side_tab(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    editor = window.qt_panel.editor
    window.open_quick_qt()
    editor.markdown_input.setPlainText("초안")
    window.wide_button.setChecked(True)
    assert window.escape_shortcut.key().toString() == "Esc"
    window.escape_shortcut.activated.emit()  # a real key press needs an active desktop window
    assert not window.wide_button.isChecked() and window.side_tabs.count() == 1
    window.escape_shortcut.activated.emit()
    assert editor.isHidden() and window.side_tabs.count() == 1
    window.escape_shortcut.activated.emit()
    assert window.side_tabs.count() == 0
    window.open_quick_qt()
    assert editor.markdown_input.toPlainText() == "초안"


def test_menu_is_grouped_in_the_order_of_use(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    from PySide6.QtWidgets import QLabel

    assert not window.sidebar.findChildren(QLabel)  # groups have no headings
    assert list(window.place_menus) == ["읽기", "기록", "연구", "미디어·관리"]
    titles = [action.text() for action in window.menuBar().actions()]
    assert titles == ["읽기", "기록", "연구", "미디어·관리", "설정"]
    record = [action.text() for action in window.place_menus["기록"].actions() if action.text()]
    assert record == ["노트", "문서", "서재"] and window.new_note_shortcut.key().toString() == "Ctrl+N"
    window.sidebar.set_collapsed(True)
    window.theme_actions["dark"].trigger()
    assert window.theme == "dark"
    window.toggle_theme()  # the button in the left menu keeps the check mark in step
    assert window.theme_actions["light"].isChecked()


def test_side_panel_opens_narrower_than_the_text(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    window.resize(1440, 900)
    window.show()
    text, side = window.splitter.sizes()
    assert 360 <= side <= 420 < text


def test_note_editor_appears_only_when_wanted_and_keeps_a_closed_draft(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    panel, editor = window.qt_panel, window.qt_panel.editor
    window.open_quick_qt()
    assert editor.isHidden() and panel.resume_button.isHidden()

    window.new_qt()
    assert not editor.isHidden()
    editor.markdown_input.setPlainText("초안")
    editor.close_button.click()
    assert editor.isHidden() and not panel.resume_button.isHidden()

    panel.resume_button.click()
    assert not editor.isHidden() and editor.markdown_input.toPlainText() == "초안"
    assert editor.save()
    saved = editor.qt_id
    editor.close_button.click()
    assert panel.resume_button.isHidden()

    panel.list.list_widget.itemClicked.emit(panel.list.list_widget.item(0))
    assert not editor.isHidden() and editor.qt_id == saved


def test_menu_folds_from_its_own_button(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    window.show_page("dashboard")  # the button is there on every page
    folded = window.sidebar.collapsed
    window.sidebar.toggle_button.click()
    assert window.sidebar.collapsed is not folded
    assert not window.sidebar.toggle_button.isHidden()


def test_note_category_is_chosen_saved_and_filtered(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    panel = window.qt_panel
    editor, notes = panel.editor, panel.list
    panel.new_qt()
    assert editor.category_combo.currentData() == "qt"
    editor.category_combo.setCurrentIndex(editor.category_combo.findData("worship"))
    editor.title_input.setText("주일 말씀")
    editor.markdown_input.setPlainText("기록")
    assert editor.save()
    panel.new_qt()
    assert editor.category_combo.currentData() == "qt"
    panel.open_qt(editor.qt_id or notes.list_widget.item(0).data(256))
    notes.kind_combo.setCurrentIndex(notes.kind_combo.findData("worship"))
    assert notes.list_widget.count() == 1
    assert notes.list_widget.item(0).text().startswith("[예배] 주일 말씀")
    panel.open_qt(notes.list_widget.item(0).data(256))
    assert editor.category_combo.currentData() == "worship"
    notes.kind_combo.setCurrentIndex(notes.kind_combo.findData("qt"))
    assert notes.list_widget.count() == 0


def test_starting_opens_no_stray_windows(qtbot, tmp_path: Path) -> None:
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication, QWidget

    shown: list[str] = []

    class Spy(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                shown.append(type(obj).__name__)
            return False

    spy = Spy()
    QApplication.instance().installEventFilter(spy)
    try:
        _window(qtbot, tmp_path)
    finally:
        QApplication.instance().removeEventFilter(spy)
    assert not [name for name in shown if name != "MainWindow"], shown


def test_start_waits_while_the_database_is_read_only() -> None:
    from mybible.__main__ import _when_writable

    calls: list[int] = []

    def step() -> None:
        calls.append(1)
        if len(calls) < 3:
            raise sqlite3.OperationalError("attempt to write a readonly database")

    _when_writable(step, pause=0)
    assert len(calls) == 3
    calls.clear()
    with pytest.raises(sqlite3.OperationalError):
        _when_writable(step, attempts=2, pause=0)


def test_left_menu_lists_the_translations_in_the_family_order(qtbot) -> None:
    from mybible.ui.screens.sidebar import Sidebar

    ids = ["NIV", "KJV", "HDB", "NKSV", "EASY", "BARUN", "KLB", "kor-krv-user", "new"]
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    sidebar.set_translations([BibleTranslation(i, i, "ko", "new" if i == "new" else i, "x", "x") for i in ids], "KJV")
    shown = [sidebar._translations.itemAt(n).widget().text().split("  ", 1)[1] for n in range(sidebar._translations.count())]
    assert shown == ["개역개정", "현대인의 성경", "바른성경", "쉬운성경", "표준새번역", "현대어성경", "KJV", "NIV (1984)", "new"]
