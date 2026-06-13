from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Tuple

import streamlit as st

from reelforge.config import load_config
from reelforge.crop_presets import EXPORT_PRESETS, resolve_export_size
from reelforge.ffmpeg_utils import get_video_info, repair_ts_to_mp4
from reelforge.history import find_output_sessions, format_session_line, list_sessions
from reelforge.manual_edit import edit_existing_reel
from reelforge.pipeline import process_video
from reelforge.url_sources import (
    create_youtube_helper_record,
    download_direct_video_url,
    is_youtube_url,
    save_direct_download_record,
    save_youtube_helper_record,
)
from reelforge.youtube_uploader import save_upload_results, upload_video_to_youtube
from reelforge.utils import ensure_dir

st.set_page_config(page_title="ReelForge AI", page_icon="🎬", layout="wide")

VIDEO_TYPES = ["mp4", "mov", "mkv", "avi", "webm", "m4v", "ts"]
IMAGE_TYPES = ["png", "jpg", "jpeg", "webp"]
AUDIO_TYPES = ["mp3", "wav", "m4a", "aac", "ogg"]


CAPCUT_STYLE_CSS = """
<style>
    .stApp {
        background: linear-gradient(180deg, #0d0f14 0%, #11131a 45%, #0a0b10 100%);
        color: #f4f7fb;
    }
    [data-testid="stSidebar"] {
        background: #0a0d12;
        border-right: 1px solid rgba(255,255,255,0.08);
    }
    div[data-testid="stTabs"] button {
        border-radius: 999px;
        padding: 0.45rem 1rem;
    }
    .rf-topbar {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 1rem;
        padding: 0.8rem 1rem;
        margin-bottom: 1rem;
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 18px;
        background: rgba(18, 22, 30, 0.96);
        box-shadow: 0 18px 45px rgba(0,0,0,0.22);
    }
    .rf-brand {
        font-size: 1.05rem;
        font-weight: 800;
        letter-spacing: .02em;
    }
    .rf-chip-row {
        display: flex;
        flex-wrap: wrap;
        gap: .45rem;
        justify-content: flex-end;
    }
    .rf-chip {
        padding: .32rem .7rem;
        border: 1px solid rgba(255,255,255,0.10);
        border-radius: 999px;
        background: rgba(255,255,255,0.055);
        color: #d9e3f0;
        font-size: .78rem;
        white-space: nowrap;
    }
    .rf-panel {
        padding: 1rem;
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 18px;
        background: rgba(18, 22, 30, 0.78);
        box-shadow: inset 0 1px 0 rgba(255,255,255,0.04);
        min-height: 100px;
    }
    .rf-panel h3, .rf-panel h4 {
        margin-top: 0;
    }
    .rf-panel-title {
        font-size: .86rem;
        text-transform: uppercase;
        letter-spacing: .08em;
        color: #98a6ba;
        margin-bottom: .75rem;
        font-weight: 800;
    }
    .rf-preview-frame {
        padding: .8rem;
        border-radius: 22px;
        background: radial-gradient(circle at 50% 0%, rgba(44,63,91,0.55), rgba(6,8,12,0.95) 58%);
        border: 1px solid rgba(255,255,255,0.1);
        box-shadow: 0 30px 80px rgba(0,0,0,.38);
    }
    .rf-timeline {
        border: 1px solid rgba(255,255,255,.10);
        border-radius: 18px;
        background: #090b10;
        padding: .85rem;
        margin-top: 1rem;
    }
    .rf-time-ruler {
        display: flex;
        justify-content: space-between;
        color: #8896a8;
        font-size: .72rem;
        margin-bottom: .45rem;
    }
    .rf-track {
        position: relative;
        height: 54px;
        border-radius: 12px;
        background: repeating-linear-gradient(90deg, #111827 0, #111827 56px, #172033 56px, #172033 58px);
        overflow: hidden;
        border: 1px solid rgba(255,255,255,.08);
    }
    .rf-clip {
        position: absolute;
        left: 2%;
        top: 8px;
        height: 38px;
        border-radius: 10px;
        background: linear-gradient(90deg, #14b8a6, #38bdf8);
        box-shadow: 0 6px 20px rgba(20,184,166,.25);
    }
    .rf-playhead {
        position: absolute;
        top: 0;
        bottom: 0;
        width: 2px;
        background: #ffffff;
        left: 50%;
        box-shadow: 0 0 0 2px rgba(255,255,255,.15);
    }
    .rf-muted {
        color: #98a6ba;
        font-size: .82rem;
    }
    .rf-small-card {
        padding: .65rem .75rem;
        border: 1px solid rgba(255,255,255,.08);
        border-radius: 14px;
        background: rgba(255,255,255,.045);
        margin-bottom: .5rem;
    }
    .rf-warning-card {
        padding: .75rem;
        border-radius: 14px;
        border: 1px solid rgba(255, 196, 87, .2);
        background: rgba(255, 196, 87, .08);
        color: #ffe6ab;
    }
    .rf-live-card {
        padding: .75rem;
        border-radius: 14px;
        border: 1px solid rgba(34, 211, 238, .20);
        background: rgba(34, 211, 238, .07);
        color: #ccfbff;
        margin-bottom: .75rem;
    }
    .rf-live-dot {
        display: inline-block;
        width: .55rem;
        height: .55rem;
        border-radius: 999px;
        background: #22c55e;
        box-shadow: 0 0 12px rgba(34,197,94,.95);
        margin-right: .45rem;
    }
</style>
"""


