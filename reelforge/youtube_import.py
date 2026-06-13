from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from .utils import ensure_dir

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}


@dataclass
class YouTubeSourceRecord:
    url: str
    video_id: str
    local_source_file: str
    rights_confirmed: bool
    rights_note: str
    created_at: str
    warning: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def extract_youtube_video_id(url: str) -> str:
    """Extract a YouTube video id from common YouTube URL shapes."""
    text = (url or "").strip()
    if not text:
        return ""
    parsed = urlparse(text)
    host = (parsed.netloc or "").lower().replace("www.", "")

    if host == "youtu.be":
        return parsed.path.strip("/").split("/")[0]

    if host.endswith("youtube.com"):
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0]
        parts = [p for p in parsed.path.split("/") if p]
        if parts:
            if parts[0] in {"shorts", "embed", "live"} and len(parts) >= 2:
                return parts[1]

    # Last-resort regex for copied text that contains a video id.
    match = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{6,})", text)
    return match.group(1) if match else ""


def is_youtube_url(url: str) -> bool:
    parsed = urlparse((url or "").strip())
    host = (parsed.netloc or "").lower().replace("www.", "")
    return host in {"youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"} or host.endswith(".youtube.com")


def create_youtube_source_record(
    *,
    url: str,
    local_source_file: str | Path,
    rights_confirmed: bool,
    rights_note: str = "",
) -> YouTubeSourceRecord:
    video_id = extract_youtube_video_id(url)
    warning = (
        "ReelForge records YouTube links only for videos you own, have permission to reuse, "
        "or that are otherwise licensed for your intended use. It does not bypass YouTube restrictions "
        "or make third-party content copyright-free."
    )
    return YouTubeSourceRecord(
        url=url.strip(),
        video_id=video_id,
        local_source_file=str(local_source_file),
        rights_confirmed=bool(rights_confirmed),
        rights_note=rights_note.strip(),
        created_at=datetime.now().isoformat(timespec="seconds"),
        warning=warning,
    )


def save_youtube_source_record(record: YouTubeSourceRecord, output_dir: str | Path = "output/youtube_sources") -> Path:
    folder = ensure_dir(Path(output_dir))
    filename_id = record.video_id or "youtube_source"
    path = folder / f"{filename_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(record.to_dict(), indent=2), encoding="utf-8")
    return path


def rights_message() -> str:
    return (
        "YouTube link import is designed for videos you own, have permission to edit/reupload, "
        "or videos with a license that allows your intended use. For third-party streamer videos, "
        "get permission/license first. Upload the authorized source file to input/ or select a local file, "
        "then attach the YouTube link as source metadata."
    )
