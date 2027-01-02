"""The Google Drive menu and its questions, kept apart from the main window.

Calls to Google run on a worker thread so the window stays responsive; only
the upload on exit waits, because the window is going away.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from threading import Event, Thread
from typing import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QDialog, QLabel, QMenu, QMessageBox, QProgressBar, QProgressDialog, QVBoxLayout, QWidget,
)

from mybible.application.drive_sync import CONFLICT, DOWNLOAD, NOTHING, UPLOAD, Check, DriveSync
from mybible.errors import DriveLoginRequired, MyBibleError
from mybible.storage.google_drive import DriveFile

_ERRORS = (MyBibleError, OSError, sqlite3.Error, ValueError, KeyError)


def _when(remote: DriveFile) -> str:
    try:
        stamp = datetime.fromisoformat(remote.created.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return "시각 알 수 없음"
    device = remote.properties.get("device", "")
    return f"{stamp:%Y-%m-%d %H:%M}" + (f" · {device}" if device else "")


class _ExitNotice(QDialog):
    """Shown while closing; it cannot be dismissed, and blocks the window behind."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint | Qt.WindowType.WindowTitleHint)
        self.setWindowTitle("MyBible 종료 중")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.text = "구글 드라이브를 확인하는 중…"
        self.label = QLabel(self.text)
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        layout.addWidget(self.label)
        layout.addWidget(bar)
        self.setMinimumWidth(320)

    def refresh(self) -> None:
        self.label.setText(self.text)  # the worker only sets the words

    def reject(self) -> None:  # Esc must not suggest that the upload stopped
        pass


