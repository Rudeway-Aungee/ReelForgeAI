from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .ffmpeg_utils import check_ffmpeg, ffprobe_json
from .models import TranscriptSegment
from .utils import run_command, write_json

TEXT_SUBTITLE_CODECS = {
    "subrip",
    "srt",
    "ass",
    "ssa",
    "webvtt",
    "mov_text",
    "text",
    "microdvd",
    "sami",
    "realtext",
}

IMAGE_SUBTITLE_CODECS = {
    "hdmv_pgs_subtitle",
    "dvd_subtitle",
    "dvb_subtitle",
    "xsub",
}

ENGLISH_LANGUAGE_CODES = {
    "en",
    "eng",
    "english",
    "en-us",
    "en-gb",
    "en_us",
    "en_gb",
}

SIDE_CAR_SUFFIXES = [
    ".en.srt",
    ".eng.srt",
    ".english.srt",
    ".en.ass",
    ".eng.ass",
    ".english.ass",
    ".en.vtt",
    ".eng.vtt",
    ".english.vtt",
    ".srt",
    ".ass",
    ".vtt",
]


@dataclass
class SubtitleStreamInfo:
    index: int
    codec_name: str
    language: str
    title: str
    is_text_based: bool
    is_english: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "codec_name": self.codec_name,
            "language": self.language,
            "title": self.title,
            "is_text_based": self.is_text_based,
            "is_english": self.is_english,
        }


@dataclass
class CaptionSourceResult:
    segments: List[TranscriptSegment]
    source: str
    language: str
    path: Optional[Path]
    report: Dict[str, Any]


def _normalise_language(value: Any) -> str:
    return str(value or "").strip().lower()


def _looks_english(language: str, title: str = "") -> bool:
    language_norm = _normalise_language(language)
    title_norm = _normalise_language(title)
    if language_norm in ENGLISH_LANGUAGE_CODES:
        return True
    return "english" in title_norm or re.search(r"\beng\b", title_norm) is not None


def _stream_title(stream: Dict[str, Any]) -> str:
    tags = stream.get("tags") or {}
    return str(tags.get("title") or tags.get("handler_name") or tags.get("name") or "")


def list_subtitle_streams(video_path: str | Path) -> List[SubtitleStreamInfo]:
    data = ffprobe_json(video_path)
    streams: List[SubtitleStreamInfo] = []
    for stream in data.get("streams", []):
        if stream.get("codec_type") != "subtitle":
            continue
        codec = _normalise_language(stream.get("codec_name"))
        tags = stream.get("tags") or {}
        language = _normalise_language(tags.get("language"))
        title = _stream_title(stream)
        streams.append(
            SubtitleStreamInfo(
                index=int(stream.get("index", 0)),
                codec_name=codec,
                language=language,
                title=title,
                is_text_based=codec in TEXT_SUBTITLE_CODECS,
                is_english=_looks_english(language, title),
            )
        )
    return streams


def find_sidecar_subtitle(video_path: str | Path, *, prefer_english: bool = True) -> Optional[Path]:
    video_path = Path(video_path)
    folder = video_path.parent
    stem = video_path.stem

    candidates: List[Path] = []
    if prefer_english:
        for suffix in SIDE_CAR_SUFFIXES:
            candidates.append(folder / f"{stem}{suffix}")
    else:
        for suffix in [".srt", ".ass", ".vtt"]:
            candidates.extend(sorted(folder.glob(f"{stem}*{suffix}")))

    seen: set[Path] = set()
    for candidate in candidates:
        candidate = candidate.resolve()
        if candidate in seen:
            continue
        seen.add(candidate)
        if candidate.exists() and candidate.is_file() and candidate.stat().st_size > 0:
            if prefer_english:
                name = candidate.name.lower()
                # A plain basename.srt is accepted because many downloaded videos keep one English SRT sidecar.
                if any(token in name for token in [".en.", ".eng.", ".english."]) or candidate.suffix.lower() in {".srt", ".ass", ".vtt"}:
                    return candidate
            else:
                return candidate
    return None


def _clean_caption_text(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\{\\.*?\}", "", text)
    text = text.replace("\\N", " ").replace("\\n", " ").replace("\u200b", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _timestamp_to_seconds(value: str) -> float:
    value = value.strip().replace(",", ".")
    parts = value.split(":")
    if len(parts) == 3:
        hours, minutes, seconds = parts
    elif len(parts) == 2:
        hours = "0"
        minutes, seconds = parts
    else:
        return 0.0
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def parse_srt(path: str | Path) -> List[TranscriptSegment]:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", text)
    segments: List[TranscriptSegment] = []
    time_re = re.compile(
        r"(?P<start>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*(?P<end>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})"
    )
    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        time_index = next((i for i, line in enumerate(lines) if "-->" in line), -1)
        if time_index < 0:
            continue
        match = time_re.search(lines[time_index])
        if not match:
            continue
        start = _timestamp_to_seconds(match.group("start"))
        end = _timestamp_to_seconds(match.group("end"))
        caption_text = _clean_caption_text(" ".join(lines[time_index + 1 :]))
        if end > start and caption_text:
            segments.append(TranscriptSegment(start=start, end=end, text=caption_text))
    return segments


def convert_subtitle_to_srt(input_subtitle: str | Path, output_srt: str | Path) -> Path:
    check_ffmpeg()
    output_srt = Path(output_srt)
    output_srt.parent.mkdir(parents=True, exist_ok=True)
    run_command(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(input_subtitle),
            str(output_srt),
        ]
    )
    return output_srt


def extract_subtitle_stream_to_srt(video_path: str | Path, stream_index: int, output_srt: str | Path) -> Path:
    check_ffmpeg()
    output_srt = Path(output_srt)
    output_srt.parent.mkdir(parents=True, exist_ok=True)
    # Use absolute stream index from ffprobe, not subtitle ordinal. This is safer with files that
    # contain many audio/video/subtitle streams.
    run_command(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-map",
            f"0:{stream_index}",
            "-c:s",
            "srt",
            str(output_srt),
        ]
    )
    return output_srt


