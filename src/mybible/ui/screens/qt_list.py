"""Memo cards: private QT notes and highlighted verses, searched together."""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Callable

from PySide6.QtCore import QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QTextDocument
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QStyle,
    QStyledItemDelegate, QVBoxLayout, QWidget,
)

from mybible.domain.bible import BibleReference
from mybible.domain.qt import QT_CATEGORIES
from mybible.storage.qt_repository import QTRepository
from mybible.storage.study_repository import StudyRepository
from mybible.ui.themes.tokens import CATEGORY_COLORS, THEMES

_ID = Qt.ItemDataRole.UserRole  # qt_id of a note, None for a highlight
_PLACE = Qt.ItemDataRole.UserRole + 1  # BibleReference of a highlight
_HTML = Qt.ItemDataRole.UserRole + 2


def ago(then: datetime, now: datetime | None = None) -> str:
    days = ((now or datetime.now().astimezone()).date() - then.astimezone().date()).days
    if days <= 0:
        return "오늘"
    if days == 1:
        return "어제"
    if days < 7:
        return f"{days}일 전"
    if days < 30:
        return f"{days // 7}주 전"
    if days < 365:
        return f"{days // 30}달 전"
    return f"{days // 365}년 전"


_SCALE = 3  # badges are drawn larger than shown, to stay sharp on scaled screens


def category_badge(category: str, font: QFont) -> tuple[QImage, QSize]:
    """The category name on a rounded colour, and the size to show it at."""
    small = QFont(font)
    small.setPixelSize(11)
    small.setBold(True)
    metrics = QFontMetrics(small)
    size = QSize(metrics.horizontalAdvance(QT_CATEGORIES[category]) + 14, metrics.height() + 2)
    image = QImage(size * _SCALE, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(_SCALE, _SCALE)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(CATEGORY_COLORS[category]))
    area = QRectF(0, 0, size.width(), size.height())
    painter.drawRoundedRect(area, 6, 6)
    painter.setFont(small)
    painter.setPen(QColor("white"))
    painter.drawText(area, Qt.AlignmentFlag.AlignCenter, QT_CATEGORIES[category])
    painter.end()
    return image, size


class _CardDelegate(QStyledItemDelegate):
    def _colors(self) -> dict:
        return THEMES[getattr(self.parent().window(), "theme", "light")]

    def _document(self, index, width: int) -> QTextDocument:
        document = QTextDocument()
        document.setDocumentMargin(8)
        document.setDefaultFont(self.parent().font())
        for category in QT_CATEGORIES:
            image, _ = category_badge(category, self.parent().font())
            document.addResource(QTextDocument.ResourceType.ImageResource, QUrl(f"badge:{category}"), image)
        document.setHtml(f"<div style='color:{self._colors()['text_primary']}'>{index.data(_HTML)}</div>")
        document.setTextWidth(max(width, 120))
        return document

    def sizeHint(self, option, index) -> QSize:
        width = self.parent().viewport().width()
        return QSize(width, int(self._document(index, width).size().height()) + 1)

    def paint(self, painter, option, index) -> None:
        colors = self._colors()
        rect = option.rect
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor(colors["surface_muted"]))
            painter.fillRect(rect.left(), rect.top(), 3, rect.height(), QColor(colors["primary"]))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(rect, QColor(colors["primary_subtle"]))
        painter.setPen(QColor(colors["border"]))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.translate(rect.topLeft())
        document = self._document(index, rect.width())
        document.drawContents(painter)
        painter.restore()


