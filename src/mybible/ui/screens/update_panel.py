"""Questions for updating the app, and for publishing a new version.

The menu does not offer publishing: new versions are uploaded on Drive's own page.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QInputDialog, QMessageBox, QProgressDialog, QWidget,
)

from mybible.application.app_update import AppUpdater, Release
from mybible.errors import DriveError, DriveLoginRequired
from mybible.ui.screens.drive_panel import DriveController


def _launch(installer: Path) -> None:
    subprocess.Popen([str(installer)])


class UpdateController(QObject):
    _progress = Signal(int, int)

    def __init__(
        self, window: QWidget, updater: AppUpdater, drive: DriveController,
        *, installed: bool | None = None, launch: Callable[[Path], object] = _launch,
    ) -> None:
        super().__init__(window)
        self._window, self.updater, self._drive = window, updater, drive
        # Running from source there is nothing an installer could replace.
        self.installed = getattr(sys, "frozen", False) if installed is None else installed
        self._launch = launch
        self._waiting: QProgressDialog | None = None
        self._progress.connect(self._show_progress)

    # -- progress ----------------------------------------------------------
    def _wait(self, text: str) -> None:
        self._waiting = QProgressDialog(text, "", 0, 100, self._window)
        self._waiting.setWindowTitle("MyBible 업데이트")
        self._waiting.setCancelButton(None)
        self._waiting.setWindowModality(Qt.WindowModality.WindowModal)
        self._waiting.setMinimumDuration(0)
        self._waiting.setValue(0)

    def _show_progress(self, done: int, total: int) -> None:
        if self._waiting is not None and total:
            self._waiting.setValue(min(99, done * 100 // total))

    def _done_waiting(self) -> None:
        if self._waiting is not None:
            self._waiting.close()
            self._waiting.deleteLater()
            self._waiting = None

    # -- looking for a new version ----------------------------------------------
    def on_start(self, then: Callable[[], object]) -> None:
        """Offer a newer version, then carry on with ``then``."""
        signed = self.updater.drive.signed_in
        if not (self.installed and signed and self.updater.source()) or self._drive.busy:
            then()
            return

        def done(release: Release | None, error) -> None:
            if isinstance(error, DriveLoginRequired) or release is None or not self._offer(release):
                then()  # problems are left to the checks that follow

        self._drive._run(self.updater.check, done)

    def check_now(self) -> None:
        if self._drive.busy:
            return
        if not self.updater.drive.signed_in:
            QMessageBox.information(self._window, "업데이트", "먼저 구글 드라이브에 로그인해 주세요.")
            return
        if not self.updater.source():
            link, accepted = QInputDialog.getText(self._window, "업데이트", "전달받은 설치 파일의 드라이브 링크:")
            if not accepted:
                return
            if not self.updater.set_source(link):
                QMessageBox.warning(self._window, "업데이트", "드라이브 파일 링크가 아닙니다.")
                return

        def done(release: Release | None, error) -> None:
            if error is not None:
                if "(404)" in str(error):
                    self.updater.forget_source()
                    error = DriveError(
                        "설치 파일을 찾을 수 없습니다. 링크가 맞는지, 로그인한 계정에 공유됐는지 확인해 주세요.\n"
                        "저장한 링크는 지웠습니다. 다시 누르면 새로 넣을 수 있습니다."
                    )
                self._drive._fail("업데이트 확인 실패", error)
            elif release is None:
                QMessageBox.information(self._window, "업데이트", "최신 버전입니다.")
            elif not self.installed:
                QMessageBox.information(
                    self._window, "업데이트", f"새 버전 {release.version}이 있습니다. 설치된 앱에서 업데이트하세요.",
                )
            else:
                self._offer(release)

        self._drive._run(self.updater.check, done)

    def _offer(self, release: Release) -> bool:
        answer = QMessageBox.question(
            self._window, "새 버전",
            f"새 버전 {release.version}이 있습니다 (현재 {self.updater.current}, 약 {release.size // 1_000_000}MB).\n"
            "받아서 설치할까요? 앱이 닫히고 설치 화면이 열립니다. 노트와 설정은 그대로입니다.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self._wait("새 버전을 받는 중…")

        def done(installer: Path | None, error) -> None:
            self._done_waiting()
            if error is not None:
                self._drive._fail("업데이트 실패", error)
            elif self._window.close():  # unsaved notes are asked about first
                self._launch(installer)
                QApplication.quit()

        self._drive._run(lambda: self.updater.download(release, self._progress.emit), done)
        return True

    # -- the administrator -------------------------------------------------------
    def publish(self) -> None:
        if self._drive.busy:
            return
        if not self.updater.drive.signed_in:
            QMessageBox.information(self._window, "새 버전 배포", "먼저 구글 드라이브에 로그인해 주세요.")
            return
        filename, _ = QFileDialog.getOpenFileName(
            self._window, "배포할 설치 파일", "", "MyBible 설치 파일 (MyBible-Setup-*.exe)"
        )
        if not filename:
            return
        self._wait("설치 파일을 올리는 중… 몇 분 걸릴 수 있습니다.")

        def done(result, error) -> None:
            self._done_waiting()
            if error is not None:
                self._drive._fail("배포 실패", error)
                return
            file_id, version = result
            link = f"https://drive.google.com/file/d/{file_id}/view"
            QApplication.clipboard().setText(link)
            QMessageBox.information(
                self._window, "배포 완료",
                f"{version} 버전을 올렸습니다.\n처음 한 번만 드라이브의 MyBible 폴더에 있는 MyBible-Setup.exe를 "
                f"가족에게 '뷰어'로 공유해 주세요.\n\n링크(복사됨): {link}",
            )

        self._drive._run(lambda: self.updater.publish(Path(filename), self._progress.emit), done)
