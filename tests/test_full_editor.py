from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

from mybible.application.qt import QTService
from mybible.storage.database import SQLiteDatabase
from mybible.storage.qt_repository import QTRepository
from mybible.ui.screens.markdown_web_editor import is_supported, repair_tables
from mybible.ui.screens.qt_editor import QTEditorWidget


class FakeRich(QWidget):
    edited, save_requested = Signal(str, bool), Signal()
    failed, rejected = Signal(), Signal()

    def set_markdown(self, markdown, dark):
        self.loaded = markdown

    def set_theme(self, dark):
        pass


def _editor(qtbot, tmp_path) -> QTEditorWidget:
    editor = QTEditorWidget(QTService(QTRepository(SQLiteDatabase(tmp_path / "db.sqlite3"), tmp_path / "qt")), compact=True)
    editor.rich_factory = FakeRich
    qtbot.addWidget(editor)
    editor.show()
    return editor


def test_saved_qt_is_shown_formatted_until_edited(qtbot, tmp_path):
    editor = _editor(qtbot, tmp_path)
    editor.markdown_input.setPlainText("**묵상**")
    assert editor.save()
    assert editor.preview.isVisible() and not editor.markdown_input.isVisible()
    editor.start_editing()
    assert editor.markdown_input.isVisible()


def test_rich_editor_keeps_the_source_until_something_changes(qtbot, tmp_path):
    editor = _editor(qtbot, tmp_path)
    editor.markdown_input.setPlainText("- 하나")
    assert editor.save()
    editor.set_compact(False)
    editor.rich.edited.emit("* 하나", True)  # the editor's own spelling of the same text
    assert editor.markdown_input.toPlainText() == "- 하나" and not editor.is_dirty
    editor.rich.edited.emit("* 하나\n* 둘", False)
    assert editor.markdown_input.toPlainText() == "* 하나\n* 둘" and editor.is_dirty
    editor.set_compact(True)  # the unsaved draft stays editable
    assert editor.markdown_input.isVisible()


def test_unsupported_markup_is_edited_as_source(qtbot, tmp_path):
    editor = _editor(qtbot, tmp_path)
    editor.markdown_input.setPlainText("앞 <!-- 메모 -->")
    editor.set_compact(False)
    assert editor.markdown_input.isVisible() and not editor.rich.isVisible()
    assert is_supported("> 인용 <https://example.com> a < b")
    assert not is_supported("<u>밑줄</u>") and not is_supported("---\ntitle: a\n---\n")


def test_table_without_header_cells_keeps_its_columns():
    broken = "|\n|\n| a | b |\n| c | d |\n"
    assert repair_tables(broken) == "|  |  |\n| --- | --- |\n| a | b |\n| c | d |\n"
    assert repair_tables(repair_tables(broken)) == repair_tables(broken)


def test_line_break_in_a_table_cell_stays_editable():
    assert is_supported("| a<br>b |\n| --- |\n| c |\n")
    assert not is_supported("a<br>b") and not is_supported("| <u>a</u> |\n| --- |\n")