class QTListWidget(QWidget):
    opened = Signal(str)  # qt_id
    place_requested = Signal(BibleReference)

    def __init__(
        self,
        repository: QTRepository,
        parent: QWidget | None = None,
        *,
        study: StudyRepository | None = None,
        format_reference: Callable[[BibleReference], str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._study = study
        self._format = format_reference or (lambda r: f"{r.book_id} {r.chapter}:{r.verse}")
        self._chapter: tuple[str, int] | None = None
        self.search_input, self.list_widget = QLineEdit(), QListWidget()
        self.search_input.setPlaceholderText("제목, 본문, 태그 검색")
        self.search_input.setProperty("search", True)
        self.kind_combo, self.order_combo = QComboBox(), QComboBox()
        kinds = [(label, key) for key, label in QT_CATEGORIES.items()]
        for label, key in (("모두", "all"), *kinds, *([("형광펜", "highlight")] if study else [])):
            self.kind_combo.addItem(label, key)
        for label, key in (("최종 수정 순", "updated"), ("만든 날짜 순", "created"), ("제목 순", "title"), ("성경 순", "bible")):
            self.order_combo.addItem(label, key)
        self.chapter_only = QCheckBox("이 장만")
        self.empty_label = QLabel()
        self.empty_label.setProperty("role", "secondary")
        self.empty_label.setWordWrap(True)
        self.count_label = QLabel()
        self.count_label.setProperty("role", "secondary")
        self.list_widget.setItemDelegate(_CardDelegate(self.list_widget))
        self.list_widget.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list_widget.setMouseTracking(True)
        self.search_input.textChanged.connect(lambda _: self.refresh())
        self.chapter_only.toggled.connect(lambda _: self.refresh())
        self.kind_combo.currentIndexChanged.connect(lambda _: self.refresh())
        self.order_combo.currentIndexChanged.connect(lambda _: self.refresh())
        self.list_widget.itemClicked.connect(self._open)
        self.list_widget.itemActivated.connect(self._open)
        self.header = QHBoxLayout()  # placed by the panel, across list and editor
        self.header.addWidget(self.search_input, 1)
        filters = QHBoxLayout()
        filters.addWidget(self.kind_combo)
        filters.addWidget(self.order_combo, 1)
        counts = QHBoxLayout()
        counts.addWidget(self.count_label, 1)
        counts.addWidget(self.chapter_only)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(filters)
        layout.addLayout(counts)
        layout.addWidget(self.empty_label)
        layout.addWidget(self.list_widget, 1)
        self.refresh()

    def set_chapter(self, book_id: str, chapter: int) -> None:
        self._chapter = (book_id, chapter)
        if self.chapter_only.isChecked():
            self.refresh()

    def refresh(self) -> None:
        self.list_widget.clear()
        chapter = self._chapter if self.chapter_only.isChecked() else None
        query = self.search_input.text().strip()
        kind = self.kind_combo.currentData()
        if kind != "highlight":
            for item in self._repository.list_summaries(query, *(chapter or (None, None)), order=self.order_combo.currentData()):
                if kind != "all" and item.category != kind:
                    continue
                place = self._format(item.reference) if item.reference else "연결 구절 없음"
                _, size = category_badge(item.category, self.list_widget.font())
                badge = (f"<img src='badge:{item.category}' width='{size.width()}' height='{size.height()}'"
                         " style='vertical-align: middle'>")
                self._add(
                    f"<b>{escape(place)}</b><br>{badge}&nbsp; {escape(item.title)}<br>"
                    f"<span style='color:#929187'>{escape(item.snippet[:60])}<br>{ago(item.updated_at)}</span>",
                    f"[{QT_CATEGORIES[item.category]}] {item.title}\n{place}", item.qt_id, None,
                )
        if self._study is not None and kind in ("all", "highlight"):
            for mark in self._study.all_highlights():
                if chapter and (mark.book_id, mark.chapter) != chapter:
                    continue
                reference = BibleReference(mark.translation_id, mark.book_id, mark.chapter, mark.verse)
                place = self._format(reference)
                if query and query not in mark.text and query not in place:
                    continue
                shade = {"yellow": "#FFEB99", "green": "#CDEBB8", "blue": "#C6E2FA", "pink": "#F9D0DC"}[mark.color]
                self._add(
                    f"<b>{escape(place)}</b><br>"
                    f"<span style='background-color:{shade}; color:#292A27'>{escape(mark.text[:90])}</span><br>"
                    f"<span style='color:#929187'>형광펜 · {ago(datetime.fromisoformat(mark.created_at))}</span>",
                    f"{place}\n{mark.text}", None, reference,
                )
        count = self.list_widget.count()
        self.count_label.setText(f"{count}개의 결과")
        filtered = bool(chapter or query or kind != "all")
        self.empty_label.setText("조건에 맞는 노트가 없습니다." if filtered else "아직 노트가 없습니다. 절을 선택하고 ‘새 노트’를 눌러 보세요.")
        self.empty_label.setVisible(count == 0)

    def _add(self, html: str, text: str, qt_id: str | None, place: BibleReference | None) -> None:
        row = QListWidgetItem(text)
        row.setData(_ID, qt_id)
        row.setData(_PLACE, place)
        row.setData(_HTML, html)
        self.list_widget.addItem(row)

    def select(self, qt_id: str | None) -> None:
        self.list_widget.clearSelection()
        for row in range(self.list_widget.count()):
            if qt_id is not None and self.list_widget.item(row).data(_ID) == qt_id:
                self.list_widget.setCurrentRow(row)

    def _open(self, item: QListWidgetItem) -> None:
        if item.data(_ID):
            self.opened.emit(item.data(_ID))
        else:
            self.place_requested.emit(item.data(_PLACE))
