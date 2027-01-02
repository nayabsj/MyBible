"""Application configuration and local filesystem locations."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


APP_NAME = "MyBible"


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Locations for local application data.

    Source code and a user's private data intentionally live in separate roots.
    The QT Markdown directory is reserved here, but this module never reads or
    writes QT content.
    """

    root: Path
    database: Path
    qt_markdown: Path
    backups: Path
    logs: Path

    @classmethod
    def default(cls) -> "AppPaths":
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return cls.for_root(base / APP_NAME)

    @classmethod
    def for_root(cls, root: Path) -> "AppPaths":
        root = Path(root)
        data = root / "data"
        return cls(
            root=root,
            database=data / "user.db",
            qt_markdown=data / "qt",
            backups=data / "backups",
            logs=root / "logs",
        )

    @property
    def documents(self) -> Path:
        return self.database.parent / "documents"

    @property
    def google_client(self) -> Path:
        """The OAuth client file from Google Cloud; kept outside the source tree."""
        return self.root / "google-client.json"

    def ensure_directories(self) -> None:
        """Create application directories without creating or modifying QT files."""
        for directory in (self.database.parent, self.qt_markdown, self.backups, self.logs):
            directory.mkdir(parents=True, exist_ok=True)
