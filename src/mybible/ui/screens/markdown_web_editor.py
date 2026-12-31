"""WYSIWYG Markdown editing with the bundled Toast UI Editor (works offline)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QVBoxLayout, QWidget

# The WYSIWYG editor drops or breaks these: HTML, footnotes and front matter.
_UNSUPPORTED = re.compile(r"<!--|</?[A-Za-z][A-Za-z0-9-]*(\s[^<>]*)?/?>|^\[\^|\A---[ \t]*\n", re.MULTILINE)


# The editor itself writes <br> for a line break inside a table cell.
_CELL_BREAK = re.compile(r"^\|.*$", re.MULTILINE)


def is_supported(markdown: str) -> bool:
    markdown = _CELL_BREAK.sub(lambda row: row[0].replace("<br>", " "), markdown)
    return _UNSUPPORTED.search(markdown) is None


# A table header without any cell, which would cut the whole table down to one column.
_NO_HEADER = re.compile(r"^\|[ \t]*\n\|[ \t]*\n(?=(\|.*\|)[ \t]*$)", re.MULTILINE)


def repair_tables(markdown: str) -> str:
    """Give such a table an empty header as wide as its first row."""
    def header(match: re.Match) -> str:
        columns = len(re.findall(r"(?<!\\)\|", match[1])) - 1
        return "|" + "  |" * columns + "\n|" + " --- |" * columns + "\n"

    return _NO_HEADER.sub(header, markdown)


_PAGE = Path(__file__).resolve().parent.parent / "editor" / "editor.html"


class _Page(QWebEnginePage):
    def acceptNavigationRequest(self, url: QUrl, kind, is_main_frame: bool) -> bool:
        """Links inside a note must never replace the editor page."""
        return url.isLocalFile() and Path(url.toLocalFile()) == _PAGE


class _Bridge(QObject):
    def __init__(self, owner: "MarkdownWebEditor") -> None:
        super().__init__(owner)
        self._owner = owner

    @Slot()
    def ready(self) -> None:
        self._owner._on_ready()

    @Slot(int, str, bool)
    def changed(self, token: int, markdown: str, unchanged: bool) -> None:
        if token == self._owner._token:  # ignore reports about a replaced document
            self._owner.edited.emit(markdown, unchanged)

    @Slot(int)
    def unsupported(self, token: int) -> None:
        if token == self._owner._token:
            self._owner.rejected.emit()

    @Slot()
    def save(self) -> None:
        self._owner.save_requested.emit()


class MarkdownWebEditor(QWidget):
    edited = Signal(str, bool)  # markdown, same as when loaded
    save_requested = Signal()
    failed = Signal()  # the editor page itself did not load
    rejected = Signal()  # this one document could not be opened

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ready = False
        self._token = 0
        self._markdown = ""
        self._dark = False
        self.view = QWebEngineView(self)
        page = _Page(self.view)
        self._channel = QWebChannel(page)
        self._bridge = _Bridge(self)
        self._channel.registerObject("bridge", self._bridge)
        page.setWebChannel(self._channel)
        self.view.setPage(page)
        self.view.loadFinished.connect(lambda ok: None if ok else self.failed.emit())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.view.load(QUrl.fromLocalFile(str(_PAGE)))

    @staticmethod
    def prepare(parent: QWidget) -> None:
        """Without this the window is rebuilt (and flashes) when a browser is first added."""
        QQuickWidget(parent).hide()

    def set_markdown(self, markdown: str, dark: bool) -> None:
        self._markdown, self._dark = markdown, dark
        self._token += 1
        if self._ready:
            self._run("load", markdown, self._token, dark)

    def insert_markdown(self, markdown: str) -> None:
        if self._ready:
            self._run("insert", markdown)

    def set_theme(self, dark: bool) -> None:
        self._dark = dark
        if self._ready:
            self._run("theme", dark)

    def _on_ready(self) -> None:
        self._ready = True
        self._run("load", self._markdown, self._token, self._dark)

    def _run(self, function: str, *arguments) -> None:
        values = ",".join(json.dumps(value) for value in arguments)
        self.view.page().runJavaScript(f"window.mybible.{function}({values})")
