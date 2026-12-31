"""Find a hymn by number or title and play one of its registered videos."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QSpinBox, QVBoxLayout, QWidget,
)

from mybible.domain.video import ChapterVideo, parse_video_url
from mybible.storage.hymn_repository import Hymn, HymnRepository, HymnVideo
from mybible.ui.screens.bible_reader import ghost_button
from mybible.ui.screens.video_player import _ORIGIN, create_web_view, player_page


class HymnPanel(QWidget):
    """The hymn tab; ``screen`` is the video area placed below the tabs."""

    def __init__(
        self,
        repository: HymnRepository,
        view_factory: Callable[[QWidget], QWidget] = create_web_view,
        before_play: Callable[[], None] = lambda: None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._view_factory = view_factory
        self._before_play = before_play
        self.view: QWidget | None = None
        self.playing: HymnVideo | None = None

        self.screen = QWidget()
        self.screen.setMinimumSize(240, 200)
        QVBoxLayout(self.screen).setContentsMargins(0, 0, 0, 0)
        self.screen.hide()

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("찬송가 번호 또는 제목")
        self.list = QListWidget()
        self.video_combo = QComboBox()
        self.status_label = QLabel()
        self.status_label.setProperty("role", "secondary")
        self.status_label.setWordWrap(True)
        self.play_button = ghost_button("▶ 재생", "선택한 찬송 재생", self.play)
        self.stop_button = ghost_button("■ 정지", "찬송 정지", self.stop)
        self.default_button = ghost_button("기본 영상으로", "이 영상을 먼저 재생", self.make_default)
        self.add_button = ghost_button("영상 추가…", "곡에 YouTube 주소 추가", self.choose_video)
        self.delete_button = ghost_button("영상 삭제", "선택한 영상 연결 삭제", self.delete_video)

        layout = QVBoxLayout(self)
        layout.addWidget(self.search_input)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.video_combo)
        for buttons in ((self.play_button, self.stop_button), (self.default_button, self.add_button, self.delete_button)):
            row = QHBoxLayout()
            for button in buttons:
                row.addWidget(button)
            row.addStretch()
            layout.addLayout(row)
        layout.addWidget(self.status_label)

        self.search_input.textChanged.connect(lambda _: self.refresh())
        self.search_input.returnPressed.connect(self.play)
        self.list.currentItemChanged.connect(lambda *_: self._fill_videos())
        self.list.itemActivated.connect(lambda _: self.play())
        self.video_combo.currentIndexChanged.connect(lambda _: self._update_buttons())
        self.refresh()

    def number(self) -> int | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def refresh(self, number: int | None = None) -> None:
        number = number or self.number()
        hymns = self._repository.search(self.search_input.text())
        self.list.blockSignals(True)
        self.list.clear()
        for hymn in hymns:
            item = QListWidgetItem(f"{hymn.number}장  {hymn.title}")
            item.setData(Qt.ItemDataRole.UserRole, hymn.number)
            self.list.addItem(item)
            if hymn.number == number:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None and hymns:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._fill_videos()
        self.status_label.setText(f"{len(hymns)}곡" if hymns else "등록된 곡이 없습니다. ‘영상 추가…’로 넣을 수 있습니다.")

    def video(self) -> HymnVideo | None:
        return self.video_combo.currentData()

    def _fill_videos(self) -> None:
        self.video_combo.blockSignals(True)
        self.video_combo.clear()
        if self.number() is not None:
            for video in self._repository.videos(self.number()):
                self.video_combo.addItem(("★ " if video.is_default else "") + video.label, video)
        self.video_combo.blockSignals(False)
        self._update_buttons()

    def _update_buttons(self) -> None:
        video = self.video()
        for button in (self.play_button, self.default_button, self.delete_button):
            button.setEnabled(video is not None)
        self.stop_button.setEnabled(self.playing is not None)

    def play(self) -> None:
        video = self.video()
        if video is None:
            return
        self._before_play()
        if self.view is None:
            self.view = self._view_factory(self.screen)
            self.screen.layout().addWidget(self.view)
        self.screen.show()
        self.view.setHtml(player_page(ChapterVideo("HYMN", video.number, video.video_id), None), _ORIGIN)
        self.playing = video
        self._update_buttons()

    def stop(self) -> None:
        if self.view is not None:
            self.view.setHtml("")
        self.screen.hide()
        self.playing = None
        self._update_buttons()

    def make_default(self) -> None:
        video = self.video()
        if video:
            self._repository.set_default(video.number, video.video_id)
            self._fill_videos()

    def delete_video(self) -> None:
        video = self.video()
        if video:
            self.stop()
            self._repository.delete(video.number, video.video_id)
            self.refresh()

    def add_video(self, number: int, title: str, url: str, label: str = "") -> str | None:
        """Register a video; return a message if the input is unusable."""
        parsed = parse_video_url(url)
        if parsed is None:
            return "YouTube 영상 주소가 아닙니다. 영상 하나의 주소를 넣어 주세요."
        if not title.strip():
            return "제목을 입력하세요."
        self._repository.add(Hymn(number, title.strip()), HymnVideo(number, parsed[0], label.strip() or "직접 추가"))
        self.search_input.clear()
        self.refresh(number)
        return None

    def choose_video(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("찬송 영상 추가")
        dialog.resize(520, 200)
        number, title, url, label, error = QSpinBox(), QLineEdit(), QLineEdit(), QLineEdit(), QLabel()
        number.setRange(1, 645)
        url.setPlaceholderText("https://youtu.be/…")
        label.setPlaceholderText("예: 성가대, 피아노 반주")
        error.setProperty("state", "danger")
        current = self.number()
        if current:
            number.setValue(current)
            title.setText(self._repository.search(str(current))[0].title)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)

        def submit() -> None:
            message = self.add_video(number.value(), title.text(), url.text(), label.text())
            if message:
                error.setText(message)
            else:
                dialog.accept()

        buttons.accepted.connect(submit)
        buttons.rejected.connect(dialog.reject)
        form = QFormLayout(dialog)
        for name, widget in (("번호", number), ("제목", title), ("영상 주소", url), ("설명", label)):
            form.addRow(name, widget)
        form.addRow(error)
        form.addRow(buttons)
        dialog.exec()
