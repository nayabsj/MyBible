from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Signal
from PySide6.QtWidgets import QWidget

from mybible.application.bible_reader import BibleReaderService
from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse
from mybible.domain.video import ChapterVideo, parse_time, parse_video_url
from mybible.storage import database as database_module
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.storage.video_repository import VideoRepository
from mybible.ui.screens.main_window import MainWindow
from mybible.ui.screens.video_manager import VideoManagerDialog


class FakeView(QWidget):
    titleChanged = Signal(str)
    html = ""

    def setHtml(self, html, base=None) -> None:
        self.html = html

    def page(self):
        return self

    def runJavaScript(self, script) -> None:
        self.script = script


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


def _link(window, video_id: str, start: int = 0) -> None:
    """Link the open chapter, as the video manager does."""
    reader = window.reader
    window._videos.save(ChapterVideo(reader.book_id, reader.chapter, video_id, start, reader.edition()))
    window.video.refresh()


def test_linked_chapter_plays_until_the_next_chapter_and_stops_when_hidden(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    assert window.narration == "youtube"
    video.play()
    assert video.view is None

    _link(window, "abcdefghijk")
    window.reader.go_to("GEN", 2)
    _link(window, "abcdefghijk", 300)
    window.reader.go_to("GEN", 1)
    window.toggle_narration()
    assert "embed/abcdefghijk?autoplay=1&rel=0&start=0&enablejsapi=1" in video.view.html

    window.show_page("dashboard")  # the video is under the Bible text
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
    _link(window, "abcdefghijk")
    window.reader.go_to("GEN", 2)
    _link(window, "lmnopqrstuv")
    assert video.playing is None and video.view is None

    window.reader.go_to("GEN", 1)
    video.play()
    window.reader.step_chapter(1)
    assert "embed/lmnopqrstuv" in video.view.html

    video.stop()
    window._videos.delete("GEN", 2)
    window.reader.go_to("GEN", 1)
    video.play()
    window.reader.go_to("GEN", 2)
    assert video.playing is None and video.view.html == "" and video.screen.isHidden()


def test_continuing_is_offered_only_when_a_video_follows(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    _link(window, "abcdefghijk")
    assert not video.continue_check.isEnabled() and video.continue_check.isChecked()

    window.reader.go_to("GEN", 2)
    _link(window, "lmnopqrstuv")
    assert not video.continue_check.isEnabled()  # the last chapter
    window.reader.go_to("GEN", 1)
    assert video.continue_check.isEnabled()


def test_a_book_recording_is_not_repeated_for_every_chapter(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    for chapter in (1, 2):
        window.reader.go_to("GEN", chapter)
        _link(window, "abcdefghijk")
    window.reader.go_to("GEN", 1)
    video.play()
    page = video.view.html

    window.reader.go_to("GEN", 2)  # turning the page does not restart the book
    assert video.view.html == page and video.playing.chapter == 2

    window.reader.go_to("GEN", 1)
    video.view.titleChanged.emit("ended:1")
    assert video.playing is None


def test_each_edition_has_its_own_videos_edited_from_one_dialog(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    bible = SQLiteBibleRepository(SQLiteDatabase(tmp_path / "db.sqlite3"))
    bible.upsert_translation(BibleTranslation("KJV", "King James Version", "en", "KJV", "test", "none"))
    bible.upsert_verse(BibleVerse(BibleReference("KJV", "GEN", 1, 1), "text"))
    window.reader.reload()
    video = window.video
    _link(window, "abcdefghijk")

    dialog = VideoManagerDialog(window.reader, window._videos)
    qtbot.addWidget(dialog)
    assert dialog.selected() == ("ko", "GEN", 1)
    assert dialog.url_input.text() == "https://youtu.be/abcdefghijk"

    dialog.select("en", "GEN", 1)
    assert dialog.url_input.text() == ""
    dialog.url_input.setText("https://youtu.be/lmnopqrstuv")
    dialog.start_input.setText("1:05")
    dialog.save()
    row = dialog.item("en", "GEN", 1)
    assert (row.text(1), row.text(2)) == ("https://youtu.be/lmnopqrstuv", "1:05")

    row.setText(1, "https://youtu.be/lmnopqrstuv")  # same video: the start time stays
    assert window._videos.get("GEN", 1, "en").start_seconds == 65
    row.setText(2, "abc")  # rejected and put back
    assert row.text(2) == "1:05"

    video.play()
    assert "embed/abcdefghijk" in video.view.html
    window.reader.translation_combo.setCurrentIndex(window.reader.translation_combo.findData("KJV"))
    assert "embed/lmnopqrstuv" in video.view.html

    dialog.item("en", "GEN", 1).setText(1, "")
    assert window._videos.get("GEN", 1, "en") is None
    assert window._videos.get("GEN", 1, "ko") is not None


def test_one_recording_moves_between_chapters_without_reloading(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    _link(window, "abcdefghijk")
    window.reader.go_to("GEN", 2)
    _link(window, "abcdefghijk", 300)
    window.reader.go_to("GEN", 1)
    video.play()
    page = video.view.html
    say = lambda seconds: video.view.titleChanged.emit(f"time:1:{seconds}")

    say(0.4)
    say(299.8)
    assert window.reader.chapter == 1
    say(300.2)  # the reading runs into chapter 2
    assert window.reader.chapter == 2 and video.playing.chapter == 2 and video.view.html == page

    window.reader.go_to("GEN", 1)  # going back jumps inside the video
    assert video.view.script == "seek(0)" and video.view.html == page
    say(301.0)  # a report from before the jump
    assert window.reader.chapter == 1
    say(0.3)

    video.continue_check.setChecked(False)
    say(300.1)
    assert video.playing is None and window.reader.chapter == 1


def test_user_changes_lie_over_the_content_and_can_be_dropped(qtbot, tmp_path: Path, monkeypatch) -> None:
    window = _window(qtbot, tmp_path)
    shipped = tmp_path / "defaults.csv"
    shipped.write_text("edition,book_id,chapter,video_id,start_seconds\nko,GEN,1,abcdefghijk,0\n", encoding="utf-8")
    repository = VideoRepository(SQLiteDatabase(tmp_path / "db.sqlite3"), shipped)
    repository.seed()
    repository.delete("GEN", 1)
    repository.save(ChapterVideo("GEN", 2, "lmnopqrstuv"))
    repository.seed()  # an unchanged file does not undo the user's changes
    assert repository.get("GEN", 1) is None

    dialog = VideoManagerDialog(window.reader, repository)
    qtbot.addWidget(dialog)
    answers = [False, True, True]
    monkeypatch.setattr(dialog, "_confirm", lambda *_: answers.pop(0))
    dialog.restore(2)  # declined
    assert repository.get("GEN", 1) is None
    dialog.restore(2)
    assert repository.get("GEN", 1).video_id == "abcdefghijk" and repository.get("GEN", 2) is None
    assert dialog.item("ko", "GEN", 2).text(1) == ""

    repository.save(ChapterVideo("GEN", 1, "abcdefghijk", 90))
    dialog._videos = repository.all()
    target = tmp_path / "exported.csv"
    monkeypatch.setattr(dialog, "_choose_export_path", lambda: target)
    dialog.export_defaults()
    assert "ko,GEN,1,abcdefghijk,90" in target.read_text(encoding="utf-8")
    assert repository.differences() == {} and repository.defaults()[("ko", "GEN", 1)].start_seconds == 90
    repository.seed()
    assert repository.get("GEN", 1).start_seconds == 90

    shipped.write_text("edition,book_id,chapter,video_id,start_seconds\nko,GEN,2,lmnopqrstuv,0\n", encoding="utf-8")
    repository.seed()  # updated content arrives
    assert repository.get("GEN", 1) is None and repository.get("GEN", 2).video_id == "lmnopqrstuv"


def test_links_made_before_editions_move_to_the_korean_one(tmp_path: Path, monkeypatch) -> None:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    with monkeypatch.context() as patch:
        patch.setattr(database_module, "_SPLIT_VERSION", 9)
        patch.setattr(database_module.SQLiteDatabase, "_split", lambda self: None)
        patch.setattr(database_module, "_CONTENT_SCHEMA", ())
        database.migrate()
    with database.connection() as connection:
        connection.execute("INSERT INTO chapter_videos VALUES ('GEN', 1, 'abcdefghijk', 7)")

    database.migrate()

    assert VideoRepository(database).get("GEN", 1, "ko").start_seconds == 7


def test_finished_video_turns_to_the_next_chapter(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    _link(window, "abcdefghijk")
    window.reader.go_to("GEN", 2)
    _link(window, "lmnopqrstuv")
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


def test_a_video_that_cannot_be_played_says_so(qtbot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    video = window.video
    _link(window, "abcdefghijk")
    video.play()
    assert "onError" in video.view.html
    video.view.titleChanged.emit("error:0:150")  # an earlier page's report
    assert video.playing is not None
    video.view.titleChanged.emit(f"error:{video._token}:5")
    assert video.playing is None and "재생할 수 없습니다 (YouTube 오류 5)" in video.now_label.text()


def test_the_picture_can_be_hidden_while_it_plays_and_the_choice_is_kept(qtbot, tmp_path: Path) -> None:
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    first = _window(qtbot, tmp_path, settings)
    assert first.video.hide_check.isChecked()
    _link(first, "abcdefghijk")
    first.toggle_narration()
    assert first.video.playing and not first.video.screen.isHidden()
    assert first.video.screen.maximumHeight() == 1

    first.video.hide_check.setChecked(False)
    assert first.video.screen.minimumHeight() == 200
    first.close()
    assert not _window(qtbot, tmp_path, settings).video.hide_check.isChecked()
