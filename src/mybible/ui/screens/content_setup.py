"""First run, and later updates: get the base data from the ZIP the user received."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from mybible.errors import DriveError, MyBibleError
from mybible.storage.content_install import ContentInstaller
from mybible.storage.google_drive import GoogleDrive, file_id_from_link


class ContentSetupDialog(QDialog):
    """Accepted once the base data has been installed."""

    _fetched = Signal(object)  # the error, or None

    def __init__(
        self, installer: ContentInstaller, parent: QWidget | None = None, *, first_run: bool = True,
        drive: GoogleDrive | None = None,
    ) -> None:
        super().__init__(parent)
        self._installer = installer
        self._drive = drive if drive is not None and drive.configured else None
        self._cancel = Event()
        self.busy = False
        self._fetched.connect(self._fetch_done)
        self.archive: Path | None = None
        self.setWindowTitle("MyBible 시작하기" if first_run else "기본 데이터 가져오기")
        self.setAcceptDrops(True)
        self.setMinimumWidth(520)

        intro = QLabel(
            "성경 본문과 찬송 목록을 먼저 가져와야 합니다." if first_run
            else "받은 ZIP으로 성경 본문과 찬송 목록을 바꿉니다. 노트와 형광펜은 그대로입니다."
        )
        self.link_input = QLineEdit()
        self.link_input.setPlaceholderText("전달받은 드라이브 링크 붙여 넣기")
        self.link_input.textChanged.connect(lambda _: self._update_fetch())
        self.fetch_button = QPushButton("Google 로그인하고 가져오기")
        self.fetch_button.setEnabled(False)
        self.fetch_button.clicked.connect(self.fetch)
        self.file_button = QPushButton("ZIP 파일 선택…")
        self.file_button.setAutoDefault(False)
        self.file_button.clicked.connect(self.choose_file)
        self.summary = QLabel("창에 ZIP 파일을 끌어다 놓아도 됩니다.")
        self.summary.setProperty("role", "secondary")
        self.install_button = QPushButton("가져오기")
        self.install_button.setEnabled(False)
        self.install_button.clicked.connect(self.install)
        later = QPushButton("나중에" if first_run else "닫기")
        later.setAutoDefault(False)
        later.clicked.connect(self.reject)

        step_one = QLabel(
            "공유받은 Google 계정으로 로그인하면 자동으로 받아 설치합니다."
        )
        step_two = QLabel("또는 이미 내려받은 ZIP 파일을 선택합니다.")
        if self._drive is None:  # without the client file there is no signing in
            for widget in (step_one, self.link_input, self.fetch_button):
                widget.hide()
            step_two.setText("받은 ZIP 파일을 선택합니다.")
        for label in (intro, step_one, step_two, self.summary):
            label.setWordWrap(True)
        link_row = QHBoxLayout()
        link_row.addWidget(self.link_input, 1)
        link_row.addWidget(self.fetch_button)
        file_row = QHBoxLayout()
        file_row.addWidget(self.file_button)
        file_row.addStretch()
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(later)
        buttons.addWidget(self.install_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(intro)
        layout.addWidget(step_one)
        layout.addLayout(link_row)
        layout.addWidget(step_two)
        layout.addLayout(file_row)
        layout.addWidget(self.summary)
        layout.addLayout(buttons)

    # -- from a shared link ---------------------------------------------------
    def use_link(self, link: str) -> None:
        """A link that is already known: nothing to type, unless it fails."""
        self.link_input.setText(link)
        self.link_input.hide()

    def _update_fetch(self) -> None:
        self.fetch_button.setEnabled(not self.busy and file_id_from_link(self.link_input.text()) is not None)
        self.fetch_button.setDefault(self.fetch_button.isEnabled())

    def fetch(self) -> None:
        """Sign in if needed, download the shared ZIP and install it."""
        file_id = file_id_from_link(self.link_input.text())
        if self.busy or self._drive is None or file_id is None:
            return
        self.busy = True
        self._cancel = cancel = Event()
        for widget in (self.fetch_button, self.file_button, self.install_button):
            widget.setEnabled(False)
        self.summary.setText("브라우저에서 Google 로그인을 마치면 내려받기를 시작합니다…")
        drive, installer = self._drive, self._installer

        def download_and_install(work: Path) -> None:
            modified = drive.download_shared(file_id, work / "default.zip")
            if not cancel.is_set():
                installer.install(work / "default.zip")
                installer.remember_source(file_id, modified)

        def job() -> None:
            failure = None
            try:
                with TemporaryDirectory() as work:
                    if not drive.signed_in:
                        drive.sign_in(cancel)
                    try:
                        download_and_install(Path(work))
                    except DriveError:
                        if cancel.is_set():
                            raise
                        drive.sign_in(cancel)  # an older login may lack the permission to read
                        download_and_install(Path(work))
            except (MyBibleError, OSError) as error:
                failure = error
            try:
                self._fetched.emit(failure)
            except RuntimeError:
                pass  # the dialog is gone

        Thread(target=job, daemon=True).start()

    def _fetch_done(self, error) -> None:
        self.busy = False
        if self._cancel.is_set():
            return
        self.file_button.setEnabled(True)
        self.install_button.setEnabled(self.archive is not None)
        self._update_fetch()
        if error is None:
            self.accept()
        else:
            if self._drive is not None:
                self.link_input.show()  # the known link may be the trouble
            self.summary.setText(str(error))

    def reject(self) -> None:
        self._cancel.set()  # stop waiting for the browser
        super().reject()

    # -- from a file ------------------------------------------------------------
    def choose_file(self) -> None:
        downloads = str(Path.home() / "Downloads")
        filename, _ = QFileDialog.getOpenFileName(self, "받은 ZIP 선택", downloads, "ZIP files (*.zip)")
        if filename:
            self.select(Path(filename))

    def select(self, archive: Path) -> None:
        """Check the file and say what is in it."""
        self.archive = None
        self.install_button.setEnabled(False)
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            found = self._installer.inspect(archive)
        except MyBibleError as error:
            self.summary.setText(str(error))
            return
        finally:
            self.unsetCursor()
        self.archive = archive
        self.summary.setText(
            f"{archive.name}\n번역본 {len(found.translations)}개 ({', '.join(found.translations)}) · 찬송 {found.hymns}곡"
        )
        self.install_button.setEnabled(True)
        self.install_button.setDefault(True)

    def install(self) -> None:
        if self.archive is None:
            return
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            self._installer.install(self.archive)
        except MyBibleError as error:
            self.summary.setText(str(error))
            return
        finally:
            self.unsetCursor()
        self.accept()

    def dragEnterEvent(self, event) -> None:
        if any(url.toLocalFile().lower().endswith(".zip") for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            if url.toLocalFile().lower().endswith(".zip"):
                self.select(Path(url.toLocalFile()))
                return
