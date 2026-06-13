from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, quote, urlparse

import requests

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".ts"}
YOUTUBE_HOST_PARTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com"}
BLOCKED_VIDEO_HOST_PARTS = {"googlevideo.com", "youtube.com", "youtu.be", "youtube-nocookie.com"}


@dataclass
class DirectVideoDownload:
    url: str
    final_url: str
    path: str
    size_bytes: int
    content_type: str
    downloaded_at: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class YouTubeHelperRecord:
    url: str
    video_id: str
    title: str
    author_name: str
    provider_name: str
    thumbnail_url: str
    transcript_text: str
    timestamp_notes: str
    created_at: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def ensure_dir(path: str | Path) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().strip()


def is_youtube_url(url: str) -> bool:
    host = _host(url)
    return any(host == part or host.endswith("." + part) for part in YOUTUBE_HOST_PARTS)


def is_blocked_video_host(url: str) -> bool:
    host = _host(url)
    return any(host == part or host.endswith("." + part) for part in BLOCKED_VIDEO_HOST_PARTS)


def extract_youtube_video_id(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host.endswith("youtu.be"):
        return parsed.path.strip("/").split("/")[0]
    query = parse_qs(parsed.query)
    if "v" in query and query["v"]:
        return query["v"][0]
    match = re.search(r"/(shorts|embed|live)/([A-Za-z0-9_-]{6,})", parsed.path)
    if match:
        return match.group(2)
    return ""


def _safe_filename(text: str, fallback: str = "video") -> str:
    text = text.strip() or fallback
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", text)
    text = text.strip("._-") or fallback
    return text[:100]


def _ext_from_content_type(content_type: str) -> str:
    content_type = (content_type or "").split(";")[0].lower().strip()
    return {
        "video/mp4": ".mp4",
        "video/quicktime": ".mov",
        "video/x-matroska": ".mkv",
        "video/webm": ".webm",
        "video/mp2t": ".ts",
        "application/octet-stream": "",
    }.get(content_type, "")


def _extension_from_url_or_headers(url: str, content_type: str) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix in VIDEO_SUFFIXES:
        return suffix
    header_ext = _ext_from_content_type(content_type)
    if header_ext in VIDEO_SUFFIXES:
        return header_ext
    return ""


def download_direct_video_url(
    url: str,
    *,
    output_dir: str | Path = "input/downloaded_sources",
    max_mb: int = 1024,
    timeout: int = 30,
) -> DirectVideoDownload:
    """Download a direct video file URL into input/downloaded_sources.

    This intentionally rejects YouTube and googlevideo URLs. It is for direct video
    files such as your own server/cloud storage links ending in .mp4, .mov, .mkv,
    .webm, .m4v, .avi, or .ts.
    """
    url = str(url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Direct video URL must start with http:// or https://")
    if is_blocked_video_host(url):
        raise ValueError("YouTube/googlevideo links are handled by the YouTube helper, not by direct video download.")

    output_dir = ensure_dir(output_dir)
    headers = {"User-Agent": "ReelForgeAI/1.0 (+local video automation)"}
    with requests.get(url, stream=True, allow_redirects=True, timeout=timeout, headers=headers) as response:
        response.raise_for_status()
        final_url = response.url
        if is_blocked_video_host(final_url):
            raise ValueError("The direct URL redirected to a YouTube/googlevideo host, so ReelForge will not download it.")

        content_type = response.headers.get("Content-Type", "")
        ext = _extension_from_url_or_headers(final_url, content_type)
        if not ext:
            raise ValueError(
                "This does not look like a direct video file. Use a URL ending in .mp4, .mov, .mkv, .webm, .m4v, .avi, or .ts."
            )

        content_length = response.headers.get("Content-Length")
        max_bytes = int(max_mb) * 1024 * 1024
        if content_length and int(content_length) > max_bytes:
            raise ValueError(f"File is larger than the configured {max_mb} MB limit.")

        stem = _safe_filename(Path(urlparse(final_url).path).stem or "downloaded_video")
        digest = hashlib.sha1(final_url.encode("utf-8")).hexdigest()[:10]
        final_path = output_dir / f"{stem}_{digest}{ext}"
        temp_path = final_path.with_suffix(final_path.suffix + ".part")

        total = 0
        with temp_path.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    handle.close()
                    temp_path.unlink(missing_ok=True)
                    raise ValueError(f"File exceeded the configured {max_mb} MB limit while downloading.")
                handle.write(chunk)

        temp_path.replace(final_path)

    return DirectVideoDownload(
        url=url,
        final_url=final_url,
        path=str(final_path),
        size_bytes=total,
        content_type=content_type,
        downloaded_at=time.time(),
    )


def fetch_youtube_oembed(url: str, timeout: int = 15) -> Dict[str, Any]:
    """Fetch lightweight YouTube metadata through oEmbed. This does not download video."""
    endpoint = "https://www.youtube.com/oembed?format=json&url=" + quote(url, safe="")
    response = requests.get(endpoint, timeout=timeout, headers={"User-Agent": "ReelForgeAI/1.0"})
    response.raise_for_status()
    return dict(response.json())


def create_youtube_helper_record(
    url: str,
    *,
    transcript_text: str = "",
    timestamp_notes: str = "",
) -> YouTubeHelperRecord:
    url = str(url or "").strip()
    if not is_youtube_url(url):
        raise ValueError("Paste a YouTube URL for the YouTube helper.")

    video_id = extract_youtube_video_id(url)
    data: Dict[str, Any] = {}
    try:
        data = fetch_youtube_oembed(url)
    except Exception:
        data = {}

    return YouTubeHelperRecord(
        url=url,
        video_id=video_id,
        title=str(data.get("title") or "YouTube helper project"),
        author_name=str(data.get("author_name") or ""),
        provider_name=str(data.get("provider_name") or "YouTube"),
        thumbnail_url=str(data.get("thumbnail_url") or ""),
        transcript_text=transcript_text or "",
        timestamp_notes=timestamp_notes or "",
        created_at=time.time(),
    )


def save_youtube_helper_record(record: YouTubeHelperRecord, output_dir: str | Path = "output/youtube_helpers") -> Path:
    output_dir = ensure_dir(output_dir)
    video_id = record.video_id or hashlib.sha1(record.url.encode("utf-8")).hexdigest()[:10]
    safe_title = _safe_filename(record.title, fallback="youtube_helper")[:60]
    path = output_dir / f"{safe_title}_{video_id}.json"
    path.write_text(json.dumps(record.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def save_direct_download_record(download: DirectVideoDownload, output_dir: str | Path = "output/source_downloads") -> Path:
    output_dir = ensure_dir(output_dir)
    path = output_dir / (Path(download.path).stem + "_download_record.json")
    path.write_text(json.dumps(download.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path
