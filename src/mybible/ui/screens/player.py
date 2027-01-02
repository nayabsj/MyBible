"""Read the Bible text aloud with an operating system voice for its language."""

from __future__ import annotations

from PySide6.QtCore import QLocale
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QWidget

from mybible.domain.bible import BibleVerse, split_headings
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button

_RATES = (("느리게", -0.3), ("보통", 0.0), ("조금 빠르게", 0.3), ("빠르게", 0.6))
_STOPPED, _PLAYING, _PAUSED = "stopped", "playing", "paused"


def create_speech_engine(parent=None) -> QTextToSpeech | None:
    """Return a Windows speech engine with a Korean voice, if there is one."""
    korean = QLocale(QLocale.Language.Korean)
    for name in ("winrt", "sapi"):
        if name not in QTextToSpeech.availableEngines():
            continue
        engine = QTextToSpeech(name, parent)
        if any(locale.language() == korean.language() for locale in engine.availableLocales()):
            engine.setLocale(korean)
            return engine
        engine.deleteLater()
    return None


class BiblePlayer(QWidget):
    """Speaks one verse at a time; the reader can be browsed while it plays."""

    def __init__(self, reader: BibleReaderWidget, engine: QTextToSpeech | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reader = reader
        self._engine = engine
        self._verses: list[BibleVerse] = []
        self._index = 0
        self.state = _STOPPED
        # Set once the engine reports speech for the current verse, so that the
        # "ready" signal of a cancelled or not yet started verse is ignored.
        self._spoke = False

        self.play_button = ghost_button("▶ 낭독", "재생 / 일시정지 (Ctrl+P). 선택한 절부터 읽습니다", self.toggle)
        self.stop_button = ghost_button("■ 정지", "정지", self.stop)
        self.previous_button = ghost_button("◀ 이전 절", "이전 절", lambda: self.step(-1))
        self.next_button = ghost_button("다음 절 ▶", "다음 절", lambda: self.step(1))
        self.rate_combo = QComboBox()
        self.rate_combo.setToolTip("읽는 속도")
        for label, rate in _RATES:
            self.rate_combo.addItem(label, rate)
        self.rate_combo.setCurrentIndex(1)
        self.continue_check = QCheckBox("다음 장 이어 읽기")
        self.now_label = QLabel()
        self.now_label.setProperty("role", "secondary")
        self.now_label.setWordWrap(True)  # a long message must not widen the window

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self.play_button, self.stop_button, self.previous_button, self.next_button):
            layout.addWidget(widget)
        layout.addWidget(self.now_label, 1)
        layout.addWidget(self.continue_check)
        layout.addWidget(self.rate_combo)

        if engine is None:
            self.setEnabled(False)
            self.now_label.setText("한국어 음성을 찾을 수 없습니다. Windows 설정 → 시간 및 언어 → 음성에서 추가하세요.")
        else:
            engine.stateChanged.connect(self._on_engine_state)
            self.rate_combo.currentIndexChanged.connect(lambda _: engine.setRate(self.rate_combo.currentData()))
        self._update_buttons()

    # -- controls ---------------------------------------------------------
    def toggle(self) -> None:
        if self._engine is None:
            return
        if self.state == _PLAYING:
            self.state = _PAUSED
            self._engine.pause(QTextToSpeech.BoundaryHint.Immediate)
        elif self.state == _PAUSED:
            self.state = _PLAYING
            if self._engine.state() == QTextToSpeech.State.Paused:
                self._engine.resume()
            else:
                self._say()
        else:
            self._start()
        self._update_buttons()

    def stop(self) -> None:
        if self._engine is None:
            return
        self.state = _STOPPED
        self._cancel()
        self._verses = []
        self._reader.mark_speaking(None)
        self.now_label.setText("")
        self._update_buttons()

    def step(self, step: int) -> None:
        if self.state == _STOPPED:
            return
        self._index = min(max(self._index + step, 0), len(self._verses) - 1)
        self._cancel()
        if self.state == _PLAYING:
            self._say()
        else:
            self._show_current()

    # -- playback ---------------------------------------------------------
    def _start(self) -> None:
        reader = self._reader
        if reader.showing_results or reader.chapter is None:
            self.now_label.setText("읽을 장을 먼저 여세요.")
            return
        selected = reader.selected_references()
        self._load(reader.book_id, reader.chapter)
        if not self._verses:
            return
        if selected:
            first = selected[0].verse
            self._index = next((i for i, v in enumerate(self._verses) if v.reference.overlaps(first, first)), 0)
        if not self._use_voice(self._verses[self._index]):
            return
        self.state = _PLAYING
        self._say()

    def _use_voice(self, verse: BibleVerse) -> bool:
        """Switch the engine to the language of the text, if Windows has a voice for it."""
        wanted = QLocale(self._reader.language_of(verse.reference.translation_id))
        voices = [l for l in self._engine.availableLocales() if l.language() == wanted.language()]
        if not voices:
            name = QLocale.languageToString(wanted.language())
            self.now_label.setText(f"{name} 음성이 없습니다. Windows 설정 → 시간 및 언어 → 음성에서 추가하세요.")
            return False
        self._engine.setLocale(wanted if wanted in voices else voices[0])
        return True

    def _load(self, book_id: str, chapter: int) -> None:
        self._verses = self._reader.chapter_verses(book_id, chapter)
        self._index = 0

    def _say(self) -> None:
        self._spoke = False
        self._show_current()
        text = self._verses[self._index].text
        spoken = " ".join(body for _, body in split_headings(text) if body)
        self._engine.say(spoken.replace("[", "").replace("]", ""))  # KJV italics markers

    def _cancel(self) -> None:
        self._spoke = False
        self._engine.stop()

    def _show_current(self) -> None:
        reference = self._verses[self._index].reference
        self.now_label.setText(self._reader.format_reference(reference))
        self._reader.mark_speaking(reference)

    def _advance(self) -> None:
        if self._index + 1 < len(self._verses):
            self._index += 1
            self._say()
            return
        current = self._verses[self._index].reference
        following = None
        if self.continue_check.isChecked():
            following = self._reader.neighbour_chapter(current.book_id, current.chapter, 1)
        if following is None:
            self.stop()
            return
        # Turn the page only if the listener is still looking at what was read.
        watching = (self._reader.book_id, self._reader.chapter) == (current.book_id, current.chapter)
        self._load(*following)
        if not (self._verses and self._use_voice(self._verses[0])):  # the translation may have changed
            message = self.now_label.text()
            self.stop()
            self.now_label.setText(message)
            return
        if watching and not self._reader.showing_results:
            self._reader.go_to(*following)
        self._say()

    def _on_engine_state(self, state: QTextToSpeech.State) -> None:
        if state == QTextToSpeech.State.Speaking:
            if self.state == _PLAYING:
                self._spoke = True
            elif self.state == _PAUSED:
                self._engine.pause(QTextToSpeech.BoundaryHint.Immediate)  # pause was pressed before speech began
        elif state == QTextToSpeech.State.Ready:
            if self.state == _PLAYING and self._spoke:
                self._advance()
        elif state == QTextToSpeech.State.Error:
            message = self._engine.errorString()
            self.stop()
            self.now_label.setText(f"낭독하지 못했습니다: {message}")

    def _update_buttons(self) -> None:
        self.play_button.setText({_PLAYING: "일시정지", _PAUSED: "▶ 계속"}.get(self.state, "▶ 낭독"))
        for button in (self.stop_button, self.previous_button, self.next_button):
            button.setEnabled(self.state != _STOPPED)
