"""QT editors. Markdown stays the only source; viewing never writes back to it.

Compact (Quick QT) shows a saved QT formatted and edits it as plain Markdown.
Full mode edits the same document WYSIWYG.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Callable

import markdown
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSplitter,
    QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)

from mybible.application.qt import QTService
from mybible.domain.bible import BibleReference, BibleVerse, split_headings
from mybible.domain.qt import QT_CATEGORIES, QTDocument
from mybible.errors import MyBibleError, QTSourceChangedError
from mybible.ui.screens.bible_reader import ghost_button
from mybible.ui.themes.tokens import CATEGORY_COLORS
from mybible.ui.screens.markdown_web_editor import MarkdownWebEditor, is_supported, repair_tables

_SAVE_ERRORS = (OSError, UnicodeError, sqlite3.Error, MyBibleError)


def _plain_reference(reference: BibleReference) -> str:
    end = f"-{reference.end_verse}" if reference.end_verse else ""
    return f"{reference.book_id} {reference.chapter}:{reference.verse}{end}"


_EMPTY_HEADER = re.compile(r"<thead>\s*<tr>(?:\s*<th[^>]*></th>)+\s*</tr>\s*</thead>\s*")


_LIST_ITEM = re.compile(r" {0,3}(?:[-*+]|1[.)]) ")
_TASK = re.compile(r"(<li>\s*(?:<p>)?)\[([ xX])\] ")


def _preview_html(text: str) -> str:
    """HTML for QTextBrowser, closer to what the WYSIWYG editor shows."""
    lines, fenced, in_list = [], False, False
    for line in repair_tables(text).split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            line = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<s>\1</s>", line)
            # python-markdown needs a blank line before a list; CommonMark does not.
            if _LIST_ITEM.match(line):
                if not in_list and lines and lines[-1].strip():
                    lines.append("")
                in_list = True
            elif not line.startswith((" ", "\t")):
                in_list = False
        lines.append(line)
    html = markdown.markdown("\n".join(lines), extensions=["tables", "fenced_code", "nl2br"])
    html = _EMPTY_HEADER.sub("", html)  # Markdown tables must have a header row
    html = html.replace("<table>", '<table border="1" cellspacing="0" cellpadding="5">')
    return _TASK.sub(lambda m: m[1] + ("☐ " if m[2] == " " else "☑ "), html)


def _swatch(color: str) -> QIcon:
    pixmap = QPixmap(36, 36)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(3, 3, 30, 30, 9, 9)
    painter.end()
    return QIcon(pixmap)


def _normalized(text: str) -> str:
    """Line endings as QTextEdit reports them."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


