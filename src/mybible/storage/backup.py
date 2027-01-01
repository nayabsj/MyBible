"""Backup and restore of the user database, QT Markdown sources and documents.

Content is not included: it can be installed again.  A backup is one ZIP holding
a consistent user database snapshot, every ``.md`` file,
the files kept under 문서, and a manifest of their hashes.  Restore verifies the whole archive before it
touches live data, keeps a copy of the current data, and never deletes a QT file.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import zipfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from mybible.errors import BackupError, DatabaseMigrationError
from mybible.storage.database import SQLiteDatabase

_DATABASE = "user.db"
_LEGACY = "mybible.sqlite3"  # backups made before the split hold everything
_MANIFEST = "manifest.json"
_QT_ENTRY = re.compile(r"^qt/[^/\\:]+\.md$")
_DOCUMENT_ENTRY = re.compile(r"^documents/(?!\.\.?$)[^/\\:]+$")
AUTO_BACKUPS_KEPT = 14


@dataclass(frozen=True, slots=True)
class BackupInfo:
    path: Path
    qts: int
    missing: tuple[str, ...]  # QT ids whose Markdown file was not found


@dataclass(frozen=True, slots=True)
class RestoreReport:
    qts: int
    previous: Path  # where the data replaced by this restore was kept


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


class BackupService:
    def __init__(
        self, database: SQLiteDatabase, qt_root: Path, backup_dir: Path, documents: Path | None = None
    ) -> None:
        self._database = database
        self._documents = Path(documents) if documents else None
        self._qt_root = Path(qt_root)
        self.backup_dir = Path(backup_dir)

    def create(self, target: Path | None = None) -> BackupInfo:
        target = Path(target) if target else self.backup_dir / f"mybible-{_stamp()}.zip"
        partial = target.with_name(target.name + ".tmp")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory() as work:
                snapshot = Path(work) / _DATABASE
                with closing(self._database.connect()) as source, closing(sqlite3.connect(snapshot)) as copy:
                    source.backup(copy)
                    ids = [row[0] for row in copy.execute("SELECT qt_id FROM qts")]
                contents = {_DATABASE: snapshot.read_bytes()}
                for path in sorted(self._qt_root.glob("*.md")):
                    contents[f"qt/{path.name}"] = path.read_bytes()
                if self._documents and self._documents.is_dir():
                    for path in sorted(p for p in self._documents.iterdir() if p.is_file()):
                        contents[f"documents/{path.name}"] = path.read_bytes()
            missing = tuple(qt_id for qt_id in ids if f"qt/{qt_id}.md" not in contents)
            manifest = {
                "app": "MyBible",
                "created_at": datetime.now().astimezone().isoformat(),
                "files": {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()},
            }
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, data in contents.items():
                    archive.writestr(name, data)
                archive.writestr(_MANIFEST, json.dumps(manifest, ensure_ascii=False))
            partial.replace(target)
        except (OSError, sqlite3.Error) as error:
            raise BackupError(f"백업하지 못했습니다: {error}") from error
        finally:
            partial.unlink(missing_ok=True)
        return BackupInfo(target, len(ids), missing)

    def auto_backup(self) -> BackupInfo | None:
        """Keep one backup per day while there are QTs to protect."""
        try:
            with self._database.connection() as connection:
                rows = connection.execute("SELECT qt_id FROM qts").fetchall()
                changed = connection.execute(
                    "SELECT EXISTS (SELECT 1 FROM user_videos) OR EXISTS (SELECT 1 FROM user_hymns)"
                    " OR EXISTS (SELECT 1 FROM highlights) OR EXISTS (SELECT 1 FROM bookmarks)"
                    " OR EXISTS (SELECT 1 FROM reading_log)"
                ).fetchone()[0]
        except sqlite3.Error as error:
            raise BackupError(f"백업하지 못했습니다: {error}") from error
        documents = bool(self._documents and self._documents.is_dir() and any(self._documents.iterdir()))
        if not (rows or changed or documents):
            return None
        # A damaged state must not replace a good backup made earlier today.
        lost = [row[0] for row in rows if not (self._qt_root / f"{row[0]}.md").is_file()]
        if lost:
            raise BackupError(f"노트 원본 {len(lost)}개를 찾을 수 없어 자동 백업을 건너뛰었습니다.")
        info = self.create(self.backup_dir / f"auto-{datetime.now():%Y-%m-%d}.zip")
        for old in sorted(self.backup_dir.glob("auto-*.zip"))[:-AUTO_BACKUPS_KEPT]:
            old.unlink(missing_ok=True)
        return info

    def restore(self, archive_path: Path) -> RestoreReport:
        try:
            with TemporaryDirectory() as work:
                snapshot = Path(work) / _DATABASE
                files = self._verify(Path(archive_path), snapshot)
                count = self._relocate(snapshot)
                previous = self._keep_current()
                self._qt_root.mkdir(parents=True, exist_ok=True)
                for name, data in files.items():
                    if name.startswith("documents/"):
                        if self._documents is None:
                            continue
                        self._documents.mkdir(parents=True, exist_ok=True)
                        target = self._documents / name.removeprefix("documents/")
                    else:
                        target = self._qt_root / name.removeprefix("qt/")
                    partial = target.with_name(target.name + ".tmp")
                    partial.write_bytes(data)
                    partial.replace(target)
                with closing(sqlite3.connect(snapshot)) as source, closing(self._database.connect()) as live:
                    source.backup(live)
        except (OSError, sqlite3.Error, zipfile.BadZipFile, ValueError, KeyError, DatabaseMigrationError) as error:
            raise BackupError(f"복원하지 못했습니다: {error}") from error
        return RestoreReport(count, previous)

    def _verify(self, archive_path: Path, snapshot: Path) -> dict[str, bytes]:
        """Check the archive, write its database to ``snapshot``, return the QT files."""
        with zipfile.ZipFile(archive_path) as archive:
            manifest = json.loads(archive.read(_MANIFEST))
            files = manifest.get("files", {}) if isinstance(manifest, dict) else {}
            stored = next((name for name in (_DATABASE, _LEGACY) if name in files), None)
            if stored is None or manifest.get("app") != "MyBible":
                raise BackupError("MyBible 백업 파일이 아닙니다.")
            contents: dict[str, bytes] = {}
            for name, digest in manifest["files"].items():
                if name != stored and not (_QT_ENTRY.match(name) or _DOCUMENT_ENTRY.match(name)):
                    raise BackupError(f"백업에 허용되지 않는 항목이 있습니다: {name}")
                contents[name] = archive.read(name)
                if hashlib.sha256(contents[name]).hexdigest() != digest:
                    raise BackupError(f"백업이 손상되었습니다: {name}")
        snapshot.write_bytes(contents.pop(stored))
        with closing(sqlite3.connect(snapshot)) as connection:
            if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("백업의 데이터베이스가 손상되었습니다.")
            if not connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'schema_version'").fetchone():
                raise BackupError("MyBible 데이터베이스가 아닙니다.")
        return contents

    def _relocate(self, snapshot: Path) -> int:
        """Upgrade the snapshot and point its QT rows at this computer's folder."""
        database = SQLiteDatabase(snapshot, self._database.content_path)
        database.migrate()
        with database.connection() as connection:
            ids = [row[0] for row in connection.execute("SELECT qt_id FROM qts")]
            for qt_id in ids:
                if not _QT_ENTRY.match(f"qt/{qt_id}.md"):
                    raise BackupError("백업에 잘못된 노트 식별자가 있습니다.")
                connection.execute(
                    "UPDATE qts SET markdown_path = ? WHERE qt_id = ?", (str(self._qt_root / f"{qt_id}.md"), qt_id)
                )
        return len(ids)

    def _keep_current(self) -> Path:
        try:
            return self.create(self.backup_dir / f"before-restore-{_stamp()}.zip").path
        except BackupError:
            # The current data is too damaged to snapshot: keep the raw files instead.
            folder = self.backup_dir / f"damaged-{_stamp()}"
            folder.mkdir(parents=True)
            if self._qt_root.is_dir():
                shutil.copytree(self._qt_root, folder / "qt")
            if self._database.path.is_file():
                shutil.copy2(self._database.path, folder / _DATABASE)
                self._database.path.unlink()
            return folder
