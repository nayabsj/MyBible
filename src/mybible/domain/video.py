"""YouTube links registered for Bible chapters."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_UNITS = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$")


@dataclass(frozen=True, slots=True)
class ChapterVideo:
    book_id: str
    chapter: int
    video_id: str
    start_seconds: int = 0


def parse_time(text: str) -> int | None:
    """Read ``90``, ``1:30``, ``1:02:03`` or ``1m30s`` as seconds."""
    text = text.strip()
    if not text:
        return 0
    if ":" in text:
        parts = text.split(":")
        if len(parts) > 3 or not all(part.isdigit() for part in parts):
            return None
        seconds = 0
        for part in parts:
            seconds = seconds * 60 + int(part)
        return seconds
    match = _UNITS.match(text)
    if not match:
        return None
    hours, minutes, seconds = (int(value or 0) for value in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def parse_video_url(url: str) -> tuple[str, int] | None:
    """Return (video id, start seconds) for a YouTube video address."""
    url = url.strip()
    parsed = urlparse(url if "//" in url else f"https://{url}")
    host = (parsed.hostname or "").removeprefix("www.").removeprefix("m.")
    query = parse_qs(parsed.query)
    parts = [part for part in parsed.path.split("/") if part]
    video_id = ""
    if host == "youtu.be" and parts:
        video_id = parts[0]
    elif host in {"youtube.com", "music.youtube.com", "youtube-nocookie.com"}:
        if parts == ["watch"]:
            video_id = query.get("v", [""])[0]
        elif len(parts) == 2 and parts[0] in {"embed", "live", "shorts"}:
            video_id = parts[1]
    if not _VIDEO_ID.match(video_id):
        return None
    start = parse_time((query.get("t") or query.get("start") or [""])[0])
    return video_id, start or 0
