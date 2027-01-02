from pathlib import Path

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtWidgets import QPushButton

from mybible.application.bible_reader import BibleReaderService
from mybible.application.qt import QTService
from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse, VerseNote
from mybible.storage.backup import BackupService
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.storage.hymn_repository import HymnRepository
from mybible.storage.qt_repository import QTRepository
from mybible.storage.study_repository import Highlight, StudyRepository
from mybible.ui.components.verse_view import BOOKMARK_ROLE, HIGHLIGHT_ROLE, plain_text
from mybible.ui.screens.main_window import MainWindow


def _window(qtbot, tmp_path: Path, settings: QSettings | None = None) -> MainWindow:
    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    bible = SQLiteBibleRepository(database)
    for translation_id, name in (("a", "가번역"), ("b", "나번역")):
        bible.upsert_translation(BibleTranslation(translation_id, name, "ko", name[:2], "test-only", "none"))
    bible.upsert_book(BibleBook("GEN", 1, "창세기", "old"))
    bible.upsert_book(BibleBook("PSA", 19, "시편", "old"))
    for translation_id in ("a", "b"):
        for chapter in (1, 2):
            for verse in (1, 2, 3):
                bible.upsert_verse(BibleVerse(BibleReference(translation_id, "GEN", chapter, verse), f"<제목> 본문 {chapter} {verse} 말씀"))
        bible.upsert_verse(BibleVerse(BibleReference(translation_id, "PSA", 23, 1), "여호와는 나의 목자"))
    notes = QTRepository(database, tmp_path / "qt")
    window = MainWindow(
        BibleReaderService(bible), qt_service=QTService(notes), qt_repository=notes, settings=settings,
        study=StudyRepository(database), documents=tmp_path / "documents",
    )
    qtbot.addWidget(window)
    window.qt_panel.editor.ask_unsaved = lambda: "discard"
    return window


