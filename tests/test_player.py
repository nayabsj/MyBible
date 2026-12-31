from pathlib import Path

from PySide6.QtCore import QLocale, QObject, Signal
from PySide6.QtTextToSpeech import QTextToSpeech

from mybible.application.bible_reader import BibleReaderService
from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.ui.components.verse_view import SPEAKING_ROLE
from mybible.ui.screens.main_window import MainWindow

State = QTextToSpeech.State


class FakeSpeech(QObject):
    """Mimics the winrt engine: speech starts later than say(), stop() is immediate."""

    stateChanged = Signal(State)

    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []
        self.current = State.Ready
        self.locale = QLocale("ko_KR")

    def availableLocales(self):
        return [QLocale("ko_KR"), QLocale("en_US")]

    def setLocale(self, locale) -> None:
        self.locale = locale

    def _set(self, state) -> None:
        if state != self.current:
            self.current = state
            self.stateChanged.emit(state)

    def state(self):
        return self.current

    def say(self, text: str) -> None:
        self.said.append(text)

    def begin(self) -> None:
        self._set(State.Speaking)

    def finish(self) -> None:
        self.begin()
        self._set(State.Ready)

    def stop(self) -> None:
        self._set(State.Ready)

    def pause(self, hint) -> None:
        if self.current == State.Speaking:
            self._set(State.Paused)

    def resume(self) -> None:
        self._set(State.Speaking)

    def setRate(self, rate: float) -> None:
        pass


def _window(qtbot, tmp_path: Path) -> tuple[MainWindow, FakeSpeech]:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    bible = SQLiteBibleRepository(database)
    bible.upsert_translation(BibleTranslation("t", "검증용", "ko", "T", "test", "none"))
    bible.upsert_book(BibleBook("GEN", 1, "창세기", "old"))
    for chapter, verse, text in ((1, 1, "<제목> 하나"), (1, 2, "둘"), (2, 1, "셋")):
        bible.upsert_verse(BibleVerse(BibleReference("t", "GEN", chapter, verse), text))
    speech = FakeSpeech()
    window = MainWindow(BibleReaderService(bible), speech=speech)
    qtbot.addWidget(window)
    return window, speech


def _speaking(window: MainWindow) -> list[bool]:
    verses = window.reader.verse_list
    return [bool(verses.item(row).data(SPEAKING_ROLE)) for row in range(verses.count())]


def test_reads_verse_by_verse_into_the_next_chapter(qtbot, tmp_path: Path) -> None:
    window, speech = _window(qtbot, tmp_path)
    window.player.continue_check.setChecked(True)
    window.player.toggle()
    assert speech.said == ["하나"]
    assert _speaking(window) == [True, False]
    assert window.reader.selected_references() == ()

    speech.finish()
    assert _speaking(window) == [False, True]
    speech.finish()
    assert window.reader.chapter == 2
    assert speech.said == ["하나", "둘", "셋"]
    speech.finish()
    assert window.player.state == "stopped"
    assert _speaking(window) == [False]


def test_skipping_and_early_pause_do_not_run_ahead(qtbot, tmp_path: Path) -> None:
    window, speech = _window(qtbot, tmp_path)
    window.player.toggle()
    speech.begin()
    window.player.step(1)
    assert speech.said == ["하나", "둘"]

    window.player.toggle()  # pause before the engine has started speaking
    speech.begin()
    assert speech.current == State.Paused
    window.player.toggle()
    assert speech.current == State.Speaking
    assert speech.said == ["하나", "둘"]

    window.player.stop()
    assert window.player.state == "stopped"
    assert speech.said == ["하나", "둘"]


def test_starts_at_selected_verse_and_stays_on_the_page_being_browsed(qtbot, tmp_path: Path) -> None:
    window, speech = _window(qtbot, tmp_path)
    window.reader.go_to("GEN", 1, 2)
    window.player.continue_check.setChecked(True)
    window.player.toggle()
    assert speech.said == ["둘"]
    window.reader.go_to("GEN", 2)
    window.reader.go_to("GEN", 1)
    assert _speaking(window) == [False, True]


def test_english_text_is_read_by_an_english_voice(qtbot, tmp_path: Path) -> None:
    window, speech = _window(qtbot, tmp_path)
    bible = SQLiteBibleRepository(SQLiteDatabase(tmp_path / "db.sqlite3"))
    bible.upsert_translation(BibleTranslation("KJV", "King James Version", "en", "KJV", "test", "none"))
    bible.upsert_verse(BibleVerse(BibleReference("KJV", "GEN", 1, 1), "In the [beginning]"))
    window.reader.reload()

    window.reader.translation_combo.setCurrentIndex(window.reader.translation_combo.findData("KJV"))
    window.player.toggle()
    assert speech.said == ["In the beginning"]
    assert speech.locale == QLocale("en_US")

    window.player.stop()
    window.reader.translation_combo.setCurrentIndex(window.reader.translation_combo.findData("t"))
    window.player.toggle()
    assert speech.said[-1] == "하나"
    assert speech.locale == QLocale("ko_KR")


def test_player_is_disabled_without_a_korean_voice(qtbot, tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)))
    qtbot.addWidget(window)
    assert not window.player.isEnabled()
    window.player.toggle()
