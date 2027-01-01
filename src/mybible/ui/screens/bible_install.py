"""User interface for installing a personally supplied Bible archive."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from mybible.domain.bible import BibleTranslation
from mybible.errors import BibleImportValidationError
from mybible.storage.bible_import import BibleArchiveInstaller, BibleImportReport


class BibleInstallWidget(QWidget):
    """Installs a ZIP only after the user confirms their right to use it."""

    installed = Signal()

    def __init__(self, installer: BibleArchiveInstaller, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._installer = installer
        self._archive_path: Path | None = None
        self._report: BibleImportReport | None = None
        self.path_input = QLineEdit()
        self.path_input.setReadOnly(True)
        self.rights_checkbox = QCheckBox("이 성경 본문을 개인적으로 이용할 권한이 있음을 확인합니다.")
        self.partial_checkbox = QCheckBox("형식 오류 행을 제외하고 부분 설치")
        self.inspect_button = QPushButton("검사")
        self.install_button = QPushButton("로컬 설치")
        self.install_button.setEnabled(False)
        self.status_label = QLabel("성경 ZIP 파일을 선택하세요. 파일은 앱에 포함되거나 업로드되지 않습니다.")
        self.status_label.setWordWrap(True)
        self.status_label.setProperty("role", "secondary")
        self._build_ui()
        self.rights_checkbox.toggled.connect(self._update_install_enabled)
        self.partial_checkbox.toggled.connect(self._update_install_enabled)
        self.inspect_button.clicked.connect(self.inspect_selected_archive)
        self.install_button.clicked.connect(self.install_selected_archive)

    def _build_ui(self) -> None:
        browse = QPushButton("파일 선택")
        browse.clicked.connect(self._choose_archive)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_input, 1)
        path_row.addWidget(browse)
        form = QFormLayout()
        form.addRow("번역본", QLabel("성경전서 개역개정판"))
        form.addRow("저작권", QLabel("© 대한성서공회 1998"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(QLabel("개인 성경 본문 설치"))
        layout.addLayout(path_row)
        layout.addWidget(self.inspect_button)
        layout.addLayout(form)
        layout.addWidget(self.rights_checkbox)
        layout.addWidget(self.partial_checkbox)
        layout.addWidget(self.status_label)
        layout.addWidget(self.install_button)
        layout.addStretch()

    def _choose_archive(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "성경 ZIP 선택", filter="ZIP files (*.zip)")
        if filename:
            self.set_archive_path(Path(filename))

    def set_archive_path(self, path: Path) -> None:
        self._archive_path = Path(path)
        self.path_input.setText(str(path))
        self._report = None
        self.status_label.setText("검사를 실행해 형식과 절 수를 확인하세요.")
        self._update_install_enabled()

    def inspect_selected_archive(self) -> None:
        if self._archive_path is None:
            self.status_label.setText("먼저 ZIP 파일을 선택하세요.")
            return
        try:
            self._report, _ = self._installer.inspect(self._archive_path)
        except (OSError, UnicodeError, ValueError) as error:
            self.status_label.setText(f"검사하지 못했습니다: {error}")
            self._report = None
        else:
            suffix = "완전" if self._report.complete else f"형식 예외 {len(self._report.errors)}건"
            self.status_label.setText(f"{self._report.files}권 파일, {self._report.verses}절 확인 — {suffix}")
        self._update_install_enabled()

    def install_selected_archive(self) -> None:
        if self._archive_path is None or self._report is None:
            return
        try:
            report = self._installer.install(
                self._archive_path,
                BibleTranslation("kor-krv-user", "성경전서 개역개정판", "ko", "개역개정", "user-installed", "© 대한성서공회 1998; user-provided local archive"),
                confirm_rights=self.rights_checkbox.isChecked(),
                allow_partial=self.partial_checkbox.isChecked(),
            )
        except (BibleImportValidationError, PermissionError, OSError, UnicodeError, ValueError) as error:
            QMessageBox.warning(self, "설치하지 못함", str(error))
            self.status_label.setText(f"설치하지 못했습니다: {error}")
            return
        completeness = "완전 설치" if report.complete else f"부분 설치 (제외 {len(report.errors)}건)"
        self.status_label.setText(f"로컬 설치 완료: {report.verses}절, {completeness}")
        self.installed.emit()

    def _update_install_enabled(self) -> None:
        valid_report = self._report is not None and (self._report.complete or self.partial_checkbox.isChecked())
        self.install_button.setEnabled(bool(valid_report and self.rights_checkbox.isChecked()))