def test_highlights_and_bookmarks_are_kept_and_listed(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    reader = window.reader
    reader.go_to("GEN", 1, 2)
    reader.highlight("yellow")
    assert reader.verse_list.item(1).data(HIGHLIGHT_ROLE) == [(0, 0, "yellow")]
    reader.go_to("GEN", 1, 3)
    reader.toggle_bookmark()
    assert reader.verse_list.item(2).data(BOOKMARK_ROLE)
    assert window.qt_panel.list.list_widget.count() == 1
    assert "본문 1 2" in window.qt_panel.list.list_widget.item(0).text()

    reader.go_to("GEN", 2)
    reader.go_to("GEN", 1, 2)
    assert reader.verse_list.item(1).data(HIGHLIGHT_ROLE)
    reader.highlight(None)
    assert not reader.verse_list.item(1).data(HIGHLIGHT_ROLE)
    assert window.qt_panel.list.list_widget.count() == 0


def test_dragging_inside_a_verse_paints_only_those_words(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    window.resize(1440, 900)
    window.show()
    view = window.reader.verse_list
    rect = view.visualItemRect(view.item(0))
    # Walk the item until the pointer is over the body text.
    start = next(
        QPoint(x, y) for y in range(rect.top(), rect.bottom()) for x in range(rect.left() + 60, rect.left() + 130)
        if (hit := view._offset(QPoint(x, y), exact=True)) and hit[1] == 0
    )
    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
    end = start + QPoint(45, 0)
    qtbot.mouseMove(view.viewport(), end)
    view.mouseMoveEvent(_move(end))
    qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=end)
    row, first, last = view.selected_text()
    assert (row, first) == (0, 0) and last > 1
    window.reader.highlight("green")
    mark = window._study.all_highlights()[0]
    assert (mark.start, mark.end) == (first, last)
    assert mark.text == plain_text(view.item(0).data(0x0100))[first:last]


def _move(point: QPoint):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    return QMouseEvent(QEvent.Type.MouseMove, QPointF(point), QPointF(point), Qt.MouseButton.NoButton,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


def test_plain_text_skips_headings_notes_and_kjv_brackets() -> None:
    verse = BibleVerse(BibleReference("KJV", "GEN", 1, 1), "<H> the [was] so", (VerseNote(5, "a", "n"),))
    assert plain_text(verse) == "the was so"


def test_a_partial_mark_replaces_the_ones_it_overlaps(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    study = StudyRepository(database)
    study.add_highlight(Highlight("GEN", 1, 1, "a", 0, 4, "yellow", "앞"))
    study.add_highlight(Highlight("GEN", 1, 1, "a", 6, 8, "blue", "뒤"))
    study.add_highlight(Highlight("GEN", 1, 1, "a", 2, 5, "pink", "겹"))
    assert [(m.start, m.color) for m in study.highlights("GEN", 1, "a")] == [(2, "pink"), (6, "blue")]
    assert study.highlights("GEN", 1, "b") == []


def test_tabs_keep_their_own_place_and_survive_a_restart(qtbot, tmp_path: Path) -> None:
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = _window(qtbot, tmp_path, settings)
    window.reader.go_to("GEN", 2)
    window.workspace.new_tab()
    window.choose_translation("b")
    window.reader.go_to("PSA", 23)
    window.workspace.tabs.setCurrentIndex(0)
    assert (window.reader.book_id, window.reader.translation_combo.currentData()) == ("GEN", "a")
    window.close()

    again = _window(qtbot, tmp_path, settings)
    assert again.workspace.tabs.count() == 2
    again.workspace.tabs.setCurrentIndex(1)
    assert (again.reader.book_id, again.reader.translation_combo.currentData()) == ("PSA", "b")
    again.workspace.close_tab(1)
    assert again.workspace.tabs.count() == 1


def test_split_view_follows_and_history_goes_back(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    window.workspace.set_split(True)
    second = window.workspace.second
    assert second.translation_combo.currentData() == "b"
    window.reader.go_to("GEN", 2)
    assert (second.book_id, second.chapter) == ("GEN", 2)
    window.step_history(-1)
    assert window.reader.chapter == 1
    window.step_history(1)
    assert window.reader.chapter == 2


def test_pages_open_places_and_documents_are_backed_up(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    window.choose_menu("psalms")
    psalms = window.pages["psalms"]
    assert window.center.currentWidget() is psalms and psalms.psalms.count() == 150
    psalms.author_combo.setCurrentText("모세")
    assert psalms.psalms.count() == 1
    psalms.author_combo.setCurrentIndex(0)
    psalms.psalms.itemClicked.emit(psalms.psalms.item(22))
    assert (window.reader.book_id, window.reader.chapter) == ("PSA", 23)
    for key in window.pages:
        window.choose_menu(key)
    units = window.pages["units"]
    units.unit_combo.setCurrentText("규빗")
    units.amount.setText("300")
    assert units.target_combo.currentText() == "m (미터)" and units.result.text() == "136.8"
    assert units.table.item(0, 1).text() == "0.456"
    units.swap()
    assert units.unit_combo.currentText() == "m (미터)" and units.result.text() == "300"
    units.kind_combo.setCurrentText("무게")
    assert units.card_title.text() == "무게 변환" and units.unit_combo.currentText() == "세겔"

    note = tmp_path / "설교.txt"
    note.write_text("노트", encoding="utf-8")
    documents = window.pages["documents"]
    documents.add_file(note)
    documents.add_file(note)
    assert documents.files.count() == 2

    database = SQLiteDatabase(tmp_path / "user.db")
    service = BackupService(database, tmp_path / "qt", tmp_path / "backups", tmp_path / "documents")
    archive = service.auto_backup().path  # documents alone are worth keeping
    for path in (tmp_path / "documents").iterdir():
        path.unlink()
    service.restore(archive)
    assert (tmp_path / "documents" / "설교.txt").read_text(encoding="utf-8") == "노트"


def test_memo_mark_opens_the_linked_note_and_editor_formats(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    editor = window.qt_panel.editor
    window.reader.go_to("GEN", 1, 2)
    editor.markdown_input.setPlainText("메모")
    assert editor.save()
    saved = editor.qt_id
    window.new_qt()
    window.reader.verse_list.memo_clicked.emit(BibleReference("a", "GEN", 1, 2))
    assert editor.qt_id == saved

    window.new_qt()
    editor.markdown_input.setPlainText("하나\n둘")
    editor.markdown_input.selectAll()
    editor.prefix_lines("- ")
    assert editor.markdown_input.toPlainText() == "- 하나\n- 둘"
    editor.markdown_input.selectAll()
    editor.wrap_selection("**")
    assert editor.markdown_input.toPlainText() == "**- 하나\n- 둘**"


def test_memo_and_hymn_are_separate_closable_tabs(qtbot, tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    notes = QTRepository(database, tmp_path / "qt")
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)

    def build() -> MainWindow:
        window = MainWindow(
            BibleReaderService(SQLiteBibleRepository(database)), qt_service=QTService(notes), qt_repository=notes,
            settings=settings, hymns=HymnRepository(database),
        )
        qtbot.addWidget(window)
        window.qt_panel.editor.ask_unsaved = lambda: "discard"
        return window

    window = build()
    assert window.open_sides() == ["노트"]
    window.choose_menu("hymns")
    assert window.open_sides() == ["노트", "찬송"] and window.side_tabs.currentWidget() is window.hymn_page
    assert window.hymn_panel.screen.parentWidget() is window.hymn_page

    window.qt_panel.editor.markdown_input.setPlainText("초안")
    window.close_side(0)
    assert window.open_sides() == ["찬송"]
    window.choose_menu("memo")
    assert window.open_sides() == ["노트", "찬송"]
    assert window.qt_panel.editor.markdown_input.toPlainText() == "초안"

    window.close_side(1)
    window.close_side(0)
    assert window.side_column.isHidden()
    window.close()
    again = build()
    assert again.open_sides() == []
    again.choose_menu("memo")
    assert again.open_sides() == ["노트"] and not again.side_column.isHidden()


def test_bookmarks_are_removed_from_their_page(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    for verse in (1, 2):
        window.reader.go_to("GEN", 1, verse)
        window.reader.toggle_bookmark()
        window.reader.verse_list.clearSelection()
    window.choose_menu("bookmarks")
    page = window.pages["bookmarks"]
    row = page.places.itemWidget(page.places.item(0))
    row.findChild(QPushButton).click()
    assert page.places.count() == 1
    page.places.setCurrentRow(0)
    page.remove_current()
    assert page.places.count() == 0
    assert not any(window.reader.verse_list.item(i).data(BOOKMARK_ROLE) for i in range(3))


def test_selection_stays_after_painting_so_the_colour_can_be_changed(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    reader = window.reader
    reader.go_to("GEN", 1, 2)
    for color in ("yellow", "pink"):
        reader.highlight(color)
        assert [reference.verse for reference in reader.selected_references()] == [2]
    assert reader.verse_list.item(1).data(HIGHLIGHT_ROLE)[-1] == (0, 0, "pink")
    reader.highlight(None)
    assert not reader.verse_list.item(1).data(HIGHLIGHT_ROLE)
    assert reader.selected_references()

    reader.verse_list.text_selection = (1, 0, 2)
    reader.highlight("green")
    assert reader.verse_list.selected_text() == (1, 0, 2)
    reader.deselect_shortcut.activated.emit()
    assert reader.verse_list.selected_text() is None
    assert not reader.selected_references()
