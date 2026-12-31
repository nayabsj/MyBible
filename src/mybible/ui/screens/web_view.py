"""The browser that plays YouTube videos.

Qt WebEngine cannot decode H.264, and many recordings come in nothing else, so
on Windows the video is shown by Edge's WebView2 instead.  Where that is not
available, Qt WebEngine is used as before.
"""

from __future__ import annotations

import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QVBoxLayout, QWidget

_RUNTIME = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_use_webview2 = False
_server: ThreadingHTTPServer | None = None
_pages: dict[str, str] = {}


def _runtime_installed() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    for hive, path in (
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + _RUNTIME),
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + _RUNTIME),
        (winreg.HKEY_CURRENT_USER, "Software\\" + _RUNTIME),
    ):
        try:
            with winreg.OpenKey(hive, path) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def prepare_web_view(profile: Path) -> bool:
    """Choose the browser; must run before the application object is created."""
    global _use_webview2
    if not _runtime_installed():
        return False
    try:
        from PySide6.QtWebView import QtWebView
    except ImportError:
        return False
    os.environ["QT_WEBVIEW_PLUGIN"] = "webview2"
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(profile)
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--autoplay-policy=no-user-gesture-required")
    QtWebView.initialize()
    _use_webview2 = True
    return True


class _PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        page = _pages.get(self.path.strip("/").split("?")[0])
        if page is None:
            self.send_error(404)
            return
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def _serve(key: str, page: str) -> str:
    """Offer ``page`` to this computer only.

    YouTube refuses an embed without a referrer, which a page handed over as a
    string does not have.
    """
    global _server
    if _server is None:
        _server = ThreadingHTTPServer(("127.0.0.1", 0), _PageHandler)
        threading.Thread(target=_server.serve_forever, daemon=True).start()
    _pages[key] = page
    # YouTube also refuses the numeric address, so the name is used.
    return f"http://localhost:{_server.server_port}/{key}"


class WebView2View(QWidget):
    """WebView2 behind the parts of ``QWebEngineView`` that the players use."""

    titleChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtWebView import QWebView

        self._browser = QWebView()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QWidget.createWindowContainer(self._browser, self))
        self._key = secrets.token_urlsafe(16)
        self._loads = 0
        self._title = ""
        # WebView2 does not announce title changes made by a script, so ask.
        self._poll = QTimer(self)
        self._poll.setInterval(500)
        self._poll.timeout.connect(lambda: self._browser.runJavaScript("document.title", self._report))

    def setHtml(self, html: str, base_url: QUrl | None = None) -> None:
        """Show ``html``; an empty string unloads the page.  ``base_url`` is unused."""
        self._title = ""
        if not html:
            self._poll.stop()
            _pages.pop(self._key, None)
            self._browser.setUrl(QUrl("about:blank"))
            return
        self._loads += 1
        self._browser.setUrl(QUrl(f"{_serve(self._key, html)}?n={self._loads}"))
        self._poll.start()

    def page(self) -> "WebView2View":
        return self

    def runJavaScript(self, script: str) -> None:
        self._browser.runJavaScript(script, lambda _result: None)

    def _report(self, title) -> None:
        if self._poll.isActive() and isinstance(title, str) and title and title != self._title:
            self._title = title
            self.titleChanged.emit(title)


def create_web_view(parent: QWidget) -> QWidget:
    if _use_webview2:
        return WebView2View(parent)
    view = QWebEngineView(parent)
    view.settings().setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
    return view