def apply_capcut_style() -> None:
    st.markdown(CAPCUT_STYLE_CSS, unsafe_allow_html=True)


def studio_topbar(title: str, subtitle: str = "") -> None:
    st.markdown(
        f"""
        <div class="rf-topbar">
            <div>
                <div class="rf-brand">🎬 {title}</div>
                <div class="rf-muted">{subtitle}</div>
            </div>
            <div class="rf-chip-row">
                <span class="rf-chip">Media</span>
                <span class="rf-chip">Preview</span>
                <span class="rf-chip">Inspector</span>
                <span class="rf-chip">Timeline</span>
                <span class="rf-chip">Export</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def panel_title(text: str) -> None:
    st.markdown(f'<div class="rf-panel-title">{text}</div>', unsafe_allow_html=True)


def timeline_html(duration: float, trim_start: float = 0.0, trim_end: float | None = None, label: str = "Selected clip") -> str:
    duration = max(float(duration or 1.0), 1.0)
    trim_start = max(0.0, min(float(trim_start or 0.0), duration))
    trim_end = duration if trim_end is None else max(trim_start + 0.01, min(float(trim_end), duration))
    left = 100.0 * trim_start / duration
    width = max(2.0, 100.0 * (trim_end - trim_start) / duration)
    playhead = min(98.0, max(2.0, left + width / 2.0))
    quarter = duration / 4.0
    ticks = [mmss(0), mmss(quarter), mmss(quarter * 2), mmss(quarter * 3), mmss(duration)]
    return f"""
    <div class="rf-timeline">
        <div class="rf-time-ruler">
            <span>{ticks[0]}</span><span>{ticks[1]}</span><span>{ticks[2]}</span><span>{ticks[3]}</span><span>{ticks[4]}</span>
        </div>
        <div class="rf-track">
            <div class="rf-clip" style="left:{left:.2f}%; width:{width:.2f}%;"></div>
            <div class="rf-playhead" style="left:{playhead:.2f}%;"></div>
        </div>
        <div class="rf-muted" style="margin-top:.55rem;">{label}: {mmss(trim_start)} → {mmss(trim_end)}</div>
    </div>
    """


def file_card(title: str, detail: str = "") -> None:
    st.markdown(
        f"""
        <div class="rf-small-card">
            <strong>{title}</strong><br>
            <span class="rf-muted">{detail}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def human_size(size_bytes: int | float | None) -> str:
    size = float(size_bytes or 0)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def mmss(seconds: int | float | None) -> str:
    if seconds is None:
        return ""
    total = int(float(seconds))
    minutes = total // 60
    secs = total % 60
    hours = minutes // 60
    minutes = minutes % 60
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def existing_files(directory: Path, suffixes: List[str]) -> List[Path]:
    directory = ensure_dir(directory)
    return sorted([p for p in directory.iterdir() if p.is_file() and p.suffix.lower().lstrip(".") in suffixes])


def video_download_button(path: Path, label: str, key: str) -> None:
    if not path.exists() or not path.is_file():
        return
    st.download_button(
        label=label,
        data=path.read_bytes(),
        file_name=path.name,
        mime="video/mp4" if path.suffix.lower() == ".mp4" else "application/octet-stream",
        key=key,
    )


def _preview_cache_name(path: Path) -> str:
    stat = path.stat()
    key = f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}"
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    safe_stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in path.stem)[:60]
    return f"{safe_stem}_{digest}_browser_preview.mp4"


def create_browser_preview(path: Path) -> tuple[Path, bool]:
    """Return a browser-playable MP4 preview for files Streamlit/HTML5 cannot play.

    .ts files can contain broken H.264 reference frames/timestamps. For that reason
    the dashboard now skips fast remux and always creates a clean H.264/AAC MP4
    preview copy. The original .ts file is still used unless the processing pipeline
    creates its own clean working copy for editing.
    """
    if path.suffix.lower() != ".ts":
        return path, False

    preview_dir = ensure_dir(Path("output") / "browser_previews")
    preview_path = preview_dir / _preview_cache_name(path)
    if preview_path.exists() and preview_path.stat().st_size > 0:
        return preview_path, True

    repaired = repair_ts_to_mp4(path, preview_path, preview_max_width=1280, crf=24)
    return repaired, True




