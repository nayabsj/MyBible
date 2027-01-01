"""성경통독표: the plans as tables that fill with colour, and what was read each day."""

from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QGradient, QLinearGradient
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QSpinBox, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)

from mybible.domain.reading import BOOK_NAMES, MAX_COUNT, SCOPES, generate, parse_plan
from mybible.storage.reading_repository import ReadingRepository
from mybible.ui.screens.bible_reader import ghost_button
from mybible.ui.screens.pages import Page

# One colour per number of readings, all light enough for dark text.
COLORS = ("#CDE9C9", "#BCDCF5", "#FFE38A", "#FFC690", "#F7B5C9", "#D7BEF2", "#9FDDD4", "#D9BBA5", "#F29B9B")
_PARTIAL = "#EDEDE8"  # the unread share of a cell that is partly read
AUTO_SECONDS = 30  # staying this long on a chapter marks it as read
_INK = QColor("#1F1F1D")
_WEEKDAYS = "월화수목금토일"
_BLOCK = 30  # days shown together
_DATA = Qt.ItemDataRole.UserRole


def _table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


def _part_name(part: str) -> str:
    if not part:
        return ""
    return f" ({part})" if part in ("상", "하") else f" {part}절"


def _partly(share: float) -> QBrush:
    """The first colour from the left, as far as the cell has been read."""
    gradient = QLinearGradient(0, 0, 1, 0)
    gradient.setCoordinateMode(QGradient.CoordinateMode.ObjectMode)
    for stop, color in ((0, COLORS[0]), (share, COLORS[0]), (min(share + 0.001, 1), _PARTIAL), (1, _PARTIAL)):
        gradient.setColorAt(stop, QColor(color))
    return QBrush(gradient)


