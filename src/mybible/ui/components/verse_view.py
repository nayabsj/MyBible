"""Verse list with hanging verse numbers, section headings and QT markers."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import QModelIndex, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QTextDocument
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from mybible.domain.bible import BibleVerse, split_headings
from mybible.ui.themes.tokens import THEMES

VERSE_ROLE = Qt.ItemDataRole.UserRole
LABEL_ROLE = Qt.ItemDataRole.UserRole + 1
LINKED_ROLE = Qt.ItemDataRole.UserRole + 2
SPEAKING_ROLE = Qt.ItemDataRole.UserRole + 3

MIN_FONT, DEFAULT_FONT, MAX_FONT = 16, 18, 26
_PADDING = 8


class _VerseDelegate(QStyledItemDelegate):
    def __init__(self, view: "VerseListWidget") -> None:
        super().__init__(view)
        self._view = view

    def _document(self, index: QModelIndex, width: int) -> tuple[QTextDocument, int]:
        """Return the laid-out verse body and the width of the number column."""
        verse: BibleVerse = index.data(VERSE_ROLE)
        colors = THEMES[self._view.theme]
        size = self._view.font_size
        number_width = size * (7 if index.data(LABEL_ROLE) else 4)
        html = ""
        for heading, body in split_headings(verse.text):
            if heading:
                gap = size // 2 if html else 0
                html += f"<p style='margin:{gap}px 0 {size // 2 + 4}px 0; font-weight:700; color:{colors['text_primary']}'>{escape(heading)}</p>"
            if body:
                html += f"<p style='margin:0; line-height:150%; color:{colors['text_primary']}'>{escape(body)}</p>"
        document = QTextDocument()
        font = QFont("Malgun Gothic")
        font.setPixelSize(size)
        document.setDefaultFont(font)
        document.setDocumentMargin(0)
        document.setHtml(html)
        document.setTextWidth(max(width - number_width - 2 * _PADDING, 100))
        return document, number_width

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        if index.data(VERSE_ROLE) is None:
            return super().sizeHint(option, index)
        width = self._view.viewport().width()
        document, _ = self._document(index, width)
        return QSize(width, int(document.size().height()) + _PADDING)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        verse: BibleVerse | None = index.data(VERSE_ROLE)
        if verse is None:
            super().paint(painter, option, index)
            return
        colors = THEMES[self._view.theme]
        rect = option.rect
        document, number_width = self._document(index, rect.width())
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor(colors["primary_subtle"]))
            painter.fillRect(rect.left(), rect.top(), 3, rect.height(), QColor(colors["primary"]))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(rect, QColor(colors["surface_muted"]))
        if index.data(SPEAKING_ROLE):
            tint = QColor(colors["accent"])
            tint.setAlpha(45)
            painter.fillRect(rect, tint)
            painter.fillRect(rect.right() - 3, rect.top(), 3, rect.height(), QColor(colors["accent"]))
        # The number sits beside the first body line, below any leading heading.
        leading_heading = bool(split_headings(verse.text)[0][0])
        body_block = document.findBlockByNumber(1 if leading_heading else 0)
        body_top = document.documentLayout().blockBoundingRect(body_block).top()
        top = rect.top() + _PADDING // 2
        font = QFont("Malgun Gothic")
        font.setPixelSize(max(self._view.font_size - 4, 12))
        painter.setFont(font)
        painter.setPen(QColor(colors["text_secondary"]))
        label = index.data(LABEL_ROLE) or verse.reference.verse_label
        if index.data(LINKED_ROLE):
            label = f"✎ {label}"
            painter.setPen(QColor(colors["accent"]))
        number_rect = QRectF(rect.left() + _PADDING, top + body_top, number_width - 6, self._view.font_size * 1.6)
        painter.drawText(number_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        painter.translate(rect.left() + _PADDING + number_width, top)
        document.drawContents(painter)
        painter.restore()


class VerseListWidget(QListWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.theme = "light"
        self.font_size = DEFAULT_FONT
        self.setItemDelegate(_VerseDelegate(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMouseTracking(True)

    def set_font_size(self, size: int) -> None:
        self.font_size = min(max(size, MIN_FONT), MAX_FONT)
        self.doItemsLayout()

    def set_theme(self, theme: str) -> None:
        self.theme = theme
        self.viewport().update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.doItemsLayout()