def _load_sidecar_segments(sidecar_path: Path, caption_dir: Path) -> Tuple[List[TranscriptSegment], Path]:
    output_srt = caption_dir / f"source_sidecar_{sidecar_path.stem}.srt"
    if sidecar_path.suffix.lower() == ".srt":
        shutil.copy2(sidecar_path, output_srt)
    else:
        convert_subtitle_to_srt(sidecar_path, output_srt)
    return parse_srt(output_srt), output_srt


def _caption_source_mode(config: Dict[str, Any]) -> str:
    mode = str(config.get("caption_source", "auto")).strip().lower()
    aliases = {
        "embedded": "existing_english",
        "existing": "existing_english",
        "subtitles": "existing_english",
        "whisper": "create",
        "generated": "create",
    }
    return aliases.get(mode, mode)


def load_existing_english_captions(video_path: str | Path, job_dir: str | Path, config: Dict[str, Any]) -> CaptionSourceResult:
    """Find English subtitle/caption text already attached to a video.

    This detects text-based embedded subtitle streams and same-folder sidecar files such as
    movie.en.srt, movie.eng.srt, movie.english.srt, or movie.srt. It does not OCR hard-burned
    captions because those are already pixels in the video frame.
    """
    job_dir = Path(job_dir)
    caption_dir = job_dir / "captions"
    caption_dir.mkdir(parents=True, exist_ok=True)

    report: Dict[str, Any] = {
        "video": str(video_path),
        "caption_source": _caption_source_mode(config),
        "sidecar_checked": True,
        "sidecar_used": None,
        "subtitle_streams": [],
        "selected_stream": None,
        "selected_source": None,
        "notes": [],
    }

    prefer_sidecar = bool(config.get("prefer_sidecar_subtitles", True))
    if prefer_sidecar:
        sidecar = find_sidecar_subtitle(video_path, prefer_english=True)
        if sidecar:
            try:
                segments, srt_path = _load_sidecar_segments(sidecar, caption_dir)
                if segments:
                    report["sidecar_used"] = str(sidecar)
                    report["selected_source"] = "sidecar_english_subtitle"
                    report["segments"] = len(segments)
                    write_json(job_dir / "caption_source.json", report)
                    return CaptionSourceResult(segments=segments, source="sidecar_english_subtitle", language="en", path=srt_path, report=report)
            except Exception as exc:
                report["notes"].append(f"Sidecar subtitle failed: {exc}")

    try:
        streams = list_subtitle_streams(video_path)
    except Exception as exc:
        report["notes"].append(f"Could not inspect subtitle streams: {exc}")
        write_json(job_dir / "caption_source.json", report)
        return CaptionSourceResult([], "none", "", None, report)

    report["subtitle_streams"] = [stream.to_dict() for stream in streams]
    english_text_streams = [s for s in streams if s.is_text_based and s.is_english]
    text_streams = [s for s in streams if s.is_text_based]
    image_streams = [s for s in streams if not s.is_text_based]
    if image_streams:
        report["notes"].append("Image-based subtitles were detected but skipped because they require OCR.")

    selected: Optional[SubtitleStreamInfo] = english_text_streams[0] if english_text_streams else None
    if not selected and bool(config.get("allow_non_english_subtitle_fallback", False)) and text_streams:
        selected = text_streams[0]
        report["notes"].append("No English subtitle stream was found; using the first text subtitle stream because allow_non_english_subtitle_fallback=true.")

    if selected:
        out_srt = caption_dir / f"source_stream_{selected.index}_{selected.language or 'unknown'}.srt"
        try:
            extract_subtitle_stream_to_srt(video_path, selected.index, out_srt)
            segments = parse_srt(out_srt)
            if segments:
                report["selected_stream"] = selected.to_dict()
                report["selected_source"] = "embedded_english_subtitle" if selected.is_english else "embedded_text_subtitle"
                report["segments"] = len(segments)
                write_json(job_dir / "caption_source.json", report)
                return CaptionSourceResult(
                    segments=segments,
                    source=report["selected_source"],
                    language="en" if selected.is_english else selected.language,
                    path=out_srt,
                    report=report,
                )
        except Exception as exc:
            report["notes"].append(f"Embedded subtitle extraction failed: {exc}")

    report["notes"].append("No usable English text subtitle/caption stream was found.")
    write_json(job_dir / "caption_source.json", report)
    return CaptionSourceResult([], "none", "", None, report)


def resolve_caption_segments(video_path: str | Path, job_dir: str | Path, config: Dict[str, Any]) -> CaptionSourceResult:
    """Return caption segments according to the configured caption source policy.

    Modes:
      auto              -> use existing English subtitles first, otherwise caller should create captions.
      existing_english  -> only use existing English subtitles; do not create here.
      create            -> skip existing subtitles; caller should create captions with Whisper.
    """
    mode = _caption_source_mode(config)
    if mode == "create":
        report = {
            "video": str(video_path),
            "caption_source": mode,
            "selected_source": "whisper_requested",
            "notes": ["Existing subtitle detection skipped because caption_source=create."],
        }
        write_json(Path(job_dir) / "caption_source.json", report)
        return CaptionSourceResult([], "whisper_requested", "", None, report)

    return load_existing_english_captions(video_path, job_dir, config)