def _even(value: int) -> int:
    value = int(round(value))
    return value if value % 2 == 0 else value - 1


def live_preview_dimensions(width: int, height: int, quality: str) -> tuple[int, int]:
    """Return smaller even dimensions for fast live preview rendering."""
    width = max(2, int(width))
    height = max(2, int(height))
    if quality == "Final size":
        return _even(width), _even(height)
    max_height = 360 if quality == "Fast 360p" else 720
    if height <= max_height:
        return _even(width), _even(height)
    ratio = width / height
    return max(2, _even(max_height * ratio)), _even(max_height)


def live_preview_digest(settings: Dict[str, Any]) -> str:
    payload = json.dumps(settings, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha1(payload).hexdigest()[:16]


def render_live_edit_preview(
    source_path: Path,
    *,
    width: int,
    height: int,
    trim_start: float,
    trim_end: float,
    playhead: float,
    preview_seconds: float,
    quality: str,
    framing_mode: str,
    focus_x: float,
    focus_y: float,
    zoom: float,
    music_path: str,
    music_volume: float,
    original_volume: float,
    overlay_path: str,
    overlay_width: int,
    overlay_position: str,
    text_overlay: str,
    text_position: str,
    text_size: int,
    speed: float,
    fade_in: float,
    fade_out: float,
) -> tuple[Path, float, float, int, int, bool]:
    """Render a cached low-resolution live preview of the current editor settings.

    Streamlit cannot update video pixels in true real time like a native NLE, so this
    function renders a short proxy clip every time settings change. Cached previews
    make repeated settings instant.
    """
    source_path = Path(source_path)
    stat = source_path.stat()
    start_bound = max(0.0, float(trim_start or 0.0))
    end_bound = max(start_bound + 0.1, float(trim_end or start_bound + 0.1))
    clip_len = max(0.5, min(float(preview_seconds or 4.0), end_bound - start_bound))
    start = min(max(float(playhead or start_bound), start_bound), max(start_bound, end_bound - clip_len))
    end = min(end_bound, start + clip_len)

    live_width, live_height = live_preview_dimensions(width, height, quality)
    settings = {
        "source": str(source_path.resolve()),
        "size": stat.st_size,
        "mtime": stat.st_mtime_ns,
        "start": round(start, 3),
        "end": round(end, 3),
        "width": live_width,
        "height": live_height,
        "framing_mode": framing_mode,
        "focus_x": round(float(focus_x), 4),
        "focus_y": round(float(focus_y), 4),
        "zoom": round(float(zoom), 4),
        "music_path": music_path if music_path and Path(music_path).exists() else "",
        "music_volume": round(float(music_volume), 4),
        "original_volume": round(float(original_volume), 4),
        "overlay_path": overlay_path if overlay_path and Path(overlay_path).exists() else "",
        "overlay_width": int(overlay_width),
        "overlay_position": overlay_position,
        "text_overlay": text_overlay,
        "text_position": text_position,
        "text_size": int(text_size),
        "speed": round(float(speed), 4),
        "fade_in": round(float(fade_in), 4),
        "fade_out": round(float(fade_out), 4),
    }
    digest = live_preview_digest(settings)
    live_dir = ensure_dir(Path("output") / "live_previews")
    live_path = live_dir / f"live_{digest}.mp4"
    was_cached = live_path.exists() and live_path.stat().st_size > 0

    if not was_cached:
        edit_existing_reel(
            source_path,
            output_dir=live_dir,
            output_name=live_path.name,
            width=int(live_width),
            height=int(live_height),
            trim_start=float(start),
            trim_end=float(end),
            framing_mode=framing_mode,
            focus_x=float(focus_x),
            focus_y=float(focus_y),
            zoom=float(zoom),
            music_path=music_path,
            music_volume=float(music_volume),
            original_volume=float(original_volume),
            overlay_path=overlay_path,
            overlay_width=int(max(8, round(overlay_width * (live_width / max(1, width))))),
            overlay_position=overlay_position,
            text_overlay=text_overlay,
            text_position=text_position,
            text_size=max(10, int(round(text_size * (live_height / max(1, height))))),
            speed=float(speed),
            fade_in=float(fade_in),
            fade_out=float(fade_out),
        )
    return live_path, start, end, live_width, live_height, was_cached

def show_video(path_text: str, *, caption: str | None = None) -> None:
    path = Path(path_text)
    if not path.exists():
        st.warning(f"File not found: {path}")
        return
    if caption:
        st.caption(caption)

    preview_path = path
    used_preview = False
    try:
        if path.suffix.lower() == ".ts":
            with st.spinner("Creating browser-playable MP4 preview for this .ts video..."):
                preview_path, used_preview = create_browser_preview(path)

        st.video(str(preview_path))
        if used_preview:
            st.info("This dashboard preview is a cached MP4 copy. ReelForge will still process the original .ts file.")
    except Exception as exc:
        st.warning(f"Could not preview this file in the browser: {exc}")
        if path.suffix.lower() == ".ts":
            st.info("The .ts file can still be processed by FFmpeg. For preview, convert/remux it to MP4 or check that FFmpeg is installed.")
    st.code(str(path), language="text")


def build_runtime_config(base_config: Dict[str, Any], sidebar_values: Dict[str, Any]) -> Dict[str, Any]:
    runtime_config = dict(base_config)
    runtime_config.update(sidebar_values)
    return runtime_config


def collect_history_reels(config: Dict[str, Any]) -> List[Tuple[str, Path]]:
    reels: List[Tuple[str, Path]] = []
    sessions = list_sessions(config)
    if not sessions:
        sessions = find_output_sessions(config.get("output_dir", "output"))
    for session in sessions:
        label_prefix = format_session_line(session)
        for reel in session.get("reels") or []:
            path = Path(str(reel.get("path", "")))
            if path.exists():
                title = reel.get("title") or path.name
                reels.append((f"{label_prefix} | Reel {reel.get('index', '')}: {title}", path))
    # Also include edited reels.
    edited_dir = Path(str(config.get("edited_output_dir", "output/edited_reels")))
    for path in existing_files(edited_dir, VIDEO_TYPES):
        reels.append((f"Edited reel | {path.name}", path))
    return reels


apply_capcut_style()
studio_topbar("ReelForge AI Studio", "CapCut-style local editing workspace: auto reels, manual editing, timeline controls, and history.")
st.title("🎬 ReelForge AI")
st.caption("Free/local reels automation with full-body smart following, manual editing, and session history.")

config = load_config("config.json")
input_dir = ensure_dir(config.get("input_dir", "input"))
assets_dir = ensure_dir("assets")
ensure_dir(assets_dir / "music")
ensure_dir(assets_dir / "logos")

with st.sidebar:
    st.header("Export Settings")
    max_reels = st.slider("Maximum reels", 1, 20, int(config.get("max_reels", 5)))
    min_seconds = st.slider("Minimum seconds", 5, 90, int(config.get("min_clip_seconds", 20)))
    max_seconds = st.slider("Maximum seconds", 10, 180, int(config.get("max_clip_seconds", 60)))

    st.subheader("Video Ratio / Platform")
    preset_keys = list(EXPORT_PRESETS.keys())
    current_preset = str(config.get("export_preset", "tiktok"))
    preset_index = preset_keys.index(current_preset) if current_preset in preset_keys else 0
    export_preset = st.selectbox(
        "Choose platform/ratio",
        preset_keys,
        index=preset_index,
        format_func=lambda key: f"{EXPORT_PRESETS[key].label} ({EXPORT_PRESETS[key].width}x{EXPORT_PRESETS[key].height})",
    )
    custom_width = int(config.get("export_width") or 1080)
    custom_height = int(config.get("export_height") or 1920)
    if export_preset == "custom":
        custom_width = st.number_input("Custom width", min_value=240, max_value=3840, value=custom_width, step=10)
        custom_height = st.number_input("Custom height", min_value=240, max_value=3840, value=custom_height, step=10)

    preview_config = dict(config)
    preview_config.update({"export_preset": export_preset, "export_width": custom_width, "export_height": custom_height})
    preview_width, preview_height, _ = resolve_export_size(preview_config)
    st.caption(f"Selected output: {preview_width}x{preview_height}")

    st.subheader("Captions")
    burn_captions = st.checkbox("Burn captions", value=bool(config.get("burn_captions", True)))
    caption_source_options = ["auto", "existing_english", "create"]
    current_caption_source = str(config.get("caption_source", "auto")).lower().strip()
    if current_caption_source not in caption_source_options:
        current_caption_source = "auto"
    caption_source = st.selectbox(
        "Caption source",
        caption_source_options,
        index=caption_source_options.index(current_caption_source),
        format_func=lambda value: {
            "auto": "Auto: use existing English subtitles first, otherwise create",
            "existing_english": "Use existing English subtitles only",
            "create": "Always create captions with Whisper",
        }[value],
        help="Auto detects text-based English subtitle streams or same-folder SRT/ASS/VTT files. If none exist, ReelForge creates English captions with Whisper.",
    )
    prefer_sidecar_subtitles = st.checkbox(
        "Check sidecar subtitle files first",
        value=bool(config.get("prefer_sidecar_subtitles", True)),
        help="Checks files like video.en.srt, video.eng.srt, video.english.srt, or video.srt in the same folder as the video.",
    )
    translate_to_english = st.checkbox(
        "When creating captions, translate to English",
        value=str(config.get("whisper_task", "translate")).lower() == "translate",
        help="This only applies when no existing English captions/subtitles are found or when Caption source is set to Always create.",
    )
    source_language = st.text_input(
        "Source language code for generated captions (optional)",
        value="" if config.get("language") is None else str(config.get("language")),
        help="Leave blank for auto-detect. For Chinese videos, use zh to reduce off-track translation. Examples: zh, en, es, fr, hi, id.",
    )
    whisper_model = st.selectbox(
        "Whisper model for generated captions",
        ["tiny", "base", "small", "medium", "large-v3"],
        index=["tiny", "base", "small", "medium", "large-v3"].index(str(config.get("whisper_model", "base")))
        if str(config.get("whisper_model", "base")) in ["tiny", "base", "small", "medium", "large-v3"]
        else 1,
        help="Use small or medium for better Chinese-to-English captions. Bigger models are slower and download more data.",
    )
    whisper_beam_size = st.slider(
        "Translation accuracy / beam size",
        1,
        10,
        int(config.get("whisper_beam_size", 5)),
        help="Higher can improve generated caption accuracy but is slower.",
    )
    st.caption("Hard-burned subtitles are already part of the picture. ReelForge detects selectable embedded subtitle tracks and sidecar subtitle files.")

    st.subheader("Best-Part / Action Reel Selection")
    highlight_modes = ["hybrid", "action", "speech", "ai"]
    current_highlight = str(config.get("highlight_mode", "hybrid")).lower()
    if current_highlight not in highlight_modes:
        current_highlight = "hybrid"
    highlight_mode = st.selectbox(
        "How should ReelForge choose reels?",
        highlight_modes,
        index=highlight_modes.index(current_highlight),
        format_func=lambda value: {
            "hybrid": "Best parts: action + speech hooks",
            "action": "Action only: movement + audio peaks",
            "speech": "Speech hooks only",
            "ai": "Ollama AI transcript selection",
        }[value],
        help="Use Action when you want fights, movement, sports, dancing, vehicles, camera motion, or exciting scenes instead of only talking clips.",
    )
    action_sample_fps = st.slider(
        "Action scan detail",
        0.5,
        5.0,
        float(config.get("action_sample_fps", 2.0)),
        0.5,
        help="Higher scans more frames and can detect action better, but it is slower. 2.0 is a good default.",
    )
    boring_threshold = st.slider(
        "Skip boring strictness",
        0.10,
        0.60,
        float(config.get("boring_threshold", 0.28)),
        0.01,
        help="Higher values skip more low-motion/quiet sections. Lower values keep more clips.",
    )
    action_use_audio = st.checkbox("Use audio peaks to find action", value=bool(config.get("action_use_audio", True)))
    action_use_speech = st.checkbox("Use speech activity in best-part scoring", value=bool(config.get("action_use_speech", True)))
    use_ai = st.checkbox("Use Ollama AI highlight selection", value=bool(config.get("use_ollama_ai", False)) or highlight_mode == "ai")
    st.caption("Action mode scans motion, object movement, loud audio peaks, and active speech, then skips low-scoring boring parts.")

    st.subheader("AI + Full-Body Smart Framing")
    crop_mode = st.selectbox(
        "Crop mode",
        ["smart", "face", "center"],
        index=["smart", "face", "center"].index(str(config.get("crop_mode", "smart")))
        if str(config.get("crop_mode", "smart")) in ["smart", "face", "center"]
        else 0,
        help="Smart follows full bodies, face-based body estimates, and moving objects.",
    )
    smart_crop_faces = st.checkbox("Detect faces / face-body estimates", value=bool(config.get("smart_crop_faces", True)))
    smart_crop_people = st.checkbox("Detect full body / people", value=bool(config.get("smart_crop_people", True)))
    smart_crop_motion = st.checkbox("Detect moving people/objects", value=bool(config.get("smart_crop_motion", True)))
    smart_crop_dynamic = st.checkbox("Follow movement across the reel", value=bool(config.get("smart_crop_dynamic", True)))
    smart_full_body_priority = st.checkbox("Prioritize full body in frame", value=bool(config.get("smart_crop_full_body_priority", True)))
    auto_fit_when_cut = st.checkbox(
        "Use blurred full-frame fit if crop would cut the body/object",
        value=bool(config.get("auto_fit_when_subject_will_be_cut", True)),
        help="This keeps the full body/frame visible when the selected ratio is too narrow to crop safely.",
    )
    st.caption("Smart crop sample count is now automatic based on reel duration. No manual sample setting is needed.")

    st.subheader("History")
    history_enabled = st.checkbox("Save session history", value=bool(config.get("history_enabled", True)))
    history_copy_source = st.checkbox(
        "Copy original full video into session folder",
        value=bool(config.get("history_copy_source", False)),
        help="Uses more storage, but history remains viewable after the input file is moved/deleted.",
    )

    st.divider()
    music_path = st.text_input("Default music file path", value=str(config.get("music_path", "")))
    logo_path = st.text_input("Default overlay/logo file path", value=str(config.get("logo_path", "")))

sidebar_values = {
    "max_reels": max_reels,
    "min_clip_seconds": min_seconds,
    "max_clip_seconds": max_seconds,
    "export_preset": export_preset,
    "export_width": custom_width,
    "export_height": custom_height,
    "vertical_width": custom_width,
    "vertical_height": custom_height,
    "burn_captions": burn_captions,
    "caption_source": caption_source,
    "prefer_sidecar_subtitles": prefer_sidecar_subtitles,
    "whisper_task": "translate" if translate_to_english else "transcribe",
    "language": source_language.strip() or None,
    "whisper_model": whisper_model,
    "whisper_beam_size": whisper_beam_size,
    "use_ollama_ai": use_ai,
    "highlight_mode": "ai" if use_ai and highlight_mode == "ai" else highlight_mode,
    "action_sample_fps": action_sample_fps,
    "action_use_audio": action_use_audio,
    "action_use_speech": action_use_speech,
    "boring_threshold": boring_threshold,
    "crop_mode": crop_mode,
    "smart_crop": crop_mode == "smart",
    "smart_crop_faces": smart_crop_faces,
    "smart_crop_people": smart_crop_people,
    "smart_crop_motion": smart_crop_motion,
    "smart_crop_dynamic": smart_crop_dynamic,
    "smart_crop_full_body_priority": smart_full_body_priority,
    "auto_fit_when_subject_will_be_cut": auto_fit_when_cut,
    "history_enabled": history_enabled,
    "history_copy_source": history_copy_source,
    "music_path": music_path,
    "logo_path": logo_path,
}

create_tab, edit_tab, youtube_tab, history_tab = st.tabs(["Create Reels", "Edit Reels", "YouTube", "History"])

with create_tab:
    st.subheader("Source")
    source_type = st.radio(
        "Choose how ReelForge should get the source video",
        ["Upload/local file", "Direct video URL", "YouTube metadata/timestamp helper"],
        horizontal=True,
        help="Direct video URL works with real video-file links such as .mp4/.mov/.mkv/.webm/.m4v/.avi/.ts. The YouTube helper stores metadata/notes only and does not download the video.",
    )

    selected_video_path: Path | None = None

    if source_type == "Upload/local file":
        uploaded = st.file_uploader("Upload a long video", type=VIDEO_TYPES, key="create-upload")
        if uploaded is not None:
            selected_video_path = input_dir / uploaded.name
            selected_video_path.write_bytes(uploaded.getbuffer())
            st.success(f"Saved uploaded video: {selected_video_path}")
        else:
            videos = existing_files(input_dir, VIDEO_TYPES)
            if videos:
                choice = st.selectbox("Or choose a video already inside input/", videos, format_func=lambda p: p.name)
                selected_video_path = choice

    elif source_type == "Direct video URL":
        st.info("Paste a direct video file URL. Examples: your own server/cloud file ending in .mp4, .mov, .mkv, .webm, .m4v, .avi, or .ts.")
        direct_url = st.text_input("Direct video URL", placeholder="https://example.com/my-video.mp4")
        url_max_mb = st.number_input("Maximum download size (MB)", min_value=50, max_value=4096, value=1024, step=50)
        downloaded_key = "rf_direct_downloaded_source"

        if direct_url and is_youtube_url(direct_url):
            st.warning("YouTube links are handled by the YouTube metadata/timestamp helper below. Direct URL mode is for actual video file links.")

        if st.button("Download direct URL into input/", type="primary", disabled=not bool(direct_url.strip()) or is_youtube_url(direct_url)):
            try:
                with st.spinner("Downloading source video..."):
                    download = download_direct_video_url(
                        direct_url,
                        output_dir=input_dir / "downloaded_sources",
                        max_mb=int(url_max_mb),
                    )
                    record_path = save_direct_download_record(download)
                    st.session_state[downloaded_key] = download.path
                st.success(f"Downloaded: {download.path}")
                st.caption(f"Download record saved: {record_path}")
            except Exception as exc:
                st.error("Direct video download failed.")
                st.exception(exc)

        remembered = st.session_state.get(downloaded_key)
        if remembered and Path(remembered).exists():
            selected_video_path = Path(remembered)
            st.success(f"Selected downloaded source: {selected_video_path.name}")
        else:
            downloaded_videos = existing_files(input_dir / "downloaded_sources", VIDEO_TYPES)
            if downloaded_videos:
                choice = st.selectbox("Or choose a previously downloaded URL source", downloaded_videos, format_func=lambda p: p.name)
                selected_video_path = choice

    else:
        st.info("Paste a YouTube link to save a helper record with title/channel metadata, transcript notes, and timestamp ideas. This does not download the YouTube video.")
        helper_url = st.text_input("YouTube link", placeholder="https://www.youtube.com/watch?v=...")
        helper_transcript = st.text_area("Optional pasted transcript", height=160, placeholder="Paste a transcript here if you want ReelForge to store it with the helper project.")
        helper_notes = st.text_area("Optional timestamp notes", height=100, placeholder="Example: 00:12 funny moment\n01:05 best action part\n02:10 useful quote")
        if st.button("Create YouTube helper record", type="primary", disabled=not bool(helper_url.strip())):
            try:
                with st.spinner("Saving YouTube helper record..."):
                    record = create_youtube_helper_record(
                        helper_url,
                        transcript_text=helper_transcript,
                        timestamp_notes=helper_notes,
                    )
                    record_path = save_youtube_helper_record(record)
                st.success("YouTube helper record saved.")
                st.write(f"**Title:** {record.title}")
                if record.author_name:
                    st.write(f"**Channel/author:** {record.author_name}")
                st.code(str(record_path), language="text")
            except Exception as exc:
                st.error("Could not create YouTube helper record.")
                st.exception(exc)
        st.caption("To render actual reels, use Upload/local file or Direct video URL as the source.")

    if selected_video_path:
        st.subheader("Full Source Video")
        show_video(str(selected_video_path), caption="This is the original full video before editing.")
        st.info(
            f"Selection mode: **{sidebar_values['highlight_mode']}** · "
            f"Action scan: **{sidebar_values['action_sample_fps']} fps** · "
            f"Skip boring strictness: **{sidebar_values['boring_threshold']:.2f}**"
        )

        run = st.button("Create Reels", type="primary")
        if run:
            runtime_config = build_runtime_config(config, sidebar_values)
            with st.status("Creating reels...", expanded=True) as status:
                try:
                    outputs = process_video(selected_video_path, runtime_config)
                    status.update(label="Reels created", state="complete")
                except Exception as exc:
                    status.update(label="Error", state="error")
                    st.exception(exc)
                    outputs = []

            if outputs:
                st.header("Exported Reels")
                for index, output in enumerate(outputs, start=1):
                    st.subheader(output.name)
                    st.video(str(output))
                    video_download_button(output, f"Download {output.name}", key=f"download-new-{index}-{output.name}")
                st.info("This run has also been saved in the History tab. Use the Edit Reels tab to adjust trimming, framing, overlays, and music.")
    else:
        if source_type != "YouTube metadata/timestamp helper":
            st.info("Upload a video, paste a direct video file URL, or put a video inside the input/ folder.")



with youtube_tab:
    st.header("YouTube Channel Upload")
    st.info(
        "This tab uploads your finished ReelForge reels/Shorts to your connected YouTube channel. "
        "The old YouTube source-link section and the confusing local source-file selector have been removed."
    )

    st.subheader("Upload reels to your YouTube channel")
    st.caption("Uses the official YouTube Data API with OAuth. First upload is private by default.")
    all_reels = collect_history_reels(config)
    selected_reels: list[Path] = []
    if all_reels:
        selected_labels = st.multiselect("Choose reels to upload", [label for label, _ in all_reels])
        label_to_path = {label: path for label, path in all_reels}
        selected_reels = [label_to_path[label] for label in selected_labels]
    else:
        st.info("No exported reels found yet. Create reels first.")

    client_secrets = st.text_input("OAuth client secrets file", value=str(config.get("youtube_client_secrets_file", "client_secrets.json")))
    token_file = st.text_input("OAuth token file", value=str(config.get("youtube_token_file", "youtube_token.json")))
    yt_title = st.text_input("Base title", value="My ReelForge Short")
    yt_desc = st.text_area("Description", value="Created with ReelForge AI.")
    yt_tags = st.text_input("Tags, comma-separated", value="shorts,reels")
    yt_privacy = st.selectbox("Privacy", ["private", "unlisted", "public"], index=0)
    yt_category = st.text_input("Category ID", value=str(config.get("youtube_default_category_id", "22")))
    yt_made_for_kids = st.checkbox("Made for kids", value=bool(config.get("youtube_default_made_for_kids", False)))

    final_rights_ok = st.checkbox(
        "I have the rights to upload these reels to my YouTube channel",
        key="yt-upload-rights",
    )

    if st.button("Upload selected reels to YouTube", type="primary"):
        if not selected_reels:
            st.error("Select at least one reel to upload.")
        elif not final_rights_ok:
            st.error("Please confirm that you have the rights to upload these reels.")
        else:
            tags = [tag.strip() for tag in yt_tags.split(",") if tag.strip()]
            results = []
            with st.status("Uploading to YouTube...", expanded=True) as status:
                try:
                    for index, reel_path in enumerate(selected_reels, start=1):
                        title = yt_title if len(selected_reels) == 1 else f"{yt_title} #{index}"
                        st.write(f"Uploading {reel_path.name}...")
                        result = upload_video_to_youtube(
                            reel_path,
                            title=title,
                            description=yt_desc,
                            tags=tags,
                            privacy_status=yt_privacy,
                            category_id=yt_category,
                            made_for_kids=yt_made_for_kids,
                            client_secrets_file=client_secrets,
                            token_file=token_file,
                        )
                        results.append(result)
                        st.success(f"Uploaded: {result.watch_url}")
                    report_path = save_upload_results(results, Path(config.get("output_dir", "output")) / "youtube_uploads" / "dashboard_uploads.json")
                    status.update(label="Upload complete", state="complete")
                    st.info(f"Upload report saved: {report_path}")
                except Exception as exc:
                    status.update(label="Upload error", state="error")
                    st.exception(exc)

    with st.expander("First-time YouTube connection setup"):
        st.markdown(
            """
            1. Create a Google Cloud project.
            2. Enable **YouTube Data API v3**.
            3. Create an OAuth Client ID for a Desktop app.
            4. Download the JSON file and rename it to `client_secrets.json`.
            5. Put it in this ReelForge folder.
            6. Click upload here. A browser window will open so you can connect your YouTube channel.
            """
        )

with history_tab:
    st.header("Session History")
    st.caption("View each editing session, the full source video, and all reels created from that source video.")

    if st.button("Refresh history"):
        st.rerun()

    sessions = list_sessions(config)
    if not sessions:
        sessions = find_output_sessions(config.get("output_dir", "output"))
        if sessions:
            st.info("These are older output folders found by scanning output/. They may not include the original full video because they were created before history tracking was added.")

    if not sessions:
        st.info("No history yet. Create reels first, then come back here.")
    else:
        labels = [format_session_line(session) for session in sessions]
        selected_index = st.selectbox("Choose a session", range(len(labels)), format_func=lambda i: labels[i])
        session = sessions[selected_index]

        source = session.get("source_video") or {}
        reels = session.get("reels") or []

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Reels", int(session.get("export_count") or len(reels)))
        col2.metric("Format", session.get("export_label") or session.get("export_preset") or "Unknown")
        width = session.get("export_width")
        height = session.get("export_height")
        col3.metric("Size", f"{width}x{height}" if width and height else "Unknown")
        col4.metric("Duration", mmss(session.get("video_duration")))

        st.write(f"**Session ID:** `{session.get('session_id')}`")
        st.write(f"**Created:** {session.get('created_at')}")
        st.write(f"**Job folder:** `{session.get('job_dir')}`")

        st.divider()
        st.subheader("Full Source Video")
        if source.get("exists") and source.get("path"):
            st.write(f"**File:** {source.get('name')}  ")
            st.write(f"**Size:** {human_size(source.get('size_bytes'))}")
            if source.get("copied_to_history"):
                st.success("This source video was copied into the session folder, so the history is self-contained.")
            else:
                st.caption("This session uses the source video from its original/input location. If that file is moved or deleted, this preview will stop working.")
            show_video(str(source.get("path")))
            video_download_button(Path(str(source.get("path"))), f"Download full video: {source.get('name')}", key=f"download-source-{session.get('session_id')}")
        else:
            st.warning("The original full video could not be found. Turn on 'Copy original full video into session folder' for future sessions if you want history to remain self-contained.")
            original_path = source.get("original_path") or source.get("path")
            if original_path:
                st.code(str(original_path), language="text")

        st.divider()
        st.subheader("Edited Reels From This Video")
        if not reels:
            st.info("No reels were saved for this session.")
        else:
            for reel in reels:
                reel_path = Path(str(reel.get("path", "")))
                title = reel.get("title") or reel.get("name") or f"Reel {reel.get('index', '')}"
                with st.expander(f"Reel {reel.get('index', '')}: {title}", expanded=True):
                    left, right = st.columns([2, 1])
                    with left:
                        if reel.get("exists"):
                            st.video(str(reel_path))
                            video_download_button(reel_path, f"Download {reel_path.name}", key=f"download-reel-{session.get('session_id')}-{reel.get('index')}")
                        else:
                            st.warning(f"Reel file not found: {reel_path}")
                    with right:
                        st.write(f"**File:** {reel.get('name')}")
                        st.write(f"**Size:** {human_size(reel.get('size_bytes'))}")
                        if reel.get("clip_start") is not None and reel.get("clip_end") is not None:
                            st.write(f"**From full video:** {mmss(reel.get('clip_start'))} → {mmss(reel.get('clip_end'))}")
                        if reel.get("reason"):
                            st.write("**Why selected:**")
                            st.write(str(reel.get("reason")))
                        st.code(str(reel_path), language="text")

    st.divider()
    st.subheader("Edited Reel Files")
    edited_dir = Path(str(config.get("edited_output_dir", "output/edited_reels")))
    edited_files = existing_files(edited_dir, VIDEO_TYPES)
    if edited_files:
        for path in edited_files:
            with st.expander(path.name):
                st.video(str(path))
                video_download_button(path, f"Download {path.name}", key=f"download-edited-history-{path.name}")
                st.code(str(path), language="text")
    else:
        st.caption("No manual edited reels have been exported yet.")