class QTEditorWidget(QWidget):
    saved = Signal(str)  # qt_id
    reference_activated = Signal(BibleReference)
    full_requested = Signal()
    back_requested = Signal()
    close_requested = Signal()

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
        self._editing = True  # compact mode: editing, or showing a saved QT
        self._dark = False
        self.rich_factory = MarkdownWebEditor
        self.rich: QWidget | None = None  # created on first full edit; a browser is costly
        self._rich_failed = False
        self._source_only = False  # this document would be damaged by WYSIWYG
        self._rich_loaded = ""  # text handed to the rich editor

        self.title_input, self.tags_input = QLineEdit(), QLineEdit()
        self.category_combo = QComboBox()
        for key, label in QT_CATEGORIES.items():
            self.category_combo.addItem(_swatch(CATEGORY_COLORS[key]), label, key)
        self.category_combo.setToolTip("노트 분류")
        self.category_combo.setAccessibleName("노트 분류")
        self.category_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.markdown_input, self.preview = QTextEdit(), QTextBrowser()
        self.title_input.setPlaceholderText("제목")
        self.tags_input.setPlaceholderText("태그 (쉼표로 구분)")
        self.markdown_input.setAcceptRichText(False)
        self.markdown_input.setPlaceholderText("Markdown으로 묵상을 기록하세요")
        self.preview.setOpenLinks(False)
        self.preview.document().setDefaultStyleSheet("blockquote { color: #7A7D76; font-style: italic; }")
        self.status = QLabel()
        self.status.setProperty("role", "secondary")
        self.status.setWordWrap(True)
        self.selection_label = QLabel()
        self.selection_label.setProperty("role", "secondary")
        self.selection_label.setWordWrap(True)
        self.reference_label = QLabel()
        self.reference_label.setProperty("role", "secondary")
        self.reference_label.setWordWrap(True)

        self.save_button = QPushButton("저장")
        self.save_button.setToolTip("저장 (Ctrl+S)")
        self.save_button.clicked.connect(lambda _=False: self.save())
        self.copy_button = QPushButton("새 노트로 저장")
        self.copy_button.clicked.connect(lambda _=False: self.save_as_new())
        self.copy_button.hide()
        self.link_button = ghost_button("절 연결", "본문에서 선택한 절을 이 노트에 연결", self.link_selection)
        self.unlink_button = ghost_button("연결 해제", "연결한 구절을 모두 해제", self.clear_references)
        self.quote_button = ghost_button("말씀 인용", "선택한 절을 인용문으로 삽입하고 연결", self.quote_selection)
        self.open_button = ghost_button("본문 보기", "연결된 구절로 이동", self.show_reference)
        self.preview_button = ghost_button("미리보기", "원문과 미리보기 전환")
        self.preview_button.setCheckable(True)
        self.preview_button.toggled.connect(lambda _: self._apply_layout())
        self.back_button = ghost_button("← 성경으로", "성경 본문 화면으로 돌아가기", self.back_requested.emit)
        self.edit_button = ghost_button("간단 수정", "여기에서 Markdown 원문 수정", self.start_editing)
        self.close_button = ghost_button("✕", "노트 편집 닫기 (작성 중인 내용은 남습니다)", self.close_requested.emit)
        self.full_button = ghost_button("전체 편집", "창 전체에서 서식 편집", self.full_requested.emit)

        # Markdown marks for the source box; the full editor has its own toolbar.
        self.format_bar = QWidget()
        bar = QHBoxLayout(self.format_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(0)
        for label, tip, action in (
            ("B", "굵게 (Ctrl+B)", lambda: self.wrap_selection("**")),
            ("I", "기울임 (Ctrl+I)", lambda: self.wrap_selection("*")),
            ("S", "취소선", lambda: self.wrap_selection("~~")),
            ("H", "제목", lambda: self.prefix_lines("## ")),
            ("•", "글머리 목록", lambda: self.prefix_lines("- ")),
            ("1.", "번호 목록", lambda: self.prefix_lines("1. ")),
            ("☐", "할 일 목록", lambda: self.prefix_lines("- [ ] ")),
            ("❝", "인용", lambda: self.prefix_lines("> ")),
            ("링크", "링크", lambda: self.wrap_selection("[", "](https://)")),
            ("─", "구분선", lambda: self.insert_block("---")),
        ):
            bar.addWidget(ghost_button(label, tip, action))
        bar.addStretch()
        for keys, mark in (("Ctrl+B", "**"), ("Ctrl+I", "*")):
            key = QShortcut(QKeySequence(keys), self.markdown_input, lambda mark=mark: self.wrap_selection(mark))
            key.setContext(Qt.ShortcutContext.WidgetShortcut)

        header = QHBoxLayout()
        header.addWidget(self.back_button)
        header.addWidget(self.category_combo)
        header.addWidget(self.title_input, 1)
        header.addWidget(self.save_button)
        header.addWidget(self.close_button)
        reference_row = QHBoxLayout()
        for button in (self.link_button, self.quote_button, self.unlink_button, self.open_button):
            reference_row.addWidget(button)
        reference_row.addStretch()
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.copy_button)
        for button in (self.preview_button, self.edit_button, self.full_button):
            footer.addWidget(button)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.markdown_input)
        self.splitter.addWidget(self.preview)
        self.splitter.setSizes([420, 420])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(header)
        layout.addWidget(self.tags_input)
        layout.addWidget(self.selection_label)
        layout.addWidget(self.reference_label)
        layout.addLayout(reference_row)
        layout.addWidget(self.format_bar)
        layout.addWidget(self.splitter, 1)
        self._layout = layout
        layout.addLayout(footer)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._render)
        self.title_input.textEdited.connect(lambda _: self._mark_dirty())
        self.tags_input.textEdited.connect(lambda _: self._mark_dirty())
        self.category_combo.activated.connect(lambda _: self._mark_dirty())  # the user's picks only
        self.markdown_input.textChanged.connect(self._queue_preview)
        shortcut = QShortcut(QKeySequence.StandardKey.Save, self, lambda: self.save())
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._apply_layout()
        self._show_references()
        self._set_status("저장되지 않음")
        self._render()

    # -- formatting ------------------------------------------------------
    def wrap_selection(self, before: str, after: str | None = None) -> None:
        cursor = self.markdown_input.textCursor()
        after = before if after is None else after
        text = cursor.selectedText().replace("\u2029", "\n")
        cursor.insertText(before + text + after)
        if not text:
            cursor.setPosition(cursor.position() - len(after))
        self.markdown_input.setTextCursor(cursor)
        self.markdown_input.setFocus()

    def prefix_lines(self, prefix: str) -> None:
        cursor = self.markdown_input.textCursor()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        document = self.markdown_input.document()
        block, last = document.findBlock(start), document.findBlock(end)
        cursor.beginEditBlock()
        while block.isValid() and block.blockNumber() <= last.blockNumber():
            line = self.markdown_input.textCursor()
            line.setPosition(block.position())
            line.insertText(prefix)
            block = block.next()
        cursor.endEditBlock()
        self.markdown_input.setFocus()

    def insert_block(self, text: str) -> None:
        cursor = self.markdown_input.textCursor()
        cursor.insertText(("" if cursor.atStart() else "\n\n") + text + "\n\n")
        self.markdown_input.setFocus()

    # -- layout ----------------------------------------------------------
    def set_compact(self, compact: bool) -> None:
        """Switch between the side panel (Quick QT) and full WYSIWYG editing."""
        if compact == self._compact:
            return
        self._compact = compact
        if compact:
            self._editing = self.is_dirty or self.qt_id is None
        else:
            self._open_rich()
        self._apply_layout()

    def start_editing(self) -> None:
        self._editing = True
        self._apply_layout()
        self.markdown_input.setFocus()

    def set_theme(self, theme: str) -> None:
        self._dark = theme == "dark"
        if self.rich is not None:
            self.rich.set_theme(self._dark)

    def _apply_layout(self) -> None:
        full = not self._compact
        rich = full and self._uses_rich()
        viewing = self._compact and not self._editing
        source = not rich and not viewing and (full or not self.preview_button.isChecked())
        self.markdown_input.setVisible(source)
        self.format_bar.setVisible(source)
        self.preview.setVisible(not rich and not full and not source)
        self.splitter.setVisible(not rich)
        if self.rich is not None:
            self.rich.setVisible(rich)
        self.back_button.setVisible(full)
        self.close_button.setVisible(not full)  # the full editor goes back instead
        self.preview_button.setVisible(self._compact and not viewing)
        self.edit_button.setVisible(viewing)
        self.full_button.setVisible(viewing)
        self.save_button.setVisible(not viewing)
        for button in (self.link_button, self.quote_button, self.unlink_button):
            button.setVisible(not viewing)
        self.selection_label.setVisible(not viewing)
        self.category_combo.setEnabled(not viewing)
        self.title_input.setReadOnly(viewing)
        self.tags_input.setReadOnly(viewing)

    # -- rich editor -----------------------------------------------------
    def _uses_rich(self) -> bool:
        return self.rich is not None and not self._rich_failed and not self._source_only

    def _open_rich(self) -> None:
        if self._rich_failed:
            return
        if self.rich is None:
            self.rich = self.rich_factory(self)
            self.rich.edited.connect(self._from_rich)
            self.rich.save_requested.connect(lambda: self.save())
            self.rich.failed.connect(self._rich_load_failed)
            self.rich.rejected.connect(self._edit_source)
            self._layout.insertWidget(self._layout.indexOf(self.splitter), self.rich, 1)
        self._load_rich()

    def _load_rich(self) -> None:
        text = self.markdown_input.toPlainText()
        self._source_only = not is_supported(text)
        if self._source_only:
            self._edit_source()
            return
        self._rich_loaded = text
        self.rich.set_markdown(repair_tables(text), self._dark)

    def _edit_source(self) -> None:
        self._source_only = True
        self._apply_layout()
        self._set_status("서식 편집기가 지원하지 않는 표기가 있어 Markdown 원문으로 편집합니다.", "warning")

    def _from_rich(self, text: str, unchanged: bool) -> None:
        # The editor rewrites Markdown in its own style; without a real edit keep ours.
        if unchanged:
            text = self._rich_loaded
        else:
            text = repair_tables(text)
        if text != self.markdown_input.toPlainText():
            self.markdown_input.setPlainText(text)

    def _rich_load_failed(self) -> None:
        self._rich_failed = True
        self._apply_layout()
        self._set_status("서식 편집기를 열지 못해 Markdown 원문으로 편집합니다.", "danger")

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
        if not self._compact and self._uses_rich():
            self.rich.insert_markdown("\n".join(blocks) + "\n")
            self.link_selection()
            return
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
        def names(references):
            return " · ".join(self._format_reference(r) for r in references)

        self.selection_label.setText(f"선택 구절: {names(self._selection) or '없음 (본문에서 절을 클릭)'}")
        self.reference_label.setText(
            f"연결됨: {names(self.references)}" if self.references else "연결된 성경 구절 없음"
        )
        self.link_button.setEnabled(bool(self._selection))
        self.quote_button.setEnabled(bool(self._selection) and self._verse_texts is not None)
        self.unlink_button.setEnabled(bool(self.references))
        self.open_button.setEnabled(bool(self.references))

    # -- documents -------------------------------------------------------
    def load(self, document: QTDocument) -> None:
        self.qt_id, self._source = document.qt_id, document.markdown
        self.references = document.references
        self._editing = False
        self.category_combo.setCurrentIndex(self.category_combo.findData(document.category))
        self._fill(document.title, ", ".join(document.tags), document.markdown)
        self._show_saved(document)

    def new_document(self) -> None:
        self.qt_id, self._source = None, None
        self.references = self._selection
        self._editing = True
        self.category_combo.setCurrentIndex(0)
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
        if not self._compact and self.rich is not None:
            self._load_rich()
        self._apply_layout()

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
            self, "저장되지 않은 노트", "작성 중인 내용을 저장할까요?",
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
        self._set_status("저장 중…")
        self.status.repaint()  # saving blocks the event loop
        try:
            document = self._service.save(
                markdown=body, title=self.title_input.text(), references=self.references,
                tags=tags, qt_id=self.qt_id, expected_source=self._source,
                category=self.category_combo.currentData(),
            )
        except QTSourceChangedError:
            self._set_status("저장 실패: 파일이 앱 밖에서 변경되었습니다. 원본은 그대로 두었습니다. ‘새 노트로 저장’을 사용하세요.", "danger")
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
        self._show_saved(document)
        self._editing = False
        self._apply_layout()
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

    def _show_saved(self, document: QTDocument) -> None:
        self._set_status(f"저장 완료 · {document.updated_at.astimezone():%Y-%m-%d %H:%M}", "success")

    def _set_status(self, text: str, state: str = "") -> None:
        self.status.setText(text)
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _queue_preview(self) -> None:
        self._mark_dirty()
        self._timer.start(150)

    def _render(self) -> None:
        self.preview.setHtml(_preview_html(self.markdown_input.toPlainText()))


class QuickQTWidget(QTEditorWidget):
    def __init__(self, service: QTService, references: tuple[BibleReference, ...] = (), parent: QWidget | None = None, **options) -> None:
        super().__init__(service, references, compact=True, parent=parent, **options)
