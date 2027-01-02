"""Desktop application entry point."""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from mybible.application.bible_reader import BibleReaderService
from mybible import links
from mybible.storage.data_location import locate
from mybible.storage.backup import BackupService
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.qt_repository import QTRepository
from mybible.storage.video_repository import VideoRepository
from mybible.storage.hymn_repository import HymnRepository
from mybible.storage.reading_repository import ReadingRepository
from mybible.storage.study_repository import StudyRepository
from mybible.application.qt import QTService
from mybible.application.drive_sync import DriveSync
from mybible.application.app_update import AppUpdater
from mybible.storage.google_drive import GoogleDrive, file_id_from_link
from mybible.storage.content_install import ContentInstaller
from mybible.storage.database import SQLiteDatabase
from mybible.storage.legacy import adopt_legacy_database
from mybible.ui.screens.main_window import MainWindow
from mybible.ui.screens.player import create_speech_engine
from mybible.ui.screens.web_view import prepare_web_view
from mybible.ui.themes import apply_theme


def _when_writable(step, attempts: int = 15, pause: float = 2.0) -> None:
    """Run ``step``, waiting while the database is read-only.

    A security program examining a new version can hold its writes for a while.
    """
    for attempt in range(1, attempts + 1):
        try:
            step()
            return
        except sqlite3.OperationalError as error:
            if "readonly" not in str(error) or attempt == attempts:
                raise
            time.sleep(pause)


def main() -> int:
    location = locate()
    paths = location.paths
    if location.blocked:
        application = QApplication(sys.argv)
        QMessageBox.critical(None, "MyBible", location.blocked)
        return 1
    paths.ensure_directories()
    prepare_web_view(paths.root / "webview2")  # before the application object
    if sys.platform == "win32":  # or the taskbar shows Python's icon when run from source
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MyBible")
    application = QApplication(sys.argv)
    application.setWindowIcon(QIcon(str(Path(__file__).parent / "ui" / "themes" / "icons" / "app.ico")))
    database = SQLiteDatabase(paths.database)
    adopt_legacy_database(database, paths.backups)
    try:
        _when_writable(database.migrate)
    except sqlite3.OperationalError as error:
        if "readonly" not in str(error):
            raise
        QMessageBox.warning(
            None, "MyBible",
            "데이터에 아직 쓸 수 없습니다. 보안 프로그램이 새 파일을 검사 중일 수 있습니다.\n"
            f"검사가 끝난 뒤 다시 실행해 주세요.\n\n{paths.database}",
        )
        return 1
    videos = VideoRepository(database)
    videos.seed()
    reading = ReadingRepository(database)
    reading.seed_examples()
    apply_theme(application, "light")
    qt_repository = QTRepository(database, paths.qt_markdown)
    backup = BackupService(database, paths.qt_markdown, paths.backups, paths.documents)
    drive = DriveSync(GoogleDrive(paths.google_client), database, backup, paths.qt_markdown, paths.documents,
                      paths.database.with_name("drive-state.json"))
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)), QTService(qt_repository), qt_repository, QSettings("MyBible", "MyBible"),
                        backup,
                        create_speech_engine(application), videos,
                        hymns=HymnRepository(database),
                        study=StudyRepository(database), documents=paths.documents,
                        reading=reading, drive=drive,
                        content=ContentInstaller(database, paths.backups, paths.google_client,
                                               default_source=file_id_from_link(links.BASE_DATA_ZIP)),
                        updater=AppUpdater(drive.drive, database, paths.root / "updates",
                                           default_source=links.UPDATE_INSTALLER_ID))
    window.show()
    if location.copied_from:
        QMessageBox.information(
            window, "데이터 위치",
            f"데이터를 설치 폴더로 복사했습니다.\n{paths.root}\n\n원래 데이터는 그대로 남아 있습니다.\n"
            f"{location.copied_from / 'data'}\n잘 보이는지 확인한 뒤 직접 지워도 됩니다.",
        )
    elif location.problem:
        QMessageBox.warning(window, "데이터 위치", f"{location.problem}\n지금은 {paths.root}를 사용합니다.")
    window.start()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
