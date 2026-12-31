from pathlib import Path

from mybible.application.bible_reader import BibleReaderService
from mybible.storage import SQLiteDatabase
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.hymn_repository import Hymn, HymnRepository, HymnVideo
from mybible.ui.screens.hymn_panel import HymnPanel
from mybible.ui.screens.main_window import MainWindow
from test_video import FakeView


def _repository(tmp_path: Path) -> tuple[SQLiteDatabase, HymnRepository]:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    repository = HymnRepository(database)
    repository.add(Hymn(1, "만복의 근원 하나님"), HymnVideo(1, "aaaaaaaaaaa", "찬양"))
    repository.add(Hymn(1, "다른 제목"), HymnVideo(1, "bbbbbbbbbbb", "반주"))
    repository.add(Hymn(59, "둘째 곡"), HymnVideo(59, "ccccccccccc", "반주"))
    return database, repository


def test_search_and_default_video(tmp_path: Path) -> None:
    _, repository = _repository(tmp_path)

    assert repository.search("1장") == [Hymn(1, "만복의 근원 하나님")]
    assert [h.number for h in repository.search("만복의근원")] == [1]
    repository.set_default(1, "bbbbbbbbbbb")
    assert repository.videos(1)[0].video_id == "bbbbbbbbbbb"
    repository.delete(1, "bbbbbbbbbbb")
    assert repository.videos(1)[0].is_default
    repository.delete(59, "ccccccccccc")
    assert [h.number for h in repository.search()] == [1]


def test_adding_a_video(qtbot, tmp_path: Path) -> None:
    panel = HymnPanel(_repository(tmp_path)[1], FakeView)
    qtbot.addWidget(panel)

    assert panel.add_video(100, "", "https://youtu.be/ddddddddddd")
    assert panel.add_video(100, "새 곡", "https://youtu.be/ddddddddddd") is None
    assert panel.number() == 100


def test_hymn_and_narration_never_play_together(qtbot, tmp_path: Path) -> None:
    database, repository = _repository(tmp_path)
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)), view_factory=FakeView, hymns=repository)
    qtbot.addWidget(window)

    window.hymn_panel.play()
    assert window.hymn_panel.playing is not None
    window.stop_narration()
    assert window.hymn_panel.playing is None
