from mybible.application.qt import QTService
from mybible.storage.database import SQLiteDatabase
from mybible.storage.qt_repository import QTRepository
from mybible.ui.screens.qt_editor import QTEditorWidget
from mybible.domain.bible import BibleReference


def test_editor_saves_direct_markdown(qtbot, tmp_path):
    editor = QTEditorWidget(QTService(QTRepository(SQLiteDatabase(tmp_path / "db.sqlite3"), tmp_path / "qt")))
    qtbot.addWidget(editor)
    editor.title_input.setText("나의 QT")
    editor.markdown_input.setPlainText("# 원문")
    editor.save()
    assert editor.status.text().startswith("저장 완료 · ")
    assert "원문" in editor.preview.toPlainText()


def test_editor_displays_linked_bible_reference(qtbot, tmp_path):
    editor = QTEditorWidget(QTService(QTRepository(SQLiteDatabase(tmp_path / "db.sqlite3"), tmp_path / "qt")), (BibleReference("krv", "GEN", 1, 1),))
    qtbot.addWidget(editor)
    assert editor.reference_label.text() == "연결됨: GEN 1:1"
