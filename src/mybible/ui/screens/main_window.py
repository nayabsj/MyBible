"""Resizable three-panel application shell: navigation, Bible text, QT."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMainWindow, QMessageBox, QSplitter, QTabWidget, QVBoxLayout, QWidget

from mybible.application.bible_reader import BibleReaderService
from mybible.application.qt import QTService
from mybible.errors import BackupError
from mybible.storage.backup import BackupService
from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.qt_repository import QTRepository
from mybible.ui.components.verse_view import DEFAULT_FONT
from mybible.ui.screens.bible_install import BibleInstallWidget
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button
from mybible.ui.screens.qt_panel import QTPanel
from mybible.ui.themes import apply_theme


class MainWindow(QMainWindow):
    def __init__(
        self,
        bible_reader: BibleReaderService,
        bible_installer: BibleArchiveInstaller | None = None,
        qt_service: QTService | None = None,
        qt_repository: QTRepository | None = None,
        settings: QSettings | None = None,
        backup: BackupService | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("MyBible")
        self.setMinimumSize(960, 640)
        self.resize(1440, 900)
        self._bible_installer = bible_installer
        self._settings = settings
        self._backup = backup
        self.theme = "light"
        self.reader = BibleReaderWidget(
            bible_reader, linked_verses=qt_repository.linked_verses if qt_repository else None
        )
        self.qt_panel: QTPanel | None = None

        self.side_tabs = QTabWidget()
        if qt_service is not None and qt_repository is not None:
            self.qt_panel = QTPanel(qt_service, qt_repository, self.reader.format_reference, self.reader.verse_texts)
            self.side_tabs.addTab(self.qt_panel, "QT")
            self.reader.selection_changed.connect(self.qt_panel.editor.set_selection)
            self.reader.chapter_changed.connect(self.qt_panel.list.set_chapter)
            self.qt_panel.changed.connect(self.reader.refresh_links)
            self.qt_panel.editor.reference_activated.connect(
                lambda r: self.reader.go_to(r.book_id, r.chapter, r.verse, r.end_verse)
            )
            if self.reader.chapter is not None:
                self.qt_panel.list.set_chapter(self.reader.book_id, self.reader.chapter)
        resources = QLabel("찬송 · 연구 자료는 이후 단계에서 연결됩니다.")
        resources.setWordWrap(True)
        resources.setProperty("role", "secondary")
        resources.setAlignment(Qt.AlignmentFlag.AlignTop)
        resources.setContentsMargins(16, 16, 16, 16)
        self.side_tabs.addTab(resources, "자료")

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.reader)
        self.splitter.addWidget(self.side_tabs)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setSizes([1000, 440])
        player = QLabel("♫  성경 낭독과 찬송 재생은 이후 단계에서 지원합니다.")
        player.setProperty("role", "secondary")
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(player)
        self.setCentralWidget(central)

        self.navigator_button = ghost_button("☰", "성경 책/장 패널 접기·펼치기")
        self.side_button = ghost_button("QT 패널", "오른쪽 패널 접기·펼치기")
        self.wide_button = ghost_button("넓게 편집", "Full QT Editor: 본문과 편집기를 나란히 보기")
        self.theme_button = ghost_button("◐", "밝은/어두운 테마 전환", self.toggle_theme)
        for button in (self.navigator_button, self.side_button, self.wide_button):
            button.setCheckable(True)
        self.navigator_button.setChecked(True)
        self.side_button.setChecked(True)
        self.navigator_button.toggled.connect(self.reader.navigator.setVisible)
        self.side_button.toggled.connect(self.side_tabs.setVisible)
        self.wide_button.toggled.connect(self.set_full_editor)
        self.reader.toolbar.insertWidget(0, self.navigator_button)
        for button in (self.wide_button, self.side_button, self.theme_button):
            self.reader.view_toolbar.addWidget(button)
        self.wide_button.setVisible(self.qt_panel is not None)

        QShortcut(QKeySequence("Ctrl+L"), self, self._focus_search)
        if bible_installer is not None or backup is not None:
            data_menu = self.menuBar().addMenu("데이터")
            if bible_installer is not None:
                data_menu.addAction("성경 본문 설치…", self._open_bible_installer)
            if backup is not None:
                data_menu.addAction("백업 만들기…", self.choose_backup)
                data_menu.addAction("백업에서 복원…", self.choose_restore)
        if self.qt_panel is not None:
            menu = self.menuBar().addMenu("QT")
            menu.addAction("Quick QT", self.open_quick_qt)
            menu.addAction("Full QT Editor", self.open_full_editor)
            new_action = menu.addAction("새 QT", self.new_qt)
            new_action.setShortcut(QKeySequence("Ctrl+N"))
            menu.addAction("Markdown 가져오기…", self.qt_panel.choose_import)
        self._restore_settings()

    # -- QT ---------------------------------------------------------------
    def open_quick_qt(self) -> None:
        self.wide_button.setChecked(False)
        self._show_qt()

    def open_full_editor(self) -> None:
        self._show_qt()
        self.wide_button.setChecked(True)

    def new_qt(self) -> None:
        self._show_qt()
        self.qt_panel.new_qt()

    def set_full_editor(self, full: bool) -> None:
        """Widen the same editor in place so the draft is never recreated."""
        if self.qt_panel is None:
            return
        if full:
            self._show_qt()
        self.qt_panel.set_wide(full)
        width = max(self.splitter.width(), 900)
        side = width * 55 // 100 if full else width * 30 // 100
        self.splitter.setSizes([width - side, side])

    def _show_qt(self) -> None:
        self.side_button.setChecked(True)
        self.side_tabs.setCurrentWidget(self.qt_panel)
        self.qt_panel.editor.markdown_input.setFocus()

    # -- backup ---------------------------------------------------------------
    def choose_backup(self) -> None:
        suggested = self._backup.backup_dir / "mybible-backup.zip"
        filename, _ = QFileDialog.getSaveFileName(self, "백업 저장", str(suggested), "ZIP files (*.zip)")
        if not filename:
            return
        try:
            info = self._backup.create(Path(filename))
        except BackupError as error:
            QMessageBox.warning(self, "백업 실패", str(error))
            return
        warning = f"\n주의: 원본 파일이 없는 QT {len(info.missing)}개는 포함되지 않았습니다." if info.missing else ""
        QMessageBox.information(self, "백업 완료", f"QT {info.qts}개와 데이터베이스를 저장했습니다.\n{info.path}{warning}")

    def choose_restore(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "복원할 백업 선택", str(self._backup.backup_dir), "ZIP files (*.zip)"
        )
        if not filename:
            return
        answer = QMessageBox.question(
            self, "백업에서 복원",
            "현재 데이터를 선택한 백업의 내용으로 바꿉니다.\n현재 데이터는 먼저 따로 백업합니다. 계속할까요?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.restore_backup(Path(filename))

    def restore_backup(self, path: Path) -> bool:
        if self.qt_panel is not None and not self.qt_panel.editor.confirm_discard():
            return False
        try:
            report = self._backup.restore(path)
        except BackupError as error:
            QMessageBox.warning(self, "복원 실패", str(error))
            return False
        if self.qt_panel is not None:
            self.qt_panel.editor.new_document()
            self.qt_panel.list.refresh()
        self.reader.reload()
        self.statusBar().showMessage(f"복원 완료: QT {report.qts}개. 이전 데이터: {report.previous}")
        return True

    def _auto_backup(self) -> None:
        if self._backup is None:
            return
        try:
            self._backup.auto_backup()
        except BackupError as error:
            QMessageBox.warning(self, "자동 백업 실패", str(error))

    # -- appearance and settings -------------------------------------------
    def toggle_theme(self) -> None:
        self.set_theme("dark" if self.theme == "light" else "light")

    def set_theme(self, theme: str) -> None:
        self.theme = theme
        apply_theme(QApplication.instance(), theme)
        self.reader.verse_list.set_theme(theme)

    def _focus_search(self) -> None:
        self.reader.search_input.setFocus()
        self.reader.search_input.selectAll()

    def _restore_settings(self) -> None:
        settings = self._settings
        if settings is None:
            return
        self.set_theme("dark" if settings.value("theme") == "dark" else "light")
        self.reader.verse_list.set_font_size(int(settings.value("font_size", DEFAULT_FONT)))
        for key, widget in self._persisted_splitters():
            state = settings.value(key)
            if state:
                widget.restoreState(state)
        book_id, chapter = settings.value("book_id"), settings.value("chapter")
        if book_id and chapter:
            self.reader.go_to(book_id, int(chapter))

    def _save_settings(self) -> None:
        settings = self._settings
        if settings is None:
            return
        settings.setValue("theme", self.theme)
        settings.setValue("font_size", self.reader.verse_list.font_size)
        if not self.wide_button.isChecked():
            for key, widget in self._persisted_splitters():
                settings.setValue(key, widget.saveState())
        if self.reader.chapter is not None:
            settings.setValue("book_id", self.reader.book_id)
            settings.setValue("chapter", self.reader.chapter)

    def _persisted_splitters(self):
        yield "splitter/main", self.splitter
        yield "splitter/reader", self.reader.splitter
        if self.qt_panel is not None:
            yield "splitter/qt", self.qt_panel.splitter

    def closeEvent(self, event) -> None:
        if self.qt_panel is not None and not self.qt_panel.editor.confirm_discard():
            event.ignore()
            return
        self._save_settings()
        self._auto_backup()
        super().closeEvent(event)

    def _open_bible_installer(self) -> None:
        if self._bible_installer is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("성경 본문 설치")
        dialog.resize(620, 360)
        widget = BibleInstallWidget(self._bible_installer, dialog)
        widget.installed.connect(self.reader.reload)
        layout = QVBoxLayout(dialog)
        layout.addWidget(widget)
        dialog.exec()
