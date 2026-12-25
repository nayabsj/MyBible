from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Signal
from PySide6.QtWidgets import QWidget

from mybible.application.bible_reader import BibleReaderService
from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse
from mybible.domain.video import parse_time, parse_video_url
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.storage.video_repository import VideoRepository
from mybible.ui.screens.main_window import MainWindow


class FakeView(QWidget):
    titleChanged = Signal(str)
    html = ""

    def setHtml(self, html, base=None) -> None:
        self.html = html


@pytest.mark.parametrize(("url", "expected"), [
    ("https://www.youtube.com/watch?v=abcdefghijk&list=PL1", ("abcdefghijk", 0)),
    ("youtu.be/abcdefghijk?t=1m30s", ("abcdefghijk", 90)),
    ("https://youtube.com/live/abcdefghijk?start=5", ("abcdefghijk", 5)),
    ("https://www.youtube.com/playlist?list=PL1", None),
    ("https://example.com/watch?v=abcdefghijk", None),
    ("https://youtu.be/ab'><script>", None),
])
def test_parse_video_url(url, expected):
    assert parse_video_url(url) == expected


def test_parse_time():
    assert [parse_time(t) for t in ("", "90", "1:30", "1:02:03", "a:1")] == [0, 90, 90, 3723, None]


def _window(qtbot, tmp_path: Path, settings: QSettings | None = None) -> MainWindow:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    bible = SQLiteBibleRepository(database)
    bible.upsert_translation(BibleTranslation("t", "검증용", "ko", "T", "test", "none"))
    bible.upsert_book(BibleBook("GEN", 1, "창세기", "old"))
    for chapter in (1, 2):
        bible.upsert_verse(BibleVerse(BibleReference("t", "GEN", chapter, 1), "본문"))
    window = MainWindow(
        BibleReaderService(bible), videos=VideoRepository(database), view_factory=FakeView, settings=settings,
    )
    qtbot.addWidget(window)
    return window


def test_linked_chapter_plays_until_the_next_chapter_and_stops_when_hidden(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    assert window.narration == "youtube"
    video.play()
    assert video.view is None

    assert video.link("https://youtu.be/abcdefghijk") is None
    window.reader.go_to("GEN", 2)
    assert video.link("https://youtu.be/abcdefghijk", "5:00") is None
    window.reader.go_to("GEN", 1)
    window.toggle_narration()
    assert "embed/abcdefghijk?autoplay=1&rel=0&start=0&end=300&enablejsapi=1" in video.view.html

    window.side_button.setChecked(False)
    assert video.playing is None and video.view.html == ""


def test_narration_choice_is_remembered_and_data_sits_under_settings(qtbot, tmp_path: Path) -> None:
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    first = _window(qtbot, tmp_path, settings)
    first.narration_actions["windows"].trigger()
    assert first.video.isHidden() and not first.player.isHidden()
    assert first.close()

    assert _window(qtbot, tmp_path, settings).narration == "windows"
    assert [action.text() for action in first.menuBar().actions()] == ["설정"]


def test_playback_follows_the_chapter_only_while_playing(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    video.link("https://youtu.be/abcdefghijk")
    window.reader.go_to("GEN", 2)
    video.link("https://youtu.be/lmnopqrstuv")
    assert video.playing is None and video.view is None

    window.reader.go_to("GEN", 1)
    video.play()
    window.reader.step_chapter(1)
    assert "embed/lmnopqrstuv" in video.view.html

    video.unlink()  # stops playback and removes the link of chapter 2
    window.reader.go_to("GEN", 1)
    video.play()
    window.reader.go_to("GEN", 2)
    assert video.playing is None and video.view.html == "" and video.screen.isHidden()


def test_finished_video_turns_to_the_next_chapter(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    video.link("https://youtu.be/abcdefghijk")
    window.reader.go_to("GEN", 2)
    video.link("https://youtu.be/lmnopqrstuv")
    window.reader.go_to("GEN", 1)
    video.play()

    video.view.titleChanged.emit("ended:0")  # a report from an older page
    assert window.reader.chapter == 1
    video.view.titleChanged.emit("ended:1")
    assert window.reader.chapter == 2 and video.playing.chapter == 2
    assert "embed/lmnopqrstuv" in video.view.html

    video.view.titleChanged.emit("ended:2")  # last chapter
    assert video.playing is None and video.view.html == ""

    window.reader.go_to("GEN", 1)
    video.continue_check.setChecked(False)
    video.play()
    video.view.titleChanged.emit("ended:3")
    assert window.reader.chapter == 1 and video.playing is None
