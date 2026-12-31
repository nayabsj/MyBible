"""Chapter reading from YouTube through the official embedded player.

The video stays visible while it plays and stops when it cannot be seen, as
YouTube's developer policies require.  No API key is used.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QUrl
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget,
)

from mybible.domain.video import EDITIONS, ChapterVideo, read_link
from mybible.storage.video_repository import VideoRepository
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button
from mybible.ui.screens.web_view import create_web_view

# YouTube rejects embeds without a referrer (error 153); this identifies the app.
_ORIGIN = QUrl("https://local.mybible.desktop/")


def player_page(video: ChapterVideo, end: int | None, token: int = 0) -> str:
    """The page talks back through its title.

    ``time:<token>:<seconds>`` while playing, ``ended:<token>`` at the end and
    ``error:<token>:<code>`` when the video cannot be played.
    ``seek(seconds)`` jumps inside the loaded video.
    """
    query = f"autoplay=1&rel=0&start={video.start_seconds}" + (f"&end={end}" if end else "") + "&enablejsapi=1"
    return (
        "<!doctype html><title>playing</title><body style='margin:0;overflow:hidden;background:#000'>"
        "<iframe id='player' style='border:0;width:100vw;height:100vh' allow='autoplay; encrypted-media' "
        "referrerpolicy='strict-origin-when-cross-origin' "
        f"src='https://www.youtube.com/embed/{video.video_id}?{query}'></iframe>"
        "<script>var player;function seek(s){player.seekTo(s,true);player.playVideo()}"
        "function onYouTubeIframeAPIReady(){player=new YT.Player('player',{events:{"
        f"onError:function(e){{document.title='error:{token}:'+e.data}},"
        "onStateChange:function(e){"
        f"if(e.data===0)document.title='ended:{token}'"
        "}}});setInterval(function(){if(player.getPlayerState&&player.getPlayerState()===1)"
        f"document.title='time:{token}:'+player.getCurrentTime().toFixed(1)"
        "},500)}</script><script src='https://www.youtube.com/iframe_api'></script>"
    )


def _same_spot(one: ChapterVideo, other: ChapterVideo) -> bool:
    return (one.video_id, one.start_seconds) == (other.video_id, other.start_seconds)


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
        self._token = 0  # tells the current page's reports from an earlier one's
        # Position inside the recording, from the page's time reports.
        self._timeline: list[ChapterVideo] = []  # its chapters, by start time
        self._segment = 0  # start of the stretch being heard
        self._awaiting: int | None = None  # a jump that has not shown up in the reports yet
        self._waited = 0
        self._loaded = False  # the page has reported, so it can be told to jump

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
        return self._repository.get(self._reader.book_id, self._reader.chapter, self._reader.edition())

    def refresh(self) -> None:
        video = self.current()
        self._offer_continue()
        self.link_button.setEnabled(self._reader.chapter is not None and bool(self._reader.edition()))
        self.unlink_button.setEnabled(video is not None)
        self.play_button.setText("■ 정지" if self.playing else "▶ 낭독")
        if self.playing:
            title = self._title(self.playing.book_id, self.playing.chapter)
            self.now_label.setText(f"재생 중: {title} ({EDITIONS[self.playing.edition]})")
        elif self._reader.chapter is None:
            self.now_label.setText("")
        else:
            title = self._title(self._reader.book_id, self._reader.chapter)
            edition = self._reader.edition()
            if edition:
                state = "영상 연결됨" if video else "연결된 영상이 없습니다"
                self.now_label.setText(f"{title} ({EDITIONS[edition]}) · {state}")
            else:
                self.now_label.setText(f"{title} · 이 번역은 낭독 영상이 없습니다 (설정에서 Windows 음성 합성 사용)")

    def _follow(self, book_id: str, chapter: int) -> None:
        """While playing, move to the video of the chapter the reader opens.

        A chapter without a video stops playback and hides the video.
        """
        shown = (self._reader.edition(), book_id, chapter)
        if not self.playing or shown == (self.playing.edition, self.playing.book_id, self.playing.chapter):
            self.refresh()
            return
        video = self.current()
        if video is None:
            self.stop()
        elif _same_spot(video, self.playing):
            self.playing = video  # one recording without chapter times yet: keep listening
            self.refresh()
        elif self._loaded and (video.video_id, video.edition) == (self.playing.video_id, self.playing.edition):
            self._jump(video)
        else:
            self.play()

    def _on_title(self, title: str) -> None:
        if not self.playing:
            return
        if title == f"ended:{self._token}":
            self._finished(self.playing)
        elif title.startswith(f"error:{self._token}:"):
            failed = self._title(self.playing.book_id, self.playing.chapter)
            self.stop()
            self.now_label.setText(f"{failed} · 이 영상은 재생할 수 없습니다 (YouTube 오류 {title.rsplit(':', 1)[1]})")
        elif title.startswith(f"time:{self._token}:"):
            self._loaded = True
            self._at(float(title.rsplit(":", 1)[1]))

    def _jump(self, video: ChapterVideo) -> None:
        """Move within the loaded video, without reloading it."""
        self.playing = video
        self._expect(video.start_seconds)
        self.view.page().runJavaScript(f"seek({video.start_seconds})")
        self.refresh()

    def _expect(self, seconds: int) -> None:
        self._segment, self._awaiting, self._waited = seconds, seconds, 0

    def _at(self, seconds: float) -> None:
        """Follow the recording from one chapter into another."""
        if self._awaiting is not None:
            # Reports from before a jump, or from just ahead of the mark, say nothing yet.
            self._waited += 1
            if not (self._awaiting <= seconds < self._awaiting + 5) and self._waited < 12:
                return
            self._awaiting = None
        heard = next((v for v in reversed(self._timeline) if v.start_seconds <= seconds), None)
        if heard is None or heard.start_seconds == self._segment:
            return
        forward = heard.start_seconds > self._segment
        self._segment = heard.start_seconds
        if forward and not self.continue_check.isChecked():
            self.stop()
            return
        before = self.playing
        watching = (
            (self._reader.edition(), self._reader.book_id, self._reader.chapter)
            == (before.edition, before.book_id, before.chapter)
        )
        self.playing = heard
        # Turn the page only if the listener is still looking at what was played.
        if watching and not self._reader.showing_results:
            self._reader.go_to(heard.book_id, heard.chapter)
        self.refresh()

    def _following(self, ended: ChapterVideo) -> tuple[tuple[str, int] | None, ChapterVideo | None]:
        """The chapter to go on to after ``ended``, and its video if it has one."""
        video = None
        following = self._reader.neighbour_chapter(ended.book_id, ended.chapter, 1)
        while following is not None:
            video = self._repository.get(*following, ended.edition)
            # A chapter still pointing at or before what was just heard has no
            # start time of its own yet; playing it would repeat the recording.
            heard = video and video.video_id == ended.video_id and video.start_seconds <= ended.start_seconds
            if not heard:
                break
            following = self._reader.neighbour_chapter(*following, 1)
        return following, video

    def _offer_continue(self) -> None:
        """Dim the choice when no video would follow, keeping what was chosen."""
        here = self.playing or self.current()
        possible = here is not None and self._following(here)[1] is not None
        self.continue_check.setEnabled(possible)
        self.continue_check.setToolTip("" if possible else "이어서 재생할 다음 장 영상이 없습니다")

    def _finished(self, ended: ChapterVideo) -> None:
        following, video = self._following(ended) if self.continue_check.isChecked() else (None, None)
        if following is None:
            self.stop()
            return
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
        self._timeline = self._repository.timeline(video)
        self._loaded = False
        self._expect(video.start_seconds)
        self.view.setHtml(player_page(video, None, self._token), _ORIGIN)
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
        if not self._reader.edition():
            return "이 번역에는 낭독 영상을 연결할 수 없습니다."
        link = read_link(url, start)
        if isinstance(link, str):
            return link
        self._repository.save(
            ChapterVideo(self._reader.book_id, self._reader.chapter, *link, edition=self._reader.edition())
        )
        self.refresh()
        return None

    def unlink(self) -> None:
        if self._reader.chapter is not None:
            self.stop()
            self._repository.delete(self._reader.book_id, self._reader.chapter, self._reader.edition())
            self.refresh()

    def choose_link(self) -> None:
        if self._reader.chapter is None or not self._reader.edition():
            return
        dialog = QDialog(self)
        title = self._title(self._reader.book_id, self._reader.chapter)
        dialog.setWindowTitle(f"영상 연결 · {title} ({EDITIONS[self._reader.edition()]})")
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
