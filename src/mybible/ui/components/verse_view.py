"""Verse list with hanging verse numbers, section headings and QT markers."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import QModelIndex, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QTextDocument
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from mybible.domain.bible import BibleReference, BibleVerse, split_headings
from mybible.ui.themes.tokens import THEMES

VERSE_ROLE = Qt.ItemDataRole.UserRole
LABEL_ROLE = Qt.ItemDataRole.UserRole + 1
LINKED_ROLE = Qt.ItemDataRole.UserRole + 2
SPEAKING_ROLE = Qt.ItemDataRole.UserRole + 3
PARALLEL_ROLE = Qt.ItemDataRole.UserRole + 4  # (translation_id, text) shown for comparison
HIGHLIGHT_ROLE = Qt.ItemDataRole.UserRole + 5  # [(start, end, color)] on the displayed text; 0, 0 is all of it
BOOKMARK_ROLE = Qt.ItemDataRole.UserRole + 6

MIN_FONT, DEFAULT_FONT, MAX_FONT = 16, 18, 26
_PADDING = 8
_COLUMN_GAP = 20
_SIDE_BY_SIDE_WIDTH = 520  # narrower verse bodies stack the two translations


_MARK = 0xE000  # stands in for a note's mark while the text is split and escaped


def _marked(verse: BibleVerse) -> str:
    text = verse.text
    for number in reversed(range(len(verse.notes))):
        position = verse.notes[number].position
        text = text[:position] + chr(_MARK + number) + text[position:]
    return text


def _with_marks(html: str, verse: BibleVerse, color: str) -> str:
    for number, note in enumerate(verse.notes):
        html = html.replace(chr(_MARK + number), f"<sup style='color:{color}'>{escape(note.marker)}</sup>")
    return html


def _body_html(translation_id: str, body: str) -> str:
    html = escape(body)
    # The KJV prints the words its translators supplied in italics.
    return html.replace("[", "<i>").replace("]", "</i>") if translation_id == "KJV" else html


def _hidden(translation_id: str, char: str) -> bool:
    return translation_id == "KJV" and char in "[]"


def plain_text(verse: BibleVerse) -> str:
    """The verse body as shown: no headings, note marks or italics brackets."""
    text = " ".join(body for _, body in split_headings(verse.text) if body)
    return "".join(c for c in text if not _hidden(verse.reference.translation_id, c))


_PAINTS = {"yellow": "#FFEB99", "green": "#CDEBB8", "blue": "#C6E2FA", "pink": "#F9D0DC", "selection": "#B9CDBF"}
_DARK_PAINTS = {"yellow": "#6E5C14", "green": "#36542A", "blue": "#25496B", "pink": "#6B3346", "selection": "#4C6653"}


def paint_of(color: str, theme: str) -> str:
    """The shade a highlight colour is painted in under ``theme``."""
    return (_DARK_PAINTS if theme == "dark" else _PAINTS)[color]
_OPEN = 0xF000  # stands in for the start of a paint while the text is escaped
_CLOSE = 0xF0FF
# What a run of text can be painted: a highlight, the dragged selection, or a highlight under that selection.
_PAINT_NAMES = [*_PAINTS, *(f"{name}+selection" for name in _PAINTS if name != "selection")]


def _painted(translation_id: str, body: str, offset: int, spans: list[tuple[int, int, str]]) -> tuple[str, int]:
    """Insert paint markers into one body part that starts at ``offset`` of the shown text."""
    out: list[str] = []
    position, active = offset, None
    for char in body:
        if ord(char) >= _MARK and ord(char) < _OPEN or _hidden(translation_id, char):
            out.append(char)  # takes no place in the shown text
            continue
        covering = [
            color for start, end, color in reversed(spans) if (start, end) == (0, 0) or start <= position < end
        ]
        wanted = next((color for color in covering if color != "selection"), None)
        if "selection" in covering:  # the highlight stays visible, and an underline marks it as selected
            wanted = f"{wanted}+selection" if wanted else "selection"
        if wanted != active:
            if active is not None:
                out.append(chr(_CLOSE))
            if wanted is not None:
                out.append(chr(_OPEN + _PAINT_NAMES.index(wanted)))
            active = wanted
        out.append(char)
        position += 1
    if active is not None:
        out.append(chr(_CLOSE))
    return "".join(out), position


def _with_paint(html: str, paints: dict[str, str]) -> str:
    for number, name in enumerate(_PAINT_NAMES):
        color, _, selected = name.partition("+")
        underline = "; text-decoration:underline" if selected else ""
        html = html.replace(chr(_OPEN + number), f"<span style='background-color:{paints[color]}{underline}'>")
    return html.replace(chr(_CLOSE), "</span>")


class _VerseDelegate(QStyledItemDelegate):
    def __init__(self, view: "VerseListWidget") -> None:
        super().__init__(view)
        self._view = view

    def _text_document(self, html: str, width: int) -> QTextDocument:
        document = QTextDocument()
        font = QFont("Malgun Gothic")
        font.setPixelSize(self._view.font_size)
        document.setDefaultFont(font)
        document.setDocumentMargin(0)
        document.setHtml(html)
        document.setTextWidth(max(width, 100))
        return document

    def _layout(self, index: QModelIndex, width: int):
        """Lay out a verse: (body, comparison, comparison origin, number column width, height)."""
        verse: BibleVerse = index.data(VERSE_ROLE)
        view = self._view
        colors = THEMES[view.theme]
        size = view.font_size
        number_width = size * (7 if index.data(LABEL_ROLE) else 4 if view.show_numbers else 2)
        paints = _DARK_PAINTS if view.theme == "dark" else _PAINTS
        spans = list(index.data(HIGHLIGHT_ROLE) or []) if view.show_highlights else []
        if view.text_selection and view.text_selection[0] == index.row():
            spans.append((view.text_selection[1], view.text_selection[2], "selection"))
        translation_id = verse.reference.translation_id
        html, offset = "", 0
        for heading, body in split_headings(_marked(verse)):
            if heading and view.show_headings:
                gap = size // 2 if html else 0
                html += f"<p style='margin:{gap}px 0 {size // 2 + 4}px 0; font-weight:700; color:{colors['text_primary']}'>{escape(heading)}</p>"
            if body:
                painted, offset = _painted(translation_id, body, offset, spans)
                offset += 1  # the space between two parts
                html += f"<p style='margin:0; line-height:150%; color:{colors['text_primary']}'>{_body_html(translation_id, painted)}</p>"
        html = _with_paint(html, paints)
        if verse.notes:
            html = _with_marks(html, verse, colors["accent"])
            if view.show_notes:
                lines = "<br>".join(f"{escape(note.marker)}. {escape(note.text)}" for note in verse.notes)
                html += f"<p style='margin:4px 0 0 0; font-size:{max(size - 4, 12)}px; color:{colors['text_secondary']}'>{lines}</p>"
        body_width = width - number_width - 2 * _PADDING
        parallel = index.data(PARALLEL_ROLE)
        if not parallel:
            document = self._text_document(html, body_width)
            return document, None, (0, 0), number_width, document.size().height()
        translation_id, text = parallel
        other_html = f"<p style='margin:0; line-height:150%; color:{colors['text_secondary']}'>{_body_html(translation_id, text)}</p>"
        if body_width >= _SIDE_BY_SIDE_WIDTH:
            column = (body_width - _COLUMN_GAP) // 2
            document = self._text_document(html, column)
            other = self._text_document(other_html, column)
            origin = (column + _COLUMN_GAP, self._body_top(verse, document, self._view.show_headings))
            height = max(document.size().height(), origin[1] + other.size().height())
        else:
            document = self._text_document(html, body_width)
            other = self._text_document(other_html, body_width)
            origin = (0, document.size().height() + 2)
            height = origin[1] + other.size().height()
        return document, other, origin, number_width, height

    def offset_at(self, index: QModelIndex, rect, point: QPoint, exact: bool) -> int | None:
        """Which character of the shown verse text is under ``point``."""
        verse: BibleVerse = index.data(VERSE_ROLE)
        document, _, _, number_width, _ = self._layout(index, rect.width())
        local = QPointF(point.x() - rect.left() - _PADDING - number_width, point.y() - rect.top() - _PADDING // 2)
        accuracy = Qt.HitTestAccuracy.ExactHit if exact else Qt.HitTestAccuracy.FuzzyHit
        position = document.documentLayout().hitTest(local, accuracy)
        if position < 0:
            return None
        hit = document.findBlock(position)
        block = document.begin()
        offset = 0
        marked = _marked(verse)
        for heading, body in split_headings(marked):
            if heading and self._view.show_headings:
                if block == hit:
                    return None if exact else offset
                block = block.next()
            if not body:
                continue
            inside = position - hit.position() if block == hit else None
            seen = 0
            for char in body:
                if inside is not None and seen >= inside:
                    return offset
                if _MARK <= ord(char) < _OPEN:
                    seen += len(verse.notes[ord(char) - _MARK].marker)
                elif not _hidden(verse.reference.translation_id, char):
                    seen += 1
                    offset += 1
            if inside is not None:
                return offset
            offset += 1
            block = block.next()
        return None if exact else max(offset - 1, 0)

    @staticmethod
    def _body_top(verse: BibleVerse, document: QTextDocument, headings: bool = True) -> float:
        """Where the first body line starts, below any leading heading."""
        leading_heading = headings and bool(split_headings(verse.text)[0][0])
        block = document.findBlockByNumber(1 if leading_heading else 0)
        return document.documentLayout().blockBoundingRect(block).top()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        if index.data(VERSE_ROLE) is None:
            return super().sizeHint(option, index)
        width = self._view.viewport().width() // self._view.columns
        height = self._layout(index, width)[-1]
        return QSize(width, int(height) + _PADDING)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        verse: BibleVerse | None = index.data(VERSE_ROLE)
        if verse is None:
            super().paint(painter, option, index)
            return
        colors = THEMES[self._view.theme]
        rect = option.rect
        document, other, origin, number_width, _ = self._layout(index, rect.width())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        highlight = QRectF(rect).adjusted(0, 1, 0, -1)
        fill = None
        if option.state & QStyle.StateFlag.State_Selected:
            fill = QColor(colors["primary_subtle"])
        elif option.state & QStyle.StateFlag.State_MouseOver:
            fill = QColor(colors["surface_muted"])
        if fill is not None:
            painter.setBrush(fill)
            painter.drawRoundedRect(highlight, 10, 10)
        if index.data(SPEAKING_ROLE):
            tint = QColor(colors["accent"])
            tint.setAlpha(45)
            painter.setBrush(tint)
            painter.drawRoundedRect(highlight, 10, 10)
        body_top = self._body_top(verse, document, self._view.show_headings)
        top = rect.top() + _PADDING // 2
        font = QFont("Malgun Gothic")
        font.setPixelSize(max(self._view.font_size - 4, 12))
        painter.setFont(font)
        painter.setPen(QColor(colors["text_secondary"]))
        label = index.data(LABEL_ROLE) or (verse.reference.verse_label if self._view.show_numbers else "")
        marks = ""
        if index.data(BOOKMARK_ROLE):
            marks += "★"
        if index.data(LINKED_ROLE) and self._view.show_memos:
            painter.fillRect(QRectF(rect.left() + 2, top + body_top + self._view.font_size * 0.35, 9, 11), QColor("#E8B93E"))
        if marks:
            painter.setPen(QColor(colors["accent"]))
            label = f"{marks} {label}"
            painter.setPen(QColor(colors["accent"]))
        number_rect = QRectF(rect.left() + _PADDING, top + body_top, number_width - 6, self._view.font_size * 1.6)
        painter.drawText(number_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        painter.translate(rect.left() + _PADDING + number_width, top)
        document.drawContents(painter)
        if other is not None:
            painter.translate(*origin)
            other.drawContents(painter)
        painter.restore()


class VerseListWidget(QListWidget):
    memo_clicked = Signal(BibleReference)
    text_selected = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.theme = "light"
        self.font_size = DEFAULT_FONT
        self.show_notes = False
        self.show_headings = True
        self.show_numbers = True
        self.show_highlights = True
        self.show_memos = True
        self.columns = 1
        self.text_selection: tuple[int, int, int] | None = None  # (row, start, end) dragged within a verse
        self._drag: tuple[int, int] | None = None
        self._delegate = _VerseDelegate(self)
        self.setItemDelegate(self._delegate)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMouseTracking(True)

    def set_font_size(self, size: int) -> None:
        self.font_size = min(max(size, MIN_FONT), MAX_FONT)
        self.doItemsLayout()

    def set_show_notes(self, show: bool) -> None:
        self.show_notes = show
        self.doItemsLayout()

    def set_theme(self, theme: str) -> None:
        self.theme = theme
        self.viewport().update()

    def set_option(self, name: str, on: bool) -> None:
        """One of ``show_headings``, ``show_numbers``, ``show_highlights``, ``show_memos``."""
        setattr(self, name, on)
        self.doItemsLayout()

    def set_columns(self, columns: int) -> None:
        """Two columns fill downward, then go on to the right."""
        self.columns = 2 if columns == 2 else 1
        two = self.columns == 2
        self.setFlow(QListWidget.Flow.TopToBottom)
        self.setWrapping(two)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if two else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.doItemsLayout()

    def clear(self) -> None:
        self.text_selection = self._drag = None
        super().clear()

    def selected_text(self) -> tuple[int, int, int] | None:
        return self.text_selection

    def clear_text_selection(self) -> None:
        if self.text_selection:
            self.text_selection = None
            self.viewport().update()

    def _offset(self, point: QPoint, exact: bool) -> tuple[int, int] | None:
        index = self.indexAt(point)
        if not index.isValid() or index.data(VERSE_ROLE) is None:
            return None
        offset = self._delegate.offset_at(index, self.visualRect(index), point, exact)
        return None if offset is None else (index.row(), offset)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clear_text_selection()
            self._drag = self._offset(event.position().toPoint(), exact=True)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag and event.buttons() & Qt.MouseButton.LeftButton:
            here = self._offset(event.position().toPoint(), exact=False)
            if here and here[0] == self._drag[0]:
                # Dragging inside one verse picks words; leaving it picks verses.
                start, end = sorted((self._drag[1], here[1]))
                self.text_selection = (here[0], start, end) if end > start else None
                self.viewport().update()
                return
            self._drag = None
            self.clear_text_selection()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = event.position().toPoint()
        index = self.indexAt(point)
        if self.text_selection:
            self.text_selected.emit()
        elif index.isValid() and index.data(LINKED_ROLE) and self.show_memos and point.x() - self.visualRect(index).left() < 24:
            self.memo_clicked.emit(index.data(VERSE_ROLE).reference)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.doItemsLayout()
