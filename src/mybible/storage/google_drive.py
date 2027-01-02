"""Google sign-in and the few Drive calls MyBible needs, with the standard library only.

Sign-in follows the desktop flow: the browser returns to a port on this
computer, and PKCE ties the answer to this run.  ``drive.file``
covers the backups MyBible makes; ``drive.readonly`` is there to fetch the base
data ZIP somebody shared, and only that file is ever asked for.  The refresh token is kept in
Windows Credential Manager.  Tokens and authorization URLs are never logged.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event
from typing import Callable

from mybible.errors import DriveError, DriveLoginRequired

SCOPE = "https://www.googleapis.com/auth/drive.file"
READ_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN = "https://oauth2.googleapis.com/token"
_REVOKE = "https://oauth2.googleapis.com/revoke"
_FILES = "https://www.googleapis.com/drive/v3/files"
_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
_FOLDER_TYPE = "application/vnd.google-apps.folder"
FOLDER_NAME = "MyBible"
_TIMEOUT = 30
_UPLOAD_TIMEOUT = 300  # the limit covers sending a whole chunk
_CHUNK = 8 * 1024 * 1024  # Drive wants multiples of 256 KiB
_LOGIN_SECONDS = 300
_MAX_SHARED = 1024 * 1024 * 1024
_FILE_ID = re.compile(r"(?:/file/d/|[?&]id=)([A-Za-z0-9_-]{10,})")


def file_id_from_link(link: str) -> str | None:
    """The file a Drive sharing link points to, or None for any other text."""
    parts = urllib.parse.urlsplit(link.strip())
    if parts.scheme != "https" or parts.hostname not in ("drive.google.com", "drive.usercontent.google.com"):
        return None
    found = _FILE_ID.search(link)
    return found[1] if found else None


@dataclass(frozen=True, slots=True)
class DriveFile:
    file_id: str
    name: str
    created: str  # RFC 3339, as Drive reports it
    properties: dict[str, str]


# -- where the refresh token lives ------------------------------------------

class CredentialStore:
    """One generic credential in Windows Credential Manager."""

    def __init__(self, target: str = "MyBible/google-drive") -> None:
        self._target = target

    def load(self) -> str | None:
        ctypes, advapi, credential_type = self._api()
        found = ctypes.POINTER(credential_type)()
        if not advapi.CredReadW(self._target, 1, 0, ctypes.byref(found)):
            return None
        try:
            item = found.contents
            return ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("utf-8")
        finally:
            advapi.CredFree(found)

    def save(self, token: str) -> None:
        ctypes, advapi, credential_type = self._api()
        data = token.encode("utf-8")
        blob = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        item = credential_type()
        item.Type = 1  # generic
        item.TargetName = self._target
        item.CredentialBlobSize = len(data)
        item.CredentialBlob = blob
        item.Persist = 2  # this computer
        item.UserName = "MyBible"
        if not advapi.CredWriteW(ctypes.byref(item), 0):
            raise DriveError("로그인 정보를 Windows 자격 증명 관리자에 저장하지 못했습니다.")

    def clear(self) -> None:
        _, advapi, _ = self._api()
        advapi.CredDeleteW(self._target, 1, 0)

    @staticmethod
    def _api():
        if sys.platform != "win32":
            raise DriveError("구글 드라이브 연동은 Windows에서만 지원합니다.")
        import ctypes
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
            ]

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        pointer = ctypes.POINTER(Credential)
        advapi.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(pointer)]
        advapi.CredWriteW.argtypes = [pointer, wintypes.DWORD]
        advapi.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        advapi.CredFree.argtypes = [ctypes.c_void_p]
        return ctypes, advapi, Credential


# -- the service --------------------------------------------------------------

class GoogleDrive:
    def __init__(
        self,
        client_file: Path,
        store: CredentialStore | None = None,
        *,
        opener: Callable = urllib.request.urlopen,
        browser: Callable[[str], object] = webbrowser.open,
    ) -> None:
        self.client_file = Path(client_file)
        self._store = store or CredentialStore()
        self._open = opener
        self._browser = browser
        self._access: tuple[str, float] | None = None  # token, good until
        self._folder: str | None = None

    @property
    def configured(self) -> bool:
        return self.client_file.is_file()

    @property
    def signed_in(self) -> bool:
        return self.configured and self._store.load() is not None

    # -- sign-in ----------------------------------------------------------
    def sign_in(self, cancel: Event | None = None) -> None:
        """Open the browser and wait for the answer; blocks, so call it off the UI thread."""
        client = self._client()
        cancel = cancel or Event()
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        answer: dict[str, str] = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                mine = query.get("state") == state
                if mine:
                    answer.update(query)
                self.send_response(200 if mine else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                if mine:
                    text = "MyBible로 돌아가 주세요. 이 창은 닫아도 됩니다."
                    self.wfile.write(f"<meta charset='utf-8'><p>{text}</p>".encode())

            def log_message(self, *args) -> None:  # the request line holds the code
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.timeout = 0.5
            redirect = f"http://127.0.0.1:{server.server_port}"
            self._browser(_AUTH + "?" + urllib.parse.urlencode({
                "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
                "scope": f"{SCOPE} {READ_SCOPE}", "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
                "access_type": "offline", "prompt": "consent",
            }))
            deadline = time.monotonic() + _LOGIN_SECONDS
            while not answer:
                if cancel.is_set():
                    raise DriveError("로그인을 취소했습니다.")
                if time.monotonic() > deadline:
                    raise DriveError("로그인 시간이 지났습니다. 다시 시도해 주세요.")
                server.handle_request()
        if "code" not in answer:
            raise DriveError("Google에서 로그인을 허용하지 않았습니다.")
        tokens = self._token(client, {
            "grant_type": "authorization_code", "code": answer["code"],
            "code_verifier": verifier, "redirect_uri": redirect,
        })
        if SCOPE not in tokens.get("scope", "").split() or "refresh_token" not in tokens:
            raise DriveError("드라이브 권한이 허용되지 않았습니다. 다시 로그인해 권한을 체크해 주세요.")
        self._store.save(tokens["refresh_token"])
        self._remember(tokens)

    def sign_out(self) -> None:
        token = self._store.load()
        self._store.clear()
        self._access = self._folder = None
        if token:
            try:
                self._send("POST", _REVOKE, data=urllib.parse.urlencode({"token": token}).encode(),
                           headers={"Content-Type": "application/x-www-form-urlencoded"}, authorize=False)
            except DriveError:
                pass  # signed out here already; Google also lets it be removed in the account page

    # -- files ------------------------------------------------------------
    def list_files(self, prefix: str) -> list[DriveFile]:
        """Files in the MyBible folder whose name starts with ``prefix``, newest first."""
        query = f"'{self._folder_id()}' in parents and trashed = false"
        found = self._json("GET", _FILES, {
            "q": query, "orderBy": "createdTime desc", "pageSize": 100,
            "fields": "files(id,name,createdTime,appProperties)",
        })
        return [DriveFile(item["id"], item["name"], item.get("createdTime", ""), item.get("appProperties", {}))
                for item in found.get("files", []) if item["name"].startswith(prefix)]

    def upload(self, path: Path, name: str, properties: dict[str, str]) -> DriveFile:
        """Add a new file; nothing already on Drive is overwritten."""
        metadata = {"name": name, "parents": [self._folder_id()], "appProperties": properties}
        found = self._send_file("POST", _UPLOAD, metadata, path, "application/zip")
        return DriveFile(found["id"], name, "", dict(properties))

    def own_installer(self) -> dict | None:
        """The installer this account published, if any."""
        found = self._json("GET", _FILES, {
            "q": "appProperties has { key='kind' and value='installer' } and 'me' in owners and trashed = false",
            "fields": "files(id,appProperties)",
        }).get("files", [])
        return found[0] if found else None

    def publish(self, path: Path, name: str, properties: dict[str, str], file_id: str | None, progress=None) -> str:
        """Create a file, or give an existing one new content so that its sharing stays."""
        metadata = {"name": name, "appProperties": properties}
        if file_id is None:
            metadata["parents"] = [self._folder_id()]
            method, url = "POST", _UPLOAD
        else:
            method, url = "PATCH", f"{_UPLOAD}/{urllib.parse.quote(file_id)}"
        return self._send_file(method, url, metadata, path, "application/octet-stream", progress)["id"]

    def file_info(self, file_id: str) -> dict:
        url = f"{_FILES}/{urllib.parse.quote(file_id)}"
        return self._json("GET", url, {"fields": "name,originalFilename,size,sha256Checksum,appProperties", "supportsAllDrives": "true"})

    def download_to(self, file_id: str, target: Path, progress=None) -> None:
        """Write a large file to disk piece by piece."""
        url = f"{_FILES}/{urllib.parse.quote(file_id)}?alt=media&supportsAllDrives=true"
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {self._access_token()}"})
        try:
            with self._open(request, timeout=_TIMEOUT) as response, Path(target).open("wb") as out:
                total, done = int(response.headers.get("Content-Length") or 0), 0
                while block := response.read(1024 * 1024):
                    out.write(block)
                    done += len(block)
                    if progress:
                        progress(done, total)
        except (urllib.error.URLError, OSError) as error:
            raise DriveError("설치 파일을 받지 못했습니다. 인터넷 연결과 공유 설정을 확인해 주세요.") from error

    def _send_file(self, method: str, url: str, metadata: dict, path: Path, kind: str, progress=None) -> dict:
        """Resumable upload in chunks, so that a slow line does not run into the time limit."""
        total = Path(path).stat().st_size
        _, headers = self._send(
            method, f"{url}?uploadType=resumable", data=json.dumps(metadata).encode(),
            headers={"Content-Type": "application/json; charset=utf-8", "X-Upload-Content-Length": str(total),
                     "X-Upload-Content-Type": kind},
        )
        session = headers.get("Location")
        if not session:
            raise DriveError("드라이브가 올리기 주소를 주지 않았습니다.")
        sent, body = 0, b""
        with Path(path).open("rb") as source:
            while sent < total:
                chunk = source.read(_CHUNK)
                body, _ = self._send(
                    "PUT", session, data=chunk, timeout=_UPLOAD_TIMEOUT, unfinished=308,
                    headers={"Content-Type": kind, "Content-Range": f"bytes {sent}-{sent + len(chunk) - 1}/{total}"},
                )
                sent += len(chunk)
                if progress:
                    progress(sent, total)
        if not body:
            raise DriveError("올리기가 끝나지 않았습니다. 다시 시도해 주세요.")
        return json.loads(body)

    def download(self, file_id: str, target: Path) -> None:
        body, _ = self._send("GET", f"{_FILES}/{urllib.parse.quote(file_id)}?alt=media")
        Path(target).write_bytes(body)

    def shared_modified(self, file_id: str) -> str:
        """When a shared file was last changed, as Drive reports it."""
        url = f"{_FILES}/{urllib.parse.quote(file_id)}"
        return self._json("GET", url, {"fields": "modifiedTime", "supportsAllDrives": "true"})["modifiedTime"]

    def download_shared(self, file_id: str, target: Path) -> str:
        """Fetch a file that was shared with the signed-in account; returns when it was changed."""
        url = f"{_FILES}/{urllib.parse.quote(file_id)}"
        try:
            found = self._json("GET", url, {"fields": "size,modifiedTime", "supportsAllDrives": "true"})
            if int(found.get("size", 0)) > _MAX_SHARED:
                raise DriveError("파일이 너무 큽니다.")
            body, _ = self._send("GET", f"{url}?alt=media&supportsAllDrives=true")
        except DriveError as error:
            if "(404)" in str(error):
                raise DriveError(
                    "파일을 찾을 수 없습니다. 링크가 맞는지, 로그인한 계정에 공유됐는지 확인해 주세요."
                ) from error
            raise
        Path(target).write_bytes(body)
        return found.get("modifiedTime", "")

    def trash(self, file_id: str) -> None:
        self._send("PATCH", f"{_FILES}/{urllib.parse.quote(file_id)}", data=b'{"trashed": true}',
                   headers={"Content-Type": "application/json"})

    def _folder_id(self) -> str:
        if self._folder is None:
            found = self._json("GET", _FILES, {
                "q": f"name = '{FOLDER_NAME}' and mimeType = '{_FOLDER_TYPE}' and trashed = false",
                "orderBy": "createdTime", "fields": "files(id)",
            }).get("files", [])
            if not found:
                body, _ = self._send(
                    "POST", _FILES, data=json.dumps({"name": FOLDER_NAME, "mimeType": _FOLDER_TYPE}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                found = [json.loads(body)]
            self._folder = found[0]["id"]
        return self._folder

    # -- requests ---------------------------------------------------------
    def _client(self) -> dict[str, str]:
        try:
            data = json.loads(self.client_file.read_text("utf-8"))["installed"]
            return {"client_id": data["client_id"], "client_secret": data["client_secret"]}
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise DriveError(f"Google 클라이언트 파일을 읽을 수 없습니다: {self.client_file}") from error

    def _token(self, client: dict[str, str], values: dict[str, str]) -> dict:
        try:
            body, _ = self._send(
                "POST", _TOKEN, data=urllib.parse.urlencode({**client, **values}).encode(),
                headers={"Content-Type": "application/x-www-form-urlencoded"}, authorize=False,
            )
        except DriveError as error:
            if "invalid_grant" in str(error):
                self._store.clear()
                raise DriveLoginRequired("Google 로그인이 만료되었습니다. 다시 로그인해 주세요.") from error
            raise
        return json.loads(body)

    def _remember(self, tokens: dict) -> str:
        self._access = tokens["access_token"], time.monotonic() + int(tokens.get("expires_in", 3600)) - 60
        return tokens["access_token"]

    def _access_token(self) -> str:
        if self._access and time.monotonic() < self._access[1]:
            return self._access[0]
        refresh = self._store.load()
        if refresh is None:
            raise DriveLoginRequired("Google에 로그인해 주세요.")
        return self._remember(self._token(self._client(), {"grant_type": "refresh_token", "refresh_token": refresh}))

    def _json(self, method: str, url: str, parameters: dict) -> dict:
        body, _ = self._send(method, f"{url}?{urllib.parse.urlencode(parameters)}")
        return json.loads(body)

    def _send(self, method: str, url: str, *, data: bytes | None = None, headers: dict | None = None,
              authorize: bool = True, timeout: int = _TIMEOUT, unfinished: int | None = None) -> tuple[bytes, object]:
        headers = dict(headers or {})
        if authorize:
            headers["Authorization"] = f"Bearer {self._access_token()}"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._open(request, timeout=timeout) as response:
                return response.read(), response.headers
        except urllib.error.HTTPError as error:
            if error.code == unfinished:  # a chunk was taken and more are expected
                return b"", error.headers
            reason = ""
            try:
                detail = json.loads(error.read()).get("error", "")
                reason = detail.get("message", "") if isinstance(detail, dict) else str(detail)
            except (OSError, ValueError, AttributeError):
                pass
            raise DriveError(f"구글 드라이브 요청이 거절되었습니다 ({error.code}) {reason}".strip()) from error
        except (urllib.error.URLError, OSError) as error:
            raise DriveError("구글 드라이브에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.") from error
