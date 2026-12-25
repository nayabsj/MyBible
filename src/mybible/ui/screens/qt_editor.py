"""Direct Markdown QT editors; preview never writes back to the source."""

from __future__ import annotations

import sqlite3
from typing import Callable

import markdown
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSplitter,
    QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)

from mybible.application.qt import QTService
from mybible.domain.bible import BibleReference, BibleVerse, split_headings
from mybible.domain.qt import QTDocument
from mybible.errors import MyBibleError, QTSourceChangedError
from mybible.ui.screens.bible_reader import ghost_button

_SAVE_ERRORS = (OSError, UnicodeError, sqlite3.Error, MyBibleError)


def _plain_reference(reference: BibleReference) -> str:
    end = f"-{reference.end_verse}" if reference.end_verse else ""
    return f"{reference.book_id} {reference.chapter}:{reference.verse}{end}"


def _normalized(text: str) -> str:
    """Line endings as QTextEdit reports them."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


class QTEditorWidget(QWidget):
    saved = Signal(str)  # qt_id
    reference_activated = Signal(BibleReference)

    def __init__(
        self,
        service: QTService,
        references: tuple[BibleReference, ...] = (),
        compact: bool = False,
        parent: QWidget | None = None,
        *,
        format_reference: Callable[[BibleReference], str] = _plain_reference,
        verse_texts: Callable[[BibleReference], list[BibleVerse]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._format_reference = format_reference
        self._verse_texts = verse_texts
        self._selection: tuple[BibleReference, ...] = tuple(references)
        self.references: tuple[BibleReference, ...] = tuple(references)
        self.qt_id: str | None = None
        self._source: str | None = None  # file content as last loaded or saved
        self.is_dirty = False
        self._compact = compact

        self.title_input, self.tags_input = QLineEdit(), QLineEdit()
        self.markdown_input, self.preview = QTextEdit(), QTextBrowser()
        self.title_input.setPlaceholderText("제목")
        self.tags_input.setPlaceholderText("태그 (쉼표로 구분)")
        self.markdown_input.setAcceptRichText(False)
        self.markdown_input.setPlaceholderText("Markdown으로 묵상을 기록하세요")
        self.preview.setOpenLinks(False)
        self.status = QLabel()
        self.status.setProperty("role", "secondary")
        self.status.setWordWrap(True)
        self.reference_label = QLabel()
        self.reference_label.setProperty("role", "secondary")
        self.reference_label.setWordWrap(True)

        self.save_button = QPushButton("저장")
        self.save_button.setToolTip("저장 (Ctrl+S)")
        self.save_button.clicked.connect(lambda _=False: self.save())
        self.copy_button = QPushButton("새 QT로 저장")
        self.copy_button.clicked.connect(lambda _=False: self.save_as_new())
        self.copy_button.hide()
        self.link_button = ghost_button("선택 절 연결", "본문에서 선택한 절을 이 QT에 연결", self.link_selection)
        self.unlink_button = ghost_button("연결 해제", "연결한 구절을 모두 해제", self.clear_references)
        self.quote_button = ghost_button("말씀 인용", "선택한 절을 인용문으로 삽입하고 연결", self.quote_selection)
        self.open_button = ghost_button("본문 보기", "연결된 구절로 이동", self.show_reference)
        self.preview_button = ghost_button("미리보기", "원문과 미리보기 전환")
        self.preview_button.setCheckable(True)
        self.preview_button.toggled.connect(lambda _: self._apply_layout())

        header = QHBoxLayout()
        header.addWidget(self.title_input, 1)
        header.addWidget(self.save_button)
        reference_row = QHBoxLayout()
        for button in (self.link_button, self.quote_button, self.unlink_button, self.open_button):
            reference_row.addWidget(button)
        reference_row.addStretch()
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.copy_button)
        footer.addWidget(self.preview_button)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.markdown_input)
        self.splitter.addWidget(self.preview)
        self.splitter.setSizes([420, 420])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(header)
        layout.addWidget(self.tags_input)
        layout.addWidget(self.reference_label)
        layout.addLayout(reference_row)
        layout.addWidget(self.splitter, 1)
        layout.addLayout(footer)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._render)
        self.title_input.textEdited.connect(lambda _: self._mark_dirty())
        self.tags_input.textEdited.connect(lambda _: self._mark_dirty())
        self.markdown_input.textChanged.connect(self._queue_preview)
        shortcut = QShortcut(QKeySequence.StandardKey.Save, self, lambda: self.save())
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._apply_layout()
        self._show_references()
        self._set_status("저장되지 않음")
        self._render()

    # -- layout ----------------------------------------------------------
    def set_compact(self, compact: bool) -> None:
        """Compact shows source or preview; wide shows both side by side."""
        self._compact = compact
        self._apply_layout()

    def _apply_layout(self) -> None:
        self.preview_button.setVisible(self._compact)
        show_preview = self.preview_button.isChecked()
        self.markdown_input.setVisible(not self._compact or not show_preview)
        self.preview.setVisible(not self._compact or show_preview)

    # -- references ------------------------------------------------------
    def set_selection(self, references: tuple[BibleReference, ...]) -> None:
        """Remember the reader selection; an untouched new QT follows it."""
        self._selection = tuple(references)
        if self.qt_id is None and not self.is_dirty:
            self.references = self._selection
        self._show_references()

    def link_selection(self) -> None:
        merged = tuple(dict.fromkeys(self.references + self._selection))
        if merged != self.references:
            self.references = merged
            self._show_references()
            self._mark_dirty()

    def clear_references(self) -> None:
        if self.references:
            self.references = ()
            self._show_references()
            self._mark_dirty()

    def quote_selection(self) -> None:
        if self._verse_texts is None or not self._selection:
            return
        blocks = []
        for reference in self._selection:
            lines = [
                f"> {v.reference.verse_label} {' '.join(body for _, body in split_headings(v.text) if body)}"
                for v in self._verse_texts(reference)
            ]
            blocks.append("\n".join(lines) + f"\n>\n> — {self._format_reference(reference)}\n")
        cursor = self.markdown_input.textCursor()
        prefix = "" if cursor.atStart() else "\n\n"
        cursor.insertText(prefix + "\n".join(blocks) + "\n")
        self.markdown_input.setTextCursor(cursor)
        self.link_selection()

    def show_reference(self) -> None:
        if not self.references:
            return
        if len(self.references) == 1:
            self.reference_activated.emit(self.references[0])
            return
        menu = QMenu(self)
        for reference in self.references:
            menu.addAction(self._format_reference(reference), lambda r=reference: self.reference_activated.emit(r))
        menu.exec(self.open_button.mapToGlobal(self.open_button.rect().bottomLeft()))

    def _show_references(self) -> None:
        self.reference_label.setText(
            " · ".join(self._format_reference(r) for r in self.references) or "연결된 성경 구절 없음"
        )
        self.link_button.setEnabled(bool(self._selection))
        self.quote_button.setEnabled(bool(self._selection) and self._verse_texts is not None)
        self.unlink_button.setEnabled(bool(self.references))
        self.open_button.setEnabled(bool(self.references))

    # -- documents -------------------------------------------------------
    def load(self, document: QTDocument) -> None:
        self.qt_id, self._source = document.qt_id, document.markdown
        self.references = document.references
        self._fill(document.title, ", ".join(document.tags), document.markdown)
        self._set_status("저장 완료", "success")

    def new_document(self) -> None:
        self.qt_id, self._source = None, None
        self.references = self._selection
        self._fill("", "", "")
        self._set_status("저장되지 않음")

    def _fill(self, title: str, tags: str, body: str) -> None:
        self.title_input.setText(title)
        self.tags_input.setText(tags)
        self.markdown_input.blockSignals(True)
        self.markdown_input.setPlainText(body)
        self.markdown_input.blockSignals(False)
        self.is_dirty = False
        self.copy_button.hide()
        self._show_references()
        self._render()

    def confirm_discard(self) -> bool:
        """Return True when it is safe to replace or close the current text."""
        if not self.is_dirty:
            return True
        answer = self.ask_unsaved()
        if answer == "save":
            return self.save()
        if answer == "discard":
            self.is_dirty = False
            return True
        return False

    def ask_unsaved(self) -> str:
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "저장되지 않은 QT", "작성 중인 내용을 저장할까요?",
            buttons.Save | buttons.Discard | buttons.Cancel, buttons.Save,
        )
        return {buttons.Save: "save", buttons.Discard: "discard"}.get(answer, "cancel")

    def save(self) -> bool:
        self._render()
        tags = tuple(item.strip() for item in self.tags_input.text().split(",") if item.strip())
        body = self.markdown_input.toPlainText()
        # An unedited body is written back byte for byte, line endings included.
        if self._source is not None and body == _normalized(self._source):
            body = self._source
        try:
            document = self._service.save(
                markdown=body, title=self.title_input.text(), references=self.references,
                tags=tags, qt_id=self.qt_id, expected_source=self._source,
            )
        except QTSourceChangedError:
            self._set_status("저장 실패: 파일이 앱 밖에서 변경되었습니다. 원본은 그대로 두었습니다. ‘새 QT로 저장’을 사용하세요.", "danger")
            self.copy_button.show()
            return False
        except _SAVE_ERRORS as error:
            self._set_status(f"저장 실패: {error} — 입력한 내용은 유지됩니다. 다시 저장해 보세요.", "danger")
            self.copy_button.setVisible(self.qt_id is not None)
            return False
        self.qt_id, self._source = document.qt_id, document.markdown
        self.title_input.setText(document.title)
        self.is_dirty = False
        self.copy_button.hide()
        self._set_status("저장 완료", "success")
        self.saved.emit(document.qt_id)
        return True

    def save_as_new(self) -> bool:
        previous = self.qt_id, self._source
        self.qt_id, self._source = None, None
        if self.save():
            return True
        self.qt_id, self._source = previous
        return False

    # -- helpers ---------------------------------------------------------
    def _mark_dirty(self) -> None:
        self.is_dirty = True
        self._set_status("저장되지 않음", "warning")

    def _set_status(self, text: str, state: str = "") -> None:
        self.status.setText(text)
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _queue_preview(self) -> None:
        self._mark_dirty()
        self._timer.start(150)

    def _render(self) -> None:
        self.preview.setHtml(markdown.markdown(self.markdown_input.toPlainText(), extensions=["tables"]))


class QuickQTWidget(QTEditorWidget):
    def __init__(self, service: QTService, references: tuple[BibleReference, ...] = (), parent: QWidget | None = None, **options) -> None:
        super().__init__(service, references, compact=True, parent=parent, **options)
