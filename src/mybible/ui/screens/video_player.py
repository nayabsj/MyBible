"""Chapter reading from YouTube through the official embedded player.

The video stays visible while it plays and stops when it cannot be seen, as
YouTube's developer policies require.  No API key is used.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QUrl
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget,
)

from mybible.domain.video import ChapterVideo, parse_time, parse_video_url
from mybible.storage.video_repository import VideoRepository
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button

# YouTube rejects embeds without a referrer (error 153); this identifies the app.
_ORIGIN = QUrl("https://local.mybible.desktop/")


def player_page(video: ChapterVideo, end: int | None, token: int = 0) -> str:
    """The page reports the end of playback by changing its title to ``ended:<token>``."""
    query = f"autoplay=1&rel=0&start={video.start_seconds}" + (f"&end={end}" if end else "") + "&enablejsapi=1"
    return (
        "<!doctype html><title>playing</title><body style='margin:0;overflow:hidden;background:#000'>"
        "<iframe id='player' style='border:0;width:100vw;height:100vh' allow='autoplay; encrypted-media' "
        "referrerpolicy='strict-origin-when-cross-origin' "
        f"src='https://www.youtube.com/embed/{video.video_id}?{query}'></iframe>"
        "<script>function onYouTubeIframeAPIReady(){new YT.Player('player',{events:{onStateChange:function(e){"
        f"if(e.data===0)document.title='ended:{token}'"
        "}}})}</script><script src='https://www.youtube.com/iframe_api'></script>"
    )


def create_web_view(parent: QWidget) -> QWidget:
    view = QWebEngineView(parent)
    view.settings().setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
    return view


class VideoPlayer(QWidget):
    """Controls for the bottom bar; ``screen`` is the video area placed elsewhere."""

    def __init__(
        self,
        reader: BibleReaderWidget,
        repository: VideoRepository,
        view_factory: Callable[[QWidget], QWidget] = create_web_view,
        before_play: Callable[[], None] = lambda: None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._reader = reader
        self._repository = repository
        self._view_factory = view_factory
        self._before_play = before_play
        self.view: QWidget | None = None  # created on first use; a browser is costly
        self.playing: ChapterVideo | None = None
        self._token = 0  # tells the current page's "ended" report from an earlier one

        self.screen = QWidget()
        self.screen.setMinimumSize(240, 200)
        QVBoxLayout(self.screen).setContentsMargins(0, 0, 0, 0)
        if view_factory is create_web_view:
            # Without this the whole window is rebuilt (and flashes) when the
            # browser is first added to a window that is already on screen.
            QQuickWidget(self.screen).hide()
        self.screen.hide()

        self.play_button = ghost_button("▶ 낭독", "이 장의 영상 재생 / 정지 (Ctrl+P)", self.toggle)
        self.link_button = ghost_button("영상 연결…", "이 장에 YouTube 주소 연결", self.choose_link)
        self.unlink_button = ghost_button("연결 해제", "이 장의 영상 연결 삭제", self.unlink)
        self.now_label = QLabel()
        self.now_label.setProperty("role", "secondary")
        self.continue_check = QCheckBox("다음 장 이어 재생")
        self.continue_check.setChecked(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.play_button)
        layout.addWidget(self.now_label, 1)
        layout.addWidget(self.continue_check)
        layout.addWidget(self.link_button)
        layout.addWidget(self.unlink_button)
        reader.chapter_changed.connect(self._follow)
        self.refresh()

    def current(self) -> ChapterVideo | None:
        if self._reader.chapter is None:
            return None
        return self._repository.get(self._reader.book_id, self._reader.chapter)

    def refresh(self) -> None:
        video = self.current()
        self.link_button.setEnabled(self._reader.chapter is not None)
        self.unlink_button.setEnabled(video is not None)
        self.play_button.setText("■ 정지" if self.playing else "▶ 낭독")
        if self.playing:
            self.now_label.setText(f"재생 중: {self._title(self.playing.book_id, self.playing.chapter)}")
        elif self._reader.chapter is None:
            self.now_label.setText("")
        else:
            state = "영상 연결됨" if video else "연결된 영상이 없습니다"
            self.now_label.setText(f"{self._title(self._reader.book_id, self._reader.chapter)} · {state}")

    def _follow(self, book_id: str, chapter: int) -> None:
        """While playing, move to the video of the chapter the reader opens.

        A chapter without a video stops playback and hides the video.
        """
        if not self.playing or (book_id, chapter) == (self.playing.book_id, self.playing.chapter):
            self.refresh()
        elif self.current():
            self.play()
        else:
            self.stop()

    def _on_title(self, title: str) -> None:
        if self.playing and title == f"ended:{self._token}":
            self._finished(self.playing)

    def _finished(self, ended: ChapterVideo) -> None:
        following = None
        if self.continue_check.isChecked():
            following = self._reader.neighbour_chapter(ended.book_id, ended.chapter, 1)
        if following is None:
            self.stop()
            return
        video = self._repository.get(*following)
        watching = (self._reader.book_id, self._reader.chapter) == (ended.book_id, ended.chapter)
        self.stop()
        # Turn the page only if the listener is still looking at what was played.
        if watching and not self._reader.showing_results:
            self._reader.go_to(*following)
        if video:
            self.play(video)
        else:
            self.now_label.setText(f"{self._title(*following)} · 연결된 영상이 없어 재생을 마쳤습니다")

    def toggle(self) -> None:
        if self.playing:
            self.stop()
        else:
            self.play()

    def play(self, video: ChapterVideo | None = None) -> None:
        """Play ``video``, or the one linked to the open chapter."""
        video = video or self.current()
        if video is None:
            self.refresh()
            self.now_label.setText("연결된 영상이 없습니다. ‘영상 연결…’에서 YouTube 주소를 등록하세요.")
            return
        self._before_play()
        if self.view is None:
            self.view = self._view_factory(self.screen)
            self.screen.layout().addWidget(self.view)
            self.view.titleChanged.connect(self._on_title)
        self.screen.show()
        self._token += 1
        self.view.setHtml(player_page(video, self._repository.end_of(video), self._token), _ORIGIN)
        self.playing = video
        self.refresh()

    def stop(self) -> None:
        if self.view is not None:
            self.view.setHtml("")  # unloading the page is what stops the sound
        self.screen.hide()
        self.playing = None
        self.refresh()

    def link(self, url: str, start: str = "") -> str | None:
        """Link the open chapter to a video; return a message if the input is unusable."""
        if self._reader.chapter is None:
            return "연결할 장을 먼저 여세요."
        parsed = parse_video_url(url)
        if parsed is None:
            return "YouTube 영상 주소가 아닙니다. 영상 하나의 주소를 넣어 주세요(재생목록 주소는 아직 지원하지 않습니다)."
        video_id, seconds = parsed
        if start.strip():
            seconds = parse_time(start)
            if seconds is None:
                return "시작 시간은 1:30 또는 90처럼 입력하세요."
        self._repository.save(ChapterVideo(self._reader.book_id, self._reader.chapter, video_id, seconds))
        self.refresh()
        return None

    def unlink(self) -> None:
        if self._reader.chapter is not None:
            self.stop()
            self._repository.delete(self._reader.book_id, self._reader.chapter)
            self.refresh()

    def choose_link(self) -> None:
        if self._reader.chapter is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"영상 연결 · {self._title(self._reader.book_id, self._reader.chapter)}")
        dialog.resize(520, 160)
        url, start, error = QLineEdit(), QLineEdit(), QLabel()
        url.setPlaceholderText("https://youtu.be/…")
        start.setPlaceholderText("예: 1:30 (비우면 처음부터)")
        error.setProperty("state", "danger")
        error.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)

        def submit() -> None:
            message = self.link(url.text(), start.text())
            if message:
                error.setText(message)
            else:
                dialog.accept()

        buttons.accepted.connect(submit)
        buttons.rejected.connect(dialog.reject)
        form = QFormLayout(dialog)
        form.addRow("영상 주소", url)
        form.addRow("시작 시간", start)
        form.addRow(error)
        form.addRow(buttons)
        dialog.exec()

    def _title(self, book_id: str, chapter: int) -> str:
        return f"{self._reader.book_name(book_id)} {chapter}장"
