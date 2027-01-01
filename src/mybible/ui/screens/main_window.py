"""Resizable three-panel application shell: navigation, Bible text, QT."""

from __future__ import annotations

import zipfile
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QActionGroup, QKeySequence, QShortcut
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMainWindow, QMessageBox, QSplitter, QTabWidget, QVBoxLayout, QWidget

from mybible.application.bible_reader import BibleReaderService
from mybible.application.qt import QTService
from mybible.errors import BackupError, BibleImportValidationError
from mybible.storage.backup import BackupService
from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.hymn_repository import HymnRepository
from mybible.storage.qt_repository import QTRepository
from mybible.storage.video_repository import VideoRepository
from mybible.ui.components.verse_view import DEFAULT_FONT
from mybible.ui.screens.bible_install import BibleInstallWidget
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button
from mybible.ui.screens.hymn_panel import HymnPanel
from mybible.ui.screens.markdown_web_editor import MarkdownWebEditor
from mybible.ui.screens.player import BiblePlayer
from mybible.ui.screens.video_manager import VideoManagerDialog
from mybible.ui.screens.qt_panel import QTPanel
from mybible.ui.screens.video_player import VideoPlayer, create_web_view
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
        speech: QTextToSpeech | None = None,
        videos: VideoRepository | None = None,
        view_factory=create_web_view,
        hymns: HymnRepository | None = None,
    ) -> None:
        super().__init__()
        if qt_service is not None:
            MarkdownWebEditor.prepare(self)
        self.setWindowTitle("MyBible")
        self.setMinimumSize(960, 640)
        self.resize(1440, 900)
        self._bible_installer = bible_installer
        self._settings = settings
        self._backup = backup
        self._videos = videos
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
            self.qt_panel.editor.full_requested.connect(self.open_full_editor)
            self.qt_panel.editor.back_requested.connect(self.open_quick_qt)
            self.qt_panel.changed.connect(self.reader.refresh_links)
            self.qt_panel.editor.reference_activated.connect(self._show_passage)
            if self.reader.chapter is not None:
                self.qt_panel.list.set_chapter(self.reader.book_id, self.reader.chapter)
        self.hymn_panel: HymnPanel | None = None
        if hymns is not None:
            self.hymn_panel = HymnPanel(hymns, view_factory, before_play=self._stop_bible_audio)
            self.side_tabs.addTab(self.hymn_panel, "찬송")
        resources = QLabel("연구 자료는 이후 단계에서 연결됩니다.")
        resources.setWordWrap(True)
        resources.setProperty("role", "secondary")
        resources.setAlignment(Qt.AlignmentFlag.AlignTop)
        resources.setContentsMargins(16, 16, 16, 16)
        self.side_tabs.addTab(resources, "자료")

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.reader)
        self.side_column = QWidget()
        side_layout = QVBoxLayout(self.side_column)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.addWidget(self.side_tabs, 1)
        self.splitter.addWidget(self.side_column)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setSizes([1000, 440])
        self.player = BiblePlayer(self.reader, speech)
        self.player.play_button.clicked.connect(lambda _=False: self._stop_hymn())
        self.video: VideoPlayer | None = None
        if videos is not None:
            self.video = VideoPlayer(self.reader, videos, view_factory, before_play=self._before_video)
            side_layout.addWidget(self.video.screen)
        if self.hymn_panel is not None:
            side_layout.addWidget(self.hymn_panel.screen)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.splitter, 1)
        if self.video is not None:
            layout.addWidget(self.video)
        layout.addWidget(self.player)
        self.setCentralWidget(central)

        self.navigator_button = ghost_button("☰", "성경 책/장 패널 접기·펼치기")
        self.side_button = ghost_button("QT 패널", "오른쪽 패널 접기·펼치기")
        self.wide_button = ghost_button("넓게 편집", "Full QT Editor: 창 전체에서 서식 편집")
        self.theme_button = ghost_button("◐", "밝은/어두운 테마 전환", self.toggle_theme)
        for button in (self.navigator_button, self.side_button, self.wide_button):
            button.setCheckable(True)
        self.navigator_button.setChecked(True)
        self.side_button.setChecked(True)
        self.navigator_button.toggled.connect(self.reader.navigator.setVisible)
        self.side_button.toggled.connect(self._show_side)
        self.wide_button.toggled.connect(self.set_full_editor)
        self.reader.toolbar.insertWidget(0, self.navigator_button)
        for button in (self.wide_button, self.side_button, self.theme_button):
            self.reader.view_toolbar.addWidget(button)
        self.wide_button.setVisible(self.qt_panel is not None)

        QShortcut(QKeySequence("Ctrl+L"), self, self._focus_search)
        QShortcut(QKeySequence("Ctrl+P"), self, self.toggle_narration)
        if self.qt_panel is not None:
            menu = self.menuBar().addMenu("QT")
            menu.addAction("Quick QT", self.open_quick_qt)
            menu.addAction("Full QT Editor", self.open_full_editor)
            new_action = menu.addAction("새 QT", self.new_qt)
            new_action.setShortcut(QKeySequence("Ctrl+N"))
            menu.addAction("Markdown 가져오기…", self.qt_panel.choose_import)
        self._build_settings_menu()
        self.set_narration("youtube" if self.video is not None else "windows")
        self._restore_settings()

    def _build_settings_menu(self) -> None:
        settings_menu = self.menuBar().addMenu("설정")
        narration = settings_menu.addMenu("낭독 방식")
        group = QActionGroup(self)
        self.narration_actions = {}
        for source, label in (("youtube", "YouTube (기본)"), ("windows", "Windows 음성 합성")):
            action = narration.addAction(label, lambda source=source: self.set_narration(source))
            action.setCheckable(True)
            action.setEnabled(source != "youtube" or self.video is not None)
            group.addAction(action)
            self.narration_actions[source] = action
        if self.video is not None:
            settings_menu.addAction("낭독 영상 연결…", self.open_video_manager)
        if self._bible_installer is None and self._backup is None:
            return
        data_menu = settings_menu.addMenu("데이터")
        if self._bible_installer is not None:
            data_menu.addAction("성경 본문 설치…", self._open_bible_installer)
            data_menu.addAction("KJV 본문 설치…", self.choose_kjv)
            data_menu.addAction("NIV (1984) 본문 설치…", self.choose_niv)
            data_menu.addAction("현대인의 성경(KLB) 본문 설치…", self.choose_klb)
            data_menu.addAction("현대인의 성경 각주 설치…", self.choose_klb_notes)
            data_menu.addAction("현대어성경 본문 설치…", self.choose_hdb)
            data_menu.addAction("표준새번역 본문 설치…", self.choose_nksv)
            data_menu.addAction("쉬운성경 본문 설치…", self.choose_easy)
            data_menu.addAction("바른성경 본문 설치…", self.choose_barun)
        if self._backup is not None:
            data_menu.addAction("백업 만들기…", self.choose_backup)
            data_menu.addAction("백업에서 복원…", self.choose_restore)

    # -- narration -------------------------------------------------------------
    def set_narration(self, source: str) -> None:
        if self.video is None:
            source = "windows"
        elif source != "windows":
            source = "youtube"
        self.stop_narration()
        self.narration = source
        self.narration_actions[source].setChecked(True)
        self.player.setVisible(source == "windows")
        if self.video is not None:
            self.video.setVisible(source == "youtube")

    def open_video_manager(self) -> None:
        self.stop_narration()
        VideoManagerDialog(self.reader, self._videos, self).exec()
        self.video.refresh()

    # Only one thing is heard at a time.
    def _stop_bible_audio(self) -> None:
        self.player.stop()
        if self.video is not None:
            self.video.stop()

    def _before_video(self) -> None:
        self.player.stop()
        self._stop_hymn()

    def _stop_hymn(self) -> None:
        if self.hymn_panel is not None:
            self.hymn_panel.stop()

    def toggle_narration(self) -> None:
        if self.wide_button.isChecked():
            return  # the player is hidden in the full editor
        self._stop_hymn()
        (self.video if self.narration == "youtube" else self.player).toggle()

    def stop_narration(self) -> None:
        self._stop_hymn()
        self.player.stop()
        if self.video is not None:
            self.video.stop()

    def _show_side(self, visible: bool) -> None:
        if not visible and self.video is not None:
            self.video.stop()  # a hidden video must not keep playing
        self.side_column.setVisible(visible)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() and getattr(self, "video", None):
            self.video.stop()
        super().changeEvent(event)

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
        """Give the whole window to the same editor, so the draft is never recreated."""
        if self.qt_panel is None:
            return
        if full:
            self._show_qt()
            self.stop_narration()  # hidden players must not keep playing
        self.qt_panel.set_wide(full)
        self.reader.setVisible(not full)
        self.side_tabs.tabBar().setVisible(not full)
        self.player.setVisible(not full and self.narration == "windows")
        if self.video is not None:
            self.video.setVisible(not full and self.narration == "youtube")

    def _show_passage(self, reference) -> None:
        self.wide_button.setChecked(False)
        self.reader.go_to(reference.book_id, reference.chapter, reference.verse, reference.end_verse)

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
        QMessageBox.information(self, "백업 완료", f"QT {info.qts}개와 개인 데이터를 저장했습니다. 성경 본문 같은 기본 데이터는 포함되지 않습니다.\n{info.path}{warning}")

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
        self.stop_narration()
        try:
            report = self._backup.restore(path)
        except BackupError as error:
            QMessageBox.warning(self, "복원 실패", str(error))
            return False
        if self.qt_panel is not None:
            self.qt_panel.editor.new_document()
            self.qt_panel.list.refresh()
        self.reader.reload()
        if self.video is not None:
            self.video.refresh()
        if self.hymn_panel is not None:
            self.hymn_panel.refresh()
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
        if self.qt_panel is not None:
            self.qt_panel.editor.set_theme(theme)

    def _focus_search(self) -> None:
        self.wide_button.setChecked(False)
        self.reader.search_input.setFocus()
        self.reader.search_input.selectAll()

    def _restore_settings(self) -> None:
        settings = self._settings
        if settings is None:
            return
        self.set_theme("dark" if settings.value("theme") == "dark" else "light")
        self.reader.verse_list.set_font_size(int(settings.value("font_size", DEFAULT_FONT)))
        self.set_narration(settings.value("speech/source", "youtube"))
        self.player.rate_combo.setCurrentIndex(int(settings.value("speech/rate", 1)))
        self.player.continue_check.setChecked(settings.value("speech/continue") in (True, "true"))
        if self.video is not None:
            self.video.continue_check.setChecked(settings.value("video/continue", True) in (True, "true"))
        for key, widget in self._persisted_splitters():
            state = settings.value(key)
            if state:
                widget.restoreState(state)
        combo = self.reader.translation_combo
        combo.setCurrentIndex(max(combo.findData(settings.value("reader/translation")), 0))
        self.reader.set_parallel_translation(settings.value("reader/parallel_translation"))
        self.reader.notes_button.setChecked(settings.value("reader/notes") in (True, "true"))
        self.reader.parallel_button.setChecked(settings.value("reader/parallel") in (True, "true"))
        book_id, chapter = settings.value("book_id"), settings.value("chapter")
        if book_id and chapter:
            self.reader.go_to(book_id, int(chapter))

    def _save_settings(self) -> None:
        settings = self._settings
        if settings is None:
            return
        settings.setValue("theme", self.theme)
        settings.setValue("speech/source", self.narration)
        if self.video is not None:
            settings.setValue("video/continue", self.video.continue_check.isChecked())
        settings.setValue("speech/rate", self.player.rate_combo.currentIndex())
        settings.setValue("speech/continue", self.player.continue_check.isChecked())
        settings.setValue("font_size", self.reader.verse_list.font_size)
        if not self.wide_button.isChecked():
            for key, widget in self._persisted_splitters():
                settings.setValue(key, widget.saveState())
        settings.setValue("reader/translation", self.reader.translation_combo.currentData())
        settings.setValue("reader/parallel", self.reader.parallel_button.isChecked())
        settings.setValue("reader/notes", self.reader.notes_button.isChecked())
        settings.setValue("reader/parallel_translation", self.reader.parallel_combo.currentData())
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
        self.stop_narration()
        self._save_settings()
        self._auto_backup()
        super().closeEvent(event)

    def choose_kjv(self) -> None:
        self._choose_text("KJV", self.install_kjv)

    def choose_niv(self) -> None:
        self._choose_text("NIV", self.install_niv)

    def choose_klb(self) -> None:
        self._choose_text("현대인의 성경", self.install_klb, "압축 파일 (*.zip)")

    def choose_hdb(self) -> None:
        self._choose_text("현대어성경", self.install_hdb)

    def choose_nksv(self) -> None:
        self._choose_text("표준새번역", self.install_nksv)

    def choose_easy(self) -> None:
        self._choose_text("쉬운성경", self.install_easy)

    def choose_barun(self) -> None:
        self._choose_text("바른성경", self.install_barun)

    def choose_klb_notes(self) -> None:
        self._choose_text("현대인의 성경 각주", self.install_klb_notes, "각주 파일 (*.tsv)")

    def _choose_text(self, name: str, install, files: str = "텍스트 파일 (*.txt)") -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"{name} 파일 선택", "", files)
        if path:
            install(Path(path))

    def install_kjv(self, path: Path) -> bool:
        return self._install_text("KJV", self._bible_installer.install_kjv, path)

    def install_niv(self, path: Path) -> bool:
        return self._install_text("NIV", self._bible_installer.install_niv, path)

    def install_klb(self, path: Path) -> bool:
        return self._install_text("현대인의 성경", self._bible_installer.install_klb, path)

    def install_hdb(self, path: Path) -> bool:
        return self._install_text("현대어성경", self._bible_installer.install_hdb, path)

    def install_nksv(self, path: Path) -> bool:
        return self._install_text("표준새번역", self._bible_installer.install_nksv, path)

    def install_easy(self, path: Path) -> bool:
        return self._install_text("쉬운성경", self._bible_installer.install_easy, path)

    def install_barun(self, path: Path) -> bool:
        return self._install_text("바른성경", self._bible_installer.install_barun, path)

    def install_klb_notes(self, path: Path) -> bool:
        try:
            count = self._bible_installer.install_klb_notes(path)
        except (BibleImportValidationError, OSError, UnicodeDecodeError) as error:
            QMessageBox.warning(self, "각주 설치 실패", str(error))
            return False
        self.reader.reload()
        self.statusBar().showMessage(f"현대인의 성경 각주 {count:,}개를 설치했습니다. ‘각주’ 버튼으로 볼 수 있습니다.")
        return True

    def _install_text(self, name: str, install, path: Path) -> bool:
        try:
            report = install(path)
        except (BibleImportValidationError, OSError, UnicodeDecodeError, zipfile.BadZipFile) as error:
            QMessageBox.warning(self, f"{name} 설치 실패", str(error))
            return False
        self.stop_narration()
        self.reader.reload()
        self.statusBar().showMessage(f"{name} {report.verses:,}절을 설치했습니다. ‘대조 보기’로 함께 볼 수 있습니다.")
        return True

    def _open_bible_installer(self) -> None:
        if self._bible_installer is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("성경 본문 설치")
        dialog.resize(620, 360)
        widget = BibleInstallWidget(self._bible_installer, dialog)
        widget.installed.connect(self.stop_narration)
        widget.installed.connect(self.reader.reload)
        layout = QVBoxLayout(dialog)
        layout.addWidget(widget)
        dialog.exec()
