"""Build dist/installer/MyBible-Setup-<version>.exe.

Needs PyInstaller in the virtual environment and Inno Setup 6.  If this computer
has a google-client.json, beside the installed MyBible or else in
%LOCALAPPDATA%\\MyBible, it goes into the installer, never into the repository;
pass --no-client to leave it out.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import PySide6

ROOT = Path(__file__).resolve().parent.parent
LOCAL = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))


# The uninstall entry Inno Setup writes, named after AppId in mybible.iss.
_UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{8D1C6A52-3E0B-4C4E-9C6B-2B7F4A9E51D3}_is1"


def _installed_folder() -> Path | None:
    """Where MyBible is installed for this user, wherever that was chosen."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _UNINSTALL) as key:
            return Path(winreg.QueryValueEx(key, "InstallLocation")[0])
    except (ImportError, OSError):
        return None


def _client_file() -> Path | None:
    folders = [_installed_folder(), LOCAL / "MyBible"]
    return next((f / "google-client.json" for f in folders if f and (f / "google-client.json").is_file()), None)


_KEPT_LOCALES = {"ko.pak", "en-US.pak", "en-GB.pak"}


def _prune(app: Path) -> int:
    """Drop what PySide6 brings that a user never loads; returns the bytes saved."""
    pyside = app / "_internal" / "PySide6"
    unused = [*pyside.glob("resources/*.debug.pak"), *pyside.glob("resources/qtwebengine_devtools_resources.pak")]
    unused += [f for f in pyside.glob("translations/qtwebengine_locales/*.pak") if f.name not in _KEPT_LOCALES]
    saved = sum(f.stat().st_size for f in unused)
    for file in unused:
        file.unlink()
    return saved


def _compiler() -> str:
    found = shutil.which("ISCC")
    for base in (LOCAL / "Programs", Path(r"C:\Program Files (x86)"), Path(r"C:\Program Files")):
        candidate = base / "Inno Setup 6" / "ISCC.exe"
        if not found and candidate.is_file():
            found = str(candidate)
    if not found:
        raise SystemExit("Inno Setup 6 was not found (winget install JRSoftware.InnoSetup).")
    return found


def main() -> None:
    compiler = _compiler()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    work = ROOT / "build" / "pyinstaller"
    # Loaded by name at run time, so PyInstaller does not find it by itself.
    webview = Path(PySide6.__file__).parent / "plugins" / "webview"
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "MyBible",
         "--icon", str(ROOT / "MyBible.ico"),
         "--paths", str(ROOT / "src"), "--collect-data", "mybible",
         "--add-binary", f"{webview}{os.pathsep}PySide6/plugins/webview", "--distpath", str(ROOT / "dist"),
         "--workpath", str(work), "--specpath", str(work), str(ROOT / "packaging" / "entry.py")],
        check=True, env=environment, cwd=ROOT,
    )
    print(f"left out {_prune(ROOT / 'dist' / 'MyBible') // 1_000_000}MB of unused files")
    command = [compiler, f"/DVersion={version}", str(ROOT / "packaging" / "mybible.iss")]
    client = None if "--no-client" in sys.argv else _client_file()
    if client:
        command.insert(1, f"/DClientFile={client}")
    subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
