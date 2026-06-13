from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence

from .utils import ensure_dir, read_json, write_json

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".ts"}


def _as_path(value: str | Path | None) -> Path | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return Path(text)


def _path_string(path: str | Path | None) -> str:
    if path is None:
        return ""
    return str(Path(path))


def _file_record(path: str | Path | None) -> Dict[str, Any]:
    file_path = _as_path(path)
    if file_path is None:
        return {
            "path": "",
            "name": "",
            "suffix": "",
            "exists": False,
            "size_bytes": 0,
        }

    exists = file_path.exists()
    size_bytes = file_path.stat().st_size if exists and file_path.is_file() else 0
    return {
        "path": str(file_path),
        "name": file_path.name,
        "suffix": file_path.suffix.lower(),
        "exists": exists,
        "size_bytes": size_bytes,
    }


def history_dir(config: Dict[str, Any]) -> Path:
    return ensure_dir(config.get("history_dir", "history"))


def history_index_path(config: Dict[str, Any]) -> Path:
    return history_dir(config) / "sessions.json"


def load_history(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    index_path = history_index_path(config)
    if not index_path.exists():
        return []
    data = read_json(index_path)
    if isinstance(data, dict):
        sessions = data.get("sessions", [])
    else:
        sessions = data
    if not isinstance(sessions, list):
        return []
    return [refresh_session_status(session) for session in sessions if isinstance(session, dict)]


def save_history(config: Dict[str, Any], sessions: Sequence[Dict[str, Any]]) -> None:
    write_json(
        history_index_path(config),
        {
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "sessions": list(sessions),
        },
    )


def refresh_session_status(session: Dict[str, Any]) -> Dict[str, Any]:
    refreshed = dict(session)

    source = dict(refreshed.get("source_video") or {})
    source_path = source.get("path") or source.get("original_path")
    source.update(_file_record(source_path))
    if session.get("source_video", {}).get("original_path"):
        source["original_path"] = session["source_video"]["original_path"]
    refreshed["source_video"] = source

    job_dir = _as_path(refreshed.get("job_dir"))
    refreshed["job_exists"] = bool(job_dir and job_dir.exists())

    reels: List[Dict[str, Any]] = []
    for reel in refreshed.get("reels", []) or []:
        reel_copy = dict(reel)
        record = _file_record(reel_copy.get("path"))
        reel_copy.update(record)
        reels.append(reel_copy)
    refreshed["reels"] = reels

    refreshed["export_count"] = sum(1 for reel in reels if reel.get("exists"))
    return refreshed


def list_sessions(config: Dict[str, Any], *, limit: int | None = None) -> List[Dict[str, Any]]:
    sessions = load_history(config)
    sessions.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    if limit is not None:
        return sessions[: max(0, int(limit))]
    return sessions


def get_session(config: Dict[str, Any], session_id: str) -> Dict[str, Any] | None:
    for session in load_history(config):
        if str(session.get("session_id")) == str(session_id):
            return refresh_session_status(session)
    return None


def _copy_source_video_if_requested(video_path: Path, job_dir: Path, config: Dict[str, Any]) -> Path:
    copy_enabled = bool(config.get("history_copy_source", False))
    if not copy_enabled:
        return video_path

    source_dir = ensure_dir(job_dir / "source")
    copied_path = source_dir / video_path.name
    try:
        if not copied_path.exists() or copied_path.stat().st_size != video_path.stat().st_size:
            print(f"Copying source video into session history: {copied_path}")
            shutil.copy2(video_path, copied_path)
        return copied_path
    except Exception as exc:
        print(f"Could not copy source video into history; using original path. Reason: {exc}")
        return video_path


def create_session_record(
    *,
    config: Dict[str, Any],
    session_id: str,
    job_dir: Path,
    source_video_path: Path,
    video_duration: float,
    clips: Sequence[Any],
    exported_paths: Sequence[Path],
    export_width: int,
    export_height: int,
    preset_key: str,
    preset_label: str,
    crop_reports: Sequence[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    stored_source_path = _copy_source_video_if_requested(source_video_path, job_dir, config)

    reels: List[Dict[str, Any]] = []
    for index, output_path in enumerate(exported_paths):
        clip_dict: Dict[str, Any] = {}
        if index < len(clips):
            clip = clips[index]
            clip_dict = clip.to_dict() if hasattr(clip, "to_dict") else dict(clip)
        record = _file_record(output_path)
        record.update(
            {
                "index": index + 1,
                "clip_start": clip_dict.get("start"),
                "clip_end": clip_dict.get("end"),
                "clip_duration": (clip_dict.get("end") - clip_dict.get("start"))
                if isinstance(clip_dict.get("start"), (int, float)) and isinstance(clip_dict.get("end"), (int, float))
                else None,
                "title": clip_dict.get("title", f"Reel {index + 1}"),
                "reason": clip_dict.get("reason", ""),
                "score": clip_dict.get("score", 0.0),
            }
        )
        reels.append(record)

    source_record = _file_record(stored_source_path)
    source_record["original_path"] = str(source_video_path)
    source_record["copied_to_history"] = stored_source_path != source_video_path

    session = {
        "version": 1,
        "session_id": session_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "source_video": source_record,
        "job_dir": str(job_dir),
        "video_duration": video_duration,
        "export_preset": preset_key,
        "export_label": preset_label,
        "export_width": export_width,
        "export_height": export_height,
        "caption_task": config.get("whisper_task", "translate"),
        "language": config.get("language"),
        "crop_mode": config.get("crop_mode", "smart"),
        "smart_crop_faces": bool(config.get("smart_crop_faces", True)),
        "smart_crop_people": bool(config.get("smart_crop_people", True)),
        "smart_crop_motion": bool(config.get("smart_crop_motion", True)),
        "use_ollama_ai": bool(config.get("use_ollama_ai", False)),
        "transcript_path": str(job_dir / "transcript.json"),
        "clip_plan_path": str(job_dir / "clip_plan.json"),
        "crop_analysis_path": str(job_dir / "crop_analysis.json"),
        "session_json_path": str(job_dir / "session.json"),
        "reels": reels,
        "export_count": len(reels),
        "crop_reports_count": len(crop_reports or []),
    }
    return refresh_session_status(session)


def register_session(session: Dict[str, Any], config: Dict[str, Any]) -> None:
    if not bool(config.get("history_enabled", True)):
        return

    session = refresh_session_status(session)
    session_json_path = _as_path(session.get("session_json_path"))
    if session_json_path is not None:
        write_json(session_json_path, session)

    sessions = load_history(config)
    sessions = [item for item in sessions if item.get("session_id") != session.get("session_id")]
    sessions.append(session)
    sessions.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    save_history(config, sessions)


def find_output_sessions(output_dir: str | Path = "output") -> List[Dict[str, Any]]:
    """Fallback scanner for older project runs that happened before history existed."""
    root = Path(output_dir)
    if not root.exists():
        return []

    sessions: List[Dict[str, Any]] = []
    for job_dir in sorted([p for p in root.iterdir() if p.is_dir()], reverse=True):
        reels = []
        for index, video in enumerate(sorted(job_dir.glob("*.mp4")), start=1):
            record = _file_record(video)
            record.update({"index": index, "title": video.stem, "reason": "Found by scanning output folder."})
            reels.append(record)
        if reels:
            sessions.append(
                {
                    "version": 0,
                    "session_id": job_dir.name,
                    "created_at": job_dir.name[:15],
                    "source_video": _file_record(None),
                    "job_dir": str(job_dir),
                    "export_label": "Older session",
                    "export_width": None,
                    "export_height": None,
                    "reels": reels,
                    "export_count": len(reels),
                    "job_exists": True,
                }
            )
    return sessions


def format_session_line(session: Dict[str, Any]) -> str:
    source_name = (session.get("source_video") or {}).get("name") or "Unknown source video"
    created_at = session.get("created_at", "Unknown time")
    session_id = session.get("session_id", "unknown")
    export_label = session.get("export_label", "")
    reel_count = session.get("export_count", 0)
    return f"{created_at} | {session_id} | {source_name} | {reel_count} reels | {export_label}"