class DriveController(QObject):
    _finished = Signal(object, object, object)  # done callback, result, error

    def __init__(
        self, window: QWidget, sync: DriveSync, menu: QMenu, settings, restore: Callable[[object], bool],
        notify: Callable[[str], object],
    ) -> None:
        super().__init__(window)
        self._window, self.sync, self._settings = window, sync, settings
        self._restore, self._notify = restore, notify
        self.busy = False
        self._finished.connect(self._deliver)

        drive = menu.addMenu("구글 드라이브")
        self.login_action = drive.addAction("로그인…", self.sign_in)
        self.upload_action = drive.addAction("지금 드라이브에 올리기", self.upload_now)
        self.download_action = drive.addAction("드라이브에서 받기…", self.download_now)
        drive.addSeparator()
        self.auto_action = drive.addAction("자동 백업 (시작·종료할 때)")
        self.auto_action.setCheckable(True)
        self.auto_action.setChecked(settings is None or settings.value("drive/auto", True, bool))
        self.auto_action.toggled.connect(self._keep_auto)
        self.logout_action = drive.addAction("로그아웃", self.sign_out)
        drive.aboutToShow.connect(self.refresh_menu)

    def refresh_menu(self) -> None:
        signed = self.sync.drive.signed_in
        self.login_action.setVisible(not signed)
        for action in (self.upload_action, self.download_action, self.logout_action):
            action.setEnabled(signed and not self.busy)

    def _keep_auto(self, on: bool) -> None:
        if self._settings is not None:
            self._settings.setValue("drive/auto", on)

    # -- running off the UI thread ------------------------------------------
    def _run(self, work: Callable[[], object], done: Callable[[object, Exception | None], None]) -> None:
        self.busy = True

        def job() -> None:
            try:
                result, error = work(), None
            except _ERRORS as failure:
                result, error = None, failure
            try:
                self._finished.emit(done, result, error)
            except RuntimeError:
                pass  # the window was closed meanwhile

        Thread(target=job, daemon=True).start()

    def _deliver(self, done, result, error) -> None:
        self.busy = False
        done(result, error)

    def _fail(self, title: str, error: Exception) -> None:
        if isinstance(error, DriveLoginRequired):
            answer = QMessageBox.question(self._window, title, f"{error}\n지금 로그인할까요?")
            if answer == QMessageBox.StandardButton.Yes:
                self.sign_in()
            return
        QMessageBox.warning(self._window, title, str(error))

    # -- sign-in ----------------------------------------------------------
    def sign_in(self) -> None:
        if not self.sync.drive.configured:
            QMessageBox.information(
                self._window, "구글 드라이브",
                f"Google 클라이언트 파일이 필요합니다.\n{self.sync.drive.client_file}",
            )
            return
        if self.busy:
            return
        cancel = Event()
        waiting = QProgressDialog("브라우저에서 Google 로그인을 마쳐 주세요.", "취소", 0, 0, self._window)
        waiting.setWindowTitle("구글 드라이브")
        waiting.setWindowModality(Qt.WindowModality.WindowModal)
        waiting.setMinimumDuration(0)
        waiting.canceled.connect(cancel.set)
        waiting.show()

        def done(_, error) -> None:
            waiting.canceled.disconnect(cancel.set)
            waiting.close()
            waiting.deleteLater()
            if error is None:
                self._notify("구글 드라이브에 로그인했습니다.")
                self.check_now(quiet=False)
            elif not cancel.is_set():
                QMessageBox.warning(self._window, "로그인 실패", str(error))

        self._run(lambda: self.sync.drive.sign_in(cancel), done)

    def sign_out(self) -> None:
        answer = QMessageBox.question(
            self._window, "구글 드라이브 로그아웃", "이 PC의 로그인을 지웁니다. 드라이브의 파일은 그대로 남습니다.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run(self.sync.sign_out, lambda _, error: self._fail("로그아웃", error) if error
                      else self._notify("로그아웃했습니다."))

    # -- exchanging data ------------------------------------------------------
    def on_start(self, content=None, update: Callable[[str], object] | None = None) -> None:
        """Look for newer base data, then for a newer copy of the user's own."""
        if not self.sync.drive.signed_in:
            return
        source = content.source() if content is not None else None
        if source is None or update is None or self.busy:
            self._check_own()
            return
        file_id, installed = source

        def done(modified, error) -> None:
            if error is None and modified != installed:
                answer = QMessageBox.question(
                    self._window, "기본 데이터",
                    "새 기본 데이터(성경 본문·찬송)가 있습니다. 받을까요?\n노트와 형광펜은 그대로입니다.",
                )
                if answer == QMessageBox.StandardButton.Yes:
                    update(file_id)
            elif isinstance(error, DriveLoginRequired):
                self._fail("구글 드라이브", error)
                return
            self._check_own()

        self._run(lambda: self.sync.drive.shared_modified(file_id), done)

    def _check_own(self) -> None:
        if self.auto_action.isChecked() and self.sync.drive.signed_in:
            self.check_now(quiet=True)

    def check_now(self, quiet: bool) -> None:
        """Compare with Drive and do the safe thing, asking where data would be replaced."""
        if self.busy:
            return

        def done(check: Check | None, error) -> None:
            if error is not None:
                if quiet and not isinstance(error, DriveLoginRequired):
                    self._notify(str(error))
                else:
                    self._fail("구글 드라이브", error)
            elif check.action == UPLOAD:
                self.upload_now()
            elif check.action == DOWNLOAD:
                self._offer_download(check.remote)
            elif check.action == CONFLICT:
                self._ask_conflict(check.remote)
            elif not quiet:
                self._notify("드라이브와 같습니다.")

        self._run(self.sync.check, done)

    def upload_now(self) -> None:
        if self.busy:
            return
        self._run(self.sync.upload, lambda _, error: self._fail("올리기 실패", error) if error
                  else self._notify("드라이브에 올렸습니다."))

    def download_now(self) -> None:
        if self.busy:
            return

        def done(check: Check | None, error) -> None:
            if error is not None:
                self._fail("받기 실패", error)
            elif check.remote is None:
                QMessageBox.information(self._window, "구글 드라이브", "드라이브에 백업이 아직 없습니다.")
            elif check.action == NOTHING and check.remote.properties.get("fingerprint") == check.local:
                QMessageBox.information(self._window, "구글 드라이브", "이 PC의 데이터가 드라이브와 같습니다.")
            else:
                self._offer_download(check.remote)

        self._run(self.sync.check, done)

    def _offer_download(self, remote: DriveFile) -> None:
        answer = QMessageBox.question(
            self._window, "드라이브에서 받기",
            f"드라이브에 이 PC와 다른 백업이 있습니다.\n{_when(remote)}\n\n"
            "받으면 이 PC의 개인 데이터가 바뀝니다. 지금 데이터는 먼저 따로 백업합니다. 받을까요?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._receive(remote)

    def _ask_conflict(self, remote: DriveFile) -> None:
        box = QMessageBox(self._window)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("양쪽에서 따로 바뀌었습니다")
        box.setText(f"이 PC와 드라이브의 데이터가 서로 다릅니다.\n드라이브: {_when(remote)}\n\n어느 쪽을 쓸까요?")
        box.setInformativeText("합치지는 않습니다. 고르지 않은 쪽은 백업 파일로 남습니다.")
        theirs = box.addButton("드라이브 것 받기", QMessageBox.ButtonRole.AcceptRole)
        mine = box.addButton("이 PC 것 올리기", QMessageBox.ButtonRole.ActionRole)
        box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is theirs:
            self._receive(remote)
        elif box.clickedButton() is mine:
            self.upload_now()

    def _receive(self, remote: DriveFile) -> None:
        def done(path, error) -> None:
            if error is not None:
                self._fail("받기 실패", error)
            elif self._restore(path):
                self.sync.restored(remote)
                path.unlink(missing_ok=True)  # Drive has it; the replaced data was backed up

        self._run(lambda: self.sync.download(remote), done)

    def _upload_behind_a_notice(self) -> Exception | None:
        """Upload while a small window says why closing takes a moment."""
        notice = _ExitNotice(self._window)
        failures: list[Exception] = []

        def job() -> None:
            try:
                if self.sync.check().action == UPLOAD:
                    notice.text = "바뀐 내용을 구글 드라이브에 올리는 중…"
                    self.sync.upload()
            except _ERRORS as error:
                failures.append(error)

        worker = Thread(target=job, daemon=True)
        notice.show()
        worker.start()
        while worker.is_alive():
            notice.refresh()
            QApplication.processEvents()
            worker.join(0.02)
        notice.done(0)
        notice.deleteLater()
        return failures[0] if failures else None

    def on_exit(self) -> None:
        """Send what changed here; anything doubtful is left for the next start."""
        if self.busy or not (self.auto_action.isChecked() and self.sync.drive.signed_in):
            return
        failure = self._upload_behind_a_notice()
        if failure is not None:
            QMessageBox.warning(
                self._window, "드라이브 자동 백업 실패", f"{failure}\n이 PC의 데이터는 그대로입니다.",
            )
