"""Publishing a new installer on Drive, and fetching it on the other computers.

The installer is one file on Drive whose content is replaced for every release,
so the family shares it once.  That is done either from the app or on Drive's own
page ("manage versions"), where the version is read from the file's name.  Only
that file, pinned by its id, is ever run, and only after its bytes match the
checksum Drive holds for it.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from mybible import __version__
from mybible.errors import DriveError
from mybible.storage.database import SQLiteDatabase
from mybible.storage.google_drive import GoogleDrive, file_id_from_link

_NAME = re.compile(r"MyBible-Setup-(\d+\.\d+\.\d+)\.exe")
_IN_NAME = re.compile(r"MyBible-Setup-(\d+\.\d+\.\d+)")  # Drive may add " (1)"
_KEY = "installer"  # in content_info, so the base data carries it to the family
Progress = Callable[[int, int], object]  # bytes so far, bytes in all


def _number(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        return ()


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _version_of(found: dict) -> str:
    """The highest version the file names: a hand upload leaves the app's own note stale."""
    versions = [found.get("appProperties", {}).get("version", "")]
    for name in (found.get("name", ""), found.get("originalFilename", "")):
        named = _IN_NAME.search(name)
        if named:
            versions.append(named[1])
    return max(versions, key=_number)


@dataclass(frozen=True, slots=True)
class Release:
    file_id: str
    version: str
    size: int
    sha256: str


class AppUpdater:
    def __init__(
        self, drive: GoogleDrive, database: SQLiteDatabase, folder: Path, current: str = __version__,
        bundled: Path | None = None,
    ) -> None:
        self.drive = drive
        self._database = database
        self._folder = Path(folder)
        self.current = current
        self._bundled = bundled  # the link the installer brought

    # -- which file --------------------------------------------------------
    @property
    def _source_file(self) -> Path:
        return self._database.path.with_name("update-source.json")

    def source(self) -> str | None:
        """The installer's file id: entered here, else brought by the installer or the base data."""
        for path in (self._source_file, self._bundled):
            if path is None:
                continue
            try:
                return str(json.loads(path.read_text("utf-8"))["file_id"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        with self._database.connection() as connection:
            row = connection.execute("SELECT value FROM content.content_info WHERE key = ?", (_KEY,)).fetchone()
        return row["value"] if row else None

    def set_source(self, link: str) -> bool:
        file_id = file_id_from_link(link)
        if file_id is None:
            return False
        self._remember(file_id)
        return True

    def forget_source(self) -> None:
        """Drop a link entered here, so that it can be entered again."""
        self._source_file.unlink(missing_ok=True)

    def _remember(self, file_id: str) -> None:
        self._source_file.write_text(json.dumps({"file_id": file_id}), "utf-8")

    # -- the other computers ------------------------------------------------
    def check(self) -> Release | None:
        """The published version when it is newer than this one."""
        file_id = self.source()
        if file_id is None:
            return None
        found = self.drive.file_info(file_id)
        version = _version_of(found)
        if not _number(version):
            raise DriveError("버전을 알 수 없습니다. 파일 이름이 MyBible-Setup-1.2.3.exe 형식이어야 합니다.")
        if _number(version) <= _number(self.current):
            return None
        checksum = found.get("sha256Checksum") or found.get("appProperties", {}).get("sha256", "")
        return Release(file_id, version, int(found.get("size", 0)), checksum)

    def download(self, release: Release, progress: Progress | None = None) -> Path:
        self._folder.mkdir(parents=True, exist_ok=True)
        for old in self._folder.glob("MyBible-Setup-*"):
            old.unlink(missing_ok=True)
        target = self._folder / f"MyBible-Setup-{release.version}.exe"
        partial = target.with_suffix(".part")
        try:
            self.drive.download_to(release.file_id, partial, progress)
            if partial.stat().st_size != release.size or _checksum(partial) != release.sha256:
                raise DriveError("받은 설치 파일이 드라이브의 것과 다릅니다. 설치하지 않았습니다.")
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
        return target

    # -- the administrator ----------------------------------------------------
    def publish(self, installer: Path, progress: Progress | None = None) -> tuple[str, str]:
        """Put a built installer on Drive; returns its file id and version."""
        installer = Path(installer)
        named = _NAME.fullmatch(installer.name)
        if named is None:
            raise DriveError("MyBible-Setup-버전.exe 이름의 설치 파일을 골라 주세요.")
        version = named[1]
        published = self.drive.own_installer()
        if published is not None:
            there = published.get("appProperties", {}).get("version", "")
            if _number(version) <= _number(there):
                raise DriveError(f"드라이브에 이미 {there} 버전이 있습니다. 더 높은 버전만 배포할 수 있습니다.")
        properties = {"kind": _KEY, "version": version, "sha256": _checksum(installer)}
        file_id = self.drive.publish(
            installer, "MyBible-Setup.exe", properties, published["id"] if published else None, progress
        )
        self._remember(file_id)
        with self._database.connection() as connection:
            connection.execute("INSERT OR REPLACE INTO content.content_info VALUES (?, ?)", (_KEY, file_id))
        return file_id, version
