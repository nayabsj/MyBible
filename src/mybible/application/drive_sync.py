"""Deciding what may safely move between this computer and Google Drive.

Every upload is a new backup ZIP, so nothing on Drive is ever overwritten.
A fingerprint of what the user made tells which side changed since the last
exchange; when both did, neither is replaced without asking.
"""

from __future__ import annotations

import hashlib
import json
import platform
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from mybible.errors import BackupError
from mybible.storage.backup import BackupService
from mybible.storage.database import SQLiteDatabase
from mybible.storage.google_drive import DriveFile, GoogleDrive

PREFIX = "mybible-personal-"
KEPT = 10
# User tables that count as a change. Visit history is left out on purpose:
# just reading would otherwise make every computer look edited.
_TABLES = (
    "qts", "qt_references", "qt_tags", "highlights", "bookmarks", "user_videos", "user_hymns", "user_hymn_videos",
    "reading_plans", "reading_rows", "reading_marks", "reading_log",
)
# What a fresh install never has; the example reading plans do not count.
_MADE_BY_USER = ("qts", "highlights", "bookmarks", "user_videos", "user_hymns", "reading_log")
_IGNORED_COLUMNS = {"markdown_path"}  # differs between computers

NOTHING, UPLOAD, DOWNLOAD, CONFLICT = "nothing", "upload", "download", "conflict"


@dataclass(frozen=True, slots=True)
class Check:
    action: str
    remote: DriveFile | None
    local: str  # fingerprint of this computer's data


class DriveSync:
    def __init__(
        self, drive: GoogleDrive, database: SQLiteDatabase, backup: BackupService, qt_root: Path,
        documents: Path | None, state_file: Path,
    ) -> None:
        self.drive = drive
        self._database = database
        self._backup = backup
        self._qt_root = Path(qt_root)
        self._documents = Path(documents) if documents else None
        self._state_file = Path(state_file)

    # -- what is here -----------------------------------------------------
    def fingerprint(self) -> str:
        digest = hashlib.sha256()
        with closing(self._database.connect()) as connection:
            for table in _TABLES:
                columns = [row["name"] for row in connection.execute(f"PRAGMA main.table_info({table})")
                           if row["name"] not in _IGNORED_COLUMNS]
                rows = sorted(
                    repr(tuple(row)) for row in connection.execute(f"SELECT {', '.join(columns)} FROM main.{table}")
                )
                digest.update(json.dumps([table, rows]).encode())
            notes = sorted(row["qt_id"] for row in connection.execute("SELECT qt_id FROM main.qts"))
        files = [self._qt_root / f"{qt_id}.md" for qt_id in notes]
        if self._documents and self._documents.is_dir():
            files += sorted(path for path in self._documents.iterdir() if path.is_file())
        for path in files:
            if path.is_file():
                digest.update(path.name.encode() + hashlib.sha256(path.read_bytes()).digest())
        return digest.hexdigest()

    def _is_untouched(self) -> bool:
        with closing(self._database.connect()) as connection:
            if any(connection.execute(f"SELECT 1 FROM main.{table} LIMIT 1").fetchone() for table in _MADE_BY_USER):
                return False
        return not (self._documents and self._documents.is_dir() and any(self._documents.iterdir()))

    # -- what to do ---------------------------------------------------------
    def check(self) -> Check:
        local = self.fingerprint()
        found = self.drive.list_files(PREFIX)
        if not found:
            return Check(UPLOAD, None, local)
        remote = found[0]
        theirs = remote.properties.get("fingerprint")
        if theirs == local:
            self._remember(local, local)
            return Check(NOTHING, remote, local)
        state = self._state()
        if not state:  # first exchange from this computer
            return Check(DOWNLOAD if self._is_untouched() else CONFLICT, remote, local)
        changed_here = local != state.get("local")
        changed_there = theirs != state.get("remote")
        if changed_here and changed_there:
            return Check(CONFLICT, remote, local)
        if changed_there:
            return Check(DOWNLOAD, remote, local)
        return Check(UPLOAD if changed_here else NOTHING, remote, local)

    def upload(self) -> DriveFile:
        local = self.fingerprint()
        with TemporaryDirectory() as work:
            info = self._backup.create(Path(work) / "personal.zip")
            if info.missing:
                raise BackupError(f"노트 원본 {len(info.missing)}개를 찾을 수 없어 드라이브에 올리지 않았습니다.")
            name = f"{PREFIX}{datetime.now():%Y%m%d-%H%M%S}.zip"
            sent = self.drive.upload(info.path, name, {"fingerprint": local, "device": platform.node()[:30]})
        self._remember(local, local)
        for old in self.drive.list_files(PREFIX)[KEPT:]:
            self.drive.trash(old.file_id)
        return sent

    def download(self, remote: DriveFile) -> Path:
        """Fetch into the backup folder; restoring it is the caller's step."""
        self._backup.backup_dir.mkdir(parents=True, exist_ok=True)
        target = self._backup.backup_dir / f"drive-{datetime.now():%Y%m%d-%H%M%S}.zip"
        self.drive.download(remote.file_id, target)
        return target

    def restored(self, remote: DriveFile) -> None:
        """Call after ``remote`` was restored here."""
        self._remember(self.fingerprint(), remote.properties.get("fingerprint", ""))

    def sign_out(self) -> None:
        self.drive.sign_out()
        self._state_file.unlink(missing_ok=True)  # another account starts afresh

    def _state(self) -> dict[str, str]:
        try:
            state = json.loads(self._state_file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def _remember(self, local: str, remote: str) -> None:
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        self._state_file.write_text(json.dumps({"local": local, "remote": remote}), "utf-8")