def _item(text: str, center: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if center:
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    return item


class PlanDialog(QDialog):
    """Name and one line per day; a range can also be divided into days automatically."""

    def __init__(self, parent: QWidget, name: str = "", text: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("통독표 편집" if text else "새 통독표")
        self.resize(640, 620)
        self.name_input = QLineEdit(name)
        self.name_input.setPlaceholderText("통독표 이름")
        self.scope_combo = QComboBox()
        self.scope_combo.addItems(list(SCOPES))
        self.days_input = QSpinBox()
        self.days_input.setRange(1, 365)
        self.days_input.setValue(365)
        self.days_input.setSuffix("일")
        self.editor = QPlainTextEdit(text)
        self.editor.setPlaceholderText("Day 1 | 창 1-3 | 마 1\nDay 2 | 창 4-5 | 마 2")

        layout = QVBoxLayout(self)
        layout.addWidget(self.name_input)
        maker = QHBoxLayout()
        maker.addWidget(QLabel("자동 나누기"))
        maker.addWidget(self.scope_combo)
        maker.addWidget(self.days_input)
        maker.addWidget(ghost_button("만들기", "아래 내용을 새로 채웁니다", self.fill))
        maker.addStretch()
        layout.addLayout(maker)
        guide = QLabel("한 줄이 하루입니다.  Day | 본문 | 본문   (예: 창 1-3,  시 18(상),  옵 1, 욘 1)")
        guide.setProperty("role", "secondary")
        layout.addWidget(guide)
        layout.addWidget(self.editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def fill(self) -> None:
        self.editor.setPlainText(generate(self.scope_combo.currentText(), self.days_input.value()))

    def values(self) -> tuple[str, str]:
        return self.name_input.text(), self.editor.toPlainText()

    def accept(self) -> None:
        try:
            if not self.name_input.text().strip():
                raise ValueError("통독표 이름을 적어 주세요")
            parse_plan(self.editor.toPlainText())
        except ValueError as error:
            QMessageBox.warning(self, "확인해 주세요", str(error))
            return
        super().accept()


class ReadingPlanPage(Page):
    def __init__(self, reading: ReadingRepository | None) -> None:
        super().__init__("성경통독표")
        self.reading = reading
        self._rows: list = []
        self.plan_combo = QComboBox()
        self.range_combo = QComboBox()  # blocks of days; 0 shows them all
        self._ranged_plan: int | None = None
        self.auto_check = QCheckBox(f"성경 본문에 {AUTO_SECONDS}초 이상 머물면 그 장을 자동으로 읽음 기록")
        self.auto_check.setToolTip("성경 화면이 앞에 보이거나 낭독이 재생 중일 때만 시간을 셉니다")
        self.auto_check.setChecked(True)
        self.sync_check = QCheckBox("다른 통독표에도 함께 기록")
        self.sync_check.setChecked(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.summary = QLabel()
        self.summary.setProperty("role", "secondary")

        self.body.addWidget(self.plan_combo)
        top = QHBoxLayout()
        for label, tip, action in (
            ("새 통독표", "통독표 만들기", self.new_plan), ("편집", "이름과 본문 고치기", self.edit_plan),
            ("복제", "기록 없이 같은 통독표 하나 더", self.copy_plan), ("삭제", "이 통독표 지우기", self.delete_plan),
            ("기록 초기화", "이 통독표의 읽음 표시 모두 지우기", self.reset_plan),
        ):
            top.addWidget(ghost_button(label, tip, action))
        top.addStretch()
        self.body.addLayout(top)

        self.table = _table(["Day"])
        self.table.cellClicked.connect(self._clicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        plan_page = QWidget()
        plan_layout = QVBoxLayout(plan_page)
        plan_layout.setContentsMargins(0, 8, 0, 0)
        tools = QHBoxLayout()
        tools.addWidget(self.range_combo)
        tools.addWidget(ghost_button("이어 읽기", "아직 다 읽지 않은 첫 Day로", self.show_next))
        tools.addWidget(ghost_button("되돌리기", "마지막에 표시한 읽음 취소", self.undo))
        tools.addWidget(self.sync_check)
        tools.addStretch()
        plan_layout.addLayout(tools)
        plan_layout.addWidget(self.auto_check)
        legend = QHBoxLayout()
        legend.setSpacing(3)
        legend.addWidget(QLabel("읽은 횟수"))
        for number, color in enumerate(COLORS, 1):
            chip = QLabel(str(number))
            chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chip.setFixedSize(22, 18)
            chip.setStyleSheet(f"background: {color}; color: #1F1F1D; border-radius: 3px;")
            legend.addWidget(chip)
        hint = QLabel("누르면 +1 · 오른쪽 단추로 고치기와 본문 열기")
        hint.setProperty("role", "secondary")
        legend.addSpacing(10)
        legend.addWidget(hint)
        legend.addStretch()
        plan_layout.addLayout(legend)
        plan_layout.addWidget(self.table, 1)
        bar = QHBoxLayout()
        bar.addWidget(self.progress, 1)
        bar.addWidget(self.summary)
        plan_layout.addLayout(bar)

        stats_page = QWidget()
        stats_layout = QVBoxLayout(stats_page)
        stats_layout.setContentsMargins(0, 8, 0, 0)
        self.totals = QLabel()
        self.totals.setProperty("role", "heading")
        self.totals.setWordWrap(True)
        self.plan_table = _table(["통독표", "진행", "읽은 장", "완독", "누적 읽기"])
        self.day_table = _table(["날짜", "읽은 횟수", "장 수", ""])
        stats_layout.addWidget(self.totals)
        stats_layout.addWidget(self.plan_table, 1)
        stats_layout.addWidget(QLabel("날짜별 읽기"))
        stats_layout.addWidget(self.day_table, 2)

        self.tabs = QTabWidget()
        self.tabs.addTab(plan_page, "통독표")
        self.tabs.addTab(stats_page, "통계")
        self.body.addWidget(self.tabs, 1)

        self.plan_combo.currentIndexChanged.connect(lambda _: self._show_plan())
        self.range_combo.currentIndexChanged.connect(lambda _: self._show_plan())
        self.tabs.currentChanged.connect(lambda _: self._show_stats())

    # -- showing -----------------------------------------------------------
    @property
    def plan(self):
        return self.plan_combo.currentData()

    def refresh(self, select: int | None = None) -> None:
        if self.reading is None:
            return
        wanted = select if select is not None else (self.plan.plan_id if self.plan else None)
        self.plan_combo.blockSignals(True)
        self.plan_combo.clear()
        for index, plan in enumerate(self.reading.plans()):
            self.plan_combo.addItem(plan.name, plan)
            if plan.plan_id == wanted:
                self.plan_combo.setCurrentIndex(index)
        self.plan_combo.blockSignals(False)
        self._show_plan()
        self._show_stats()

    def _next_day(self, counts: dict) -> int | None:
        """Position of the first day with something still unread."""
        for seq, cells in self._rows:
            if any(not counts.get((seq, number, index))
                   for number, cell in enumerate(cells) for index in range(len(cell.chapters))):
                return seq
        return None

    def _fill_ranges(self, plan_id: int, counts: dict) -> None:
        """Offer the plan's blocks of days; another plan opens where its reading stands."""
        days = len(self._rows)
        start = self.range_combo.currentData()
        if plan_id != self._ranged_plan:
            start = (self._next_day(counts) or 0) // _BLOCK * _BLOCK + 1
        self._ranged_plan = plan_id
        self.range_combo.blockSignals(True)
        self.range_combo.clear()
        self.range_combo.addItem("전체", 0)
        for first in range(1, days + 1, _BLOCK):
            self.range_combo.addItem(f"Day {first}–{min(first + _BLOCK - 1, days)}", first)
        self.range_combo.setCurrentIndex(max(self.range_combo.findData(start), 0))
        self.range_combo.blockSignals(False)

    def _show_plan(self) -> None:
        if self.reading is None:
            return
        position = self.table.verticalScrollBar().value()
        self.table.setRowCount(0)
        plan = self.plan
        if plan is None:
            self._rows = []
            self.progress.setValue(0)
            self.summary.setText("통독표가 없습니다. ‘새 통독표’로 만들어 주세요.")
            return
        self._rows = self.reading.rows(plan.plan_id)
        counts = self.reading.counts(plan.plan_id)
        self._fill_ranges(plan.plan_id, counts)
        width = max((len(cells) for _, cells in self._rows), default=1)
        self.table.setColumnCount(1 + width)
        self.table.setHorizontalHeaderLabels(["Day", *(f"읽기 {number}" for number in range(1, width + 1))])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 100)
        first, upcoming = self.range_combo.currentData(), self._next_day(counts)
        shown = self._rows[first - 1:first - 1 + _BLOCK] if first else self._rows
        for seq, cells in shown:
            line = self.table.rowCount()
            self.table.insertRow(line)
            self.table.setItem(line, 0, _item(f"▶ Day {seq + 1}" if seq == upcoming else f"Day {seq + 1}", True))
            for number, cell in enumerate(cells):
                read = [counts.get((seq, number, index), 0) for index in range(len(cell.chapters))]
                whole, most = min(read), max(read)
                done = sum(value > 0 for value in read)
                mark = f"  [{whole}]" if whole else f"  ({done}/{len(read)}장)" if most else ""
                item = _item(cell.text + mark, True)
                item.setData(_DATA, (seq, number))
                if whole or most:
                    item.setBackground(QBrush(QColor(COLORS[whole - 1])) if whole else _partly(done / len(read)))
                    item.setForeground(QBrush(_INK))
                    item.setToolTip("\n".join(
                        f"{BOOK_NAMES[c.book_id]} {c.chapter}장{_part_name(c.part)}: "
                        f"{f'{value}회' if value else '아직'}" for c, value in zip(cell.chapters, read)))
                self.table.setItem(line, 1 + number, item)
        self.table.verticalScrollBar().setValue(position)
        done = self.reading.progress(plan.plan_id)
        self.progress.setValue(round(1000 * done.done / done.total) if done.total else 0)
        rounds = f" · {done.rounds}회 완독" if done.rounds else ""
        self.summary.setText(f"{done.done:,} / {done.total:,}장{rounds}")

    def _show_stats(self) -> None:
        if self.reading is None or self.tabs.currentIndex() != 1:
            return
        days = self.reading.day_stats()
        today = date.today()
        read_days = {stat.day for stat in days}
        streak, when = 0, today
        if today.isoformat() not in read_days:
            when -= timedelta(days=1)  # today's reading may still come
        while when.isoformat() in read_days:
            streak, when = streak + 1, when - timedelta(days=1)
        now = next((stat for stat in days if stat.day == today.isoformat()), None)
        self.totals.setText(
            f"오늘 {now.times if now else 0}번 · {now.chapters if now else 0}장     연속 {streak}일     "
            f"읽은 날 {len(days)}일     모두 {sum(s.times for s in days)}번 · {sum(s.chapters for s in days):,}장"
        )
        plans = self.reading.plans()
        self.plan_table.setRowCount(len(plans))
        for line, plan in enumerate(plans):
            done = self.reading.progress(plan.plan_id)
            share = 100 * done.done / done.total if done.total else 0
            values = (plan.name, f"{share:.1f}%", f"{done.done:,} / {done.total:,}",
                      f"{done.rounds}회", f"{done.marks:,}장")
            for column, value in enumerate(values):
                self.plan_table.setItem(line, column, _item(value, column > 0))
        self.plan_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.plan_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        most = max((stat.chapters for stat in days), default=1)
        self.day_table.setRowCount(len(days))
        for line, stat in enumerate(days):
            weekday = _WEEKDAYS[date.fromisoformat(stat.day).weekday()]
            bar = "█" * max(1, round(30 * stat.chapters / most))
            for column, value in enumerate((f"{stat.day} ({weekday})", f"{stat.times}번", f"{stat.chapters}장", bar)):
                self.day_table.setItem(line, column, _item(value, column in (1, 2)))
        header = self.day_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

    def show_next(self) -> None:
        plan = self.plan
        if plan is None:
            return
        self.tabs.setCurrentIndex(0)
        self._ranged_plan = None  # open the block where the reading stands
        self._show_plan()
        for line in range(self.table.rowCount()):
            if self.table.item(line, 0).text().startswith("▶"):
                self.table.scrollToItem(self.table.item(line, 0), QAbstractItemView.ScrollHint.PositionAtCenter)
                return

    # -- recording ---------------------------------------------------------
    def _cell_at(self, line: int, column: int):
        item = self.table.item(line, column)
        return item.data(_DATA) if item else None

    def _clicked(self, line: int, column: int) -> None:
        place = self._cell_at(line, column)
        if place:
            self.reading.read_cell(self.plan.plan_id, *place, sync=self.sync_check.isChecked())
            self._show_plan()

    def set_count(self, seq: int, cell: int, count: int) -> None:
        self.reading.set_cell(self.plan.plan_id, seq, cell, count)
        self._show_plan()

    def open_passage(self, seq: int, cell: int) -> None:
        first = dict(self._rows)[seq][cell].chapters[0]
        self.place_requested.emit(first.book_id, first.chapter, 1)

    def undo(self) -> None:
        if self.reading is not None and self.reading.undo():
            self._show_plan()

    def _menu(self, position) -> None:
        index = self.table.indexAt(position)
        place = self._cell_at(index.row(), index.column()) if index.isValid() else None
        if not place:
            return
        menu = QMenu(self)
        menu.addAction("본문 열기", lambda: self.open_passage(*place))
        counts = menu.addMenu("읽은 횟수 고치기")
        for number in range(1, MAX_COUNT + 1):
            counts.addAction(f"{number}회", lambda number=number: self.set_count(*place, number))
        menu.addAction("읽음 표시 지우기", lambda: self.set_count(*place, 0))
        menu.exec(self.table.viewport().mapToGlobal(position))

    # -- plans -------------------------------------------------------------
    def _confirm(self, title: str, question: str) -> bool:
        return QMessageBox.question(self, title, question) == QMessageBox.StandardButton.Yes

    def new_plan(self) -> None:
        dialog = PlanDialog(self)
        if self.reading is not None and dialog.exec():
            self.refresh(self.reading.save(*dialog.values()))

    def edit_plan(self) -> None:
        plan = self.plan
        if plan is None:
            return
        dialog = PlanDialog(self, plan.name, self.reading.text(plan.plan_id))
        if dialog.exec():
            self.refresh(self.reading.save(*dialog.values(), plan_id=plan.plan_id))

    def copy_plan(self) -> None:
        plan = self.plan
        if plan is not None:
            self.refresh(self.reading.copy(plan.plan_id, f"{plan.name} 사본"))

    def delete_plan(self) -> None:
        plan = self.plan
        if plan and self._confirm("통독표 삭제", f"‘{plan.name}’ 통독표와 그 읽기 기록을 지울까요?"):
            self.reading.delete(plan.plan_id)
            self.refresh()

    def reset_plan(self) -> None:
        plan = self.plan
        if plan and self._confirm("기록 초기화", f"‘{plan.name}’의 읽음 표시를 모두 지울까요? 되돌릴 수 없습니다."):
            self.reading.reset(plan.plan_id)
            self.refresh()
