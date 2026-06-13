from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .utils import require_executable, run_command

FFMPEG_HINT = (
    "Install FFmpeg, then close and reopen your terminal. "
    "Windows example: winget install Gyan.FFmpeg"
)


def check_ffmpeg() -> None:
    require_executable("ffmpeg", FFMPEG_HINT)
    require_executable("ffprobe", FFMPEG_HINT)


def ffprobe_json(video_path: str | Path) -> Dict:
    check_ffmpeg()
    result = run_command(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            "-show_format",
            str(video_path),
        ],
        capture_output=True,
    )
    return json.loads(result.stdout)


def get_video_info(video_path: str | Path) -> Dict[str, float | int | bool]:
    data = ffprobe_json(video_path)
    video_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not video_stream:
        raise RuntimeError(f"No video stream found in {video_path}")

    duration = float(data.get("format", {}).get("duration", 0.0))
    return {
        "width": int(video_stream.get("width", 0)),
        "height": int(video_stream.get("height", 0)),
        "duration": duration,
        "has_audio": audio_stream is not None,
    }


def repair_ts_to_mp4(
    source_video: str | Path,
    output_path: str | Path,
    *,
    preview_max_width: int | None = None,
    crf: int = 22,
) -> Path:
    """Create a clean browser/editing friendly MP4 from a problematic .ts file.

    Some MPEG-TS/H.264 files have missing reference frames or broken timestamps.
    Copy/remux is not enough for those files, so this function decodes what it can,
    discards corrupt packets, regenerates timestamps, and re-encodes to H.264/AAC.
    """
    check_ffmpeg()
    source_path = Path(source_video)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    vf_parts = ["scale=trunc(iw/2)*2:trunc(ih/2)*2", "format=yuv420p"]
    if preview_max_width and int(preview_max_width) > 0:
        vf_parts = [f"scale=trunc(min({int(preview_max_width)}\\,iw)/2)*2:-2", "format=yuv420p"]

    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-fflags",
        "+genpts+discardcorrupt",
        "-err_detect",
        "ignore_err",
        "-i",
        str(source_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-sn",
        "-dn",
        "-vf",
        ",".join(vf_parts),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(int(crf)),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-max_muxing_queue_size",
        "9999",
        "-avoid_negative_ts",
        "make_zero",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    run_command(command)
    if not output_path.exists() or output_path.stat().st_size == 0:
        raise RuntimeError(f"TS repair did not create a usable file: {output_path}")
    return output_path


def escape_filter_path(path: str | Path) -> str:
    # FFmpeg filter paths need forward slashes and escaped colons on Windows.
    value = str(Path(path).resolve()).replace("\\", "/")
    value = value.replace(":", r"\:").replace("'", r"\'")
    return value


def _crop_expr(axis_size: str, output_size: str, focus: Optional[float]) -> str:
    if focus is None:
        return f"({axis_size}-{output_size})/2"
    focus = min(1.0, max(0.0, float(focus)))
    # Escape commas because this expression lives inside the FFmpeg filtergraph.
    return f"min(max({axis_size}*{focus:.4f}-{output_size}/2\\,0)\\,{axis_size}-{output_size})"


def _keyframe_expr(axis_size: str, output_size: str, keyframes: Sequence[Dict], axis: str) -> str:
    """Create a time-based FFmpeg expression for dynamic crop movement."""
    cleaned: List[Dict] = []
    for item in keyframes:
        try:
            t = float(item.get("time", 0.0))
            focus = float(item.get(axis, 0.5))
        except Exception:
            continue
        cleaned.append({"time": max(0.0, t), axis: min(1.0, max(0.0, focus))})

    if not cleaned:
        return _crop_expr(axis_size, output_size, None)

    cleaned.sort(key=lambda item: item["time"])
    # Keep the FFmpeg expression readable and safe. The smart crop analyzer already caps
    # samples, but this prevents accidental very large expressions.
    cleaned = cleaned[:64]
    expr = _crop_expr(axis_size, output_size, cleaned[0][axis])
    for item in cleaned[1:]:
        value = _crop_expr(axis_size, output_size, item[axis])
        expr = f"if(gte(t\\,{item['time']:.3f})\\,{value}\\,{expr})"
    return expr


def build_crop_filter(
    width: int,
    height: int,
    focus_x: Optional[float] = None,
    focus_y: Optional[float] = None,
    *,
    crop_keyframes: Optional[Sequence[Dict]] = None,
    zoom: float = 1.0,
) -> str:
    zoom = max(1.0, float(zoom or 1.0))
    scaled_width = max(width, int(round(width * zoom)))
    scaled_height = max(height, int(round(height * zoom)))

    if crop_keyframes:
        x_expr = _keyframe_expr("iw", "ow", crop_keyframes, "x")
        y_expr = _keyframe_expr("ih", "oh", crop_keyframes, "y")
    else:
        x_expr = _crop_expr("iw", "ow", focus_x)
        y_expr = _crop_expr("ih", "oh", focus_y)

    return (
        f"setpts=PTS-STARTPTS,"
        f"scale={scaled_width}:{scaled_height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}:{x_expr}:{y_expr},"
        "setsar=1"
    )


def build_fit_blur_filter(width: int, height: int, *, blur: int = 24) -> str:
    """Keep the full source frame visible on a blurred background.

    This is used when a narrow output ratio would cut off the full body or a moving object.
    """
    return (
        "[0:v]setpts=PTS-STARTPTS,split=2[bg][fg];"
        f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},boxblur={blur}:1[bgout];"
        f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fgout];"
        "[bgout][fgout]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
    )


def build_vertical_filter(width: int, height: int, face_center_x: Optional[float] = None) -> str:
    # Backwards-compatible wrapper used by older code.
    return build_crop_filter(width, height, focus_x=face_center_x, focus_y=None)


def cut_resized_clip(
    source_video: str | Path,
    output_path: str | Path,
    start: float,
    end: float,
    width: int,
    height: int,
    focus_x: Optional[float] = None,
    focus_y: Optional[float] = None,
    *,
    crop_keyframes: Optional[Sequence[Dict]] = None,
    framing_mode: str = "follow_crop",
    zoom: float = 1.0,
) -> None:
    check_ffmpeg()
    duration = max(0.1, end - start)
    base_command = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(source_video),
        "-t",
        f"{duration:.3f}",
    ]

    if framing_mode == "fit_blur":
        command = base_command + [
            "-filter_complex",
            build_fit_blur_filter(width, height),
            "-map",
            "[v]",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    else:
        vf = build_crop_filter(width, height, focus_x, focus_y, crop_keyframes=crop_keyframes, zoom=zoom)
        command = base_command + [
            "-vf",
            vf,
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    run_command(command)


def cut_vertical_clip(
    source_video: str | Path,
    output_path: str | Path,
    start: float,
    end: float,
    width: int,
    height: int,
    face_center_x: Optional[float] = None,
) -> None:
    # Backwards-compatible wrapper used by older code.
    cut_resized_clip(
        source_video,
        output_path,
        start,
        end,
        width,
        height,
        focus_x=face_center_x,
        focus_y=None,
    )


def burn_ass_subtitles(input_video: str | Path, ass_file: str | Path, output_path: str | Path) -> None:
    check_ffmpeg()
    escaped_ass = escape_filter_path(ass_file)
    command = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_video),
        "-vf",
        f"subtitles='{escaped_ass}'",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    run_command(command)


def overlay_logo(
    input_video: str | Path,
    logo_path: str | Path,
    output_path: str | Path,
    logo_width: int = 160,
    position: str = "top-right",
) -> None:
    check_ffmpeg()
    positions = {
        "top-right": "W-w-40:40",
        "top-left": "40:40",
        "bottom-right": "W-w-40:H-h-40",
        "bottom-left": "40:H-h-40",
        "center": "(W-w)/2:(H-h)/2",
    }
    overlay_position = positions.get(position, positions["top-right"])
    filter_complex = f"[1:v]scale={logo_width}:-1[logo];[0:v][logo]overlay={overlay_position}[v]"
    command = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_video),
        "-i",
        str(logo_path),
        "-filter_complex",
        filter_complex,
        "-map",
        "[v]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    run_command(command)


def mix_background_music(
    input_video: str | Path,
    music_path: str | Path,
    output_path: str | Path,
    duration: float,
    music_volume: float = 0.12,
    original_volume: float = 1.0,
) -> None:
    check_ffmpeg()
    info = get_video_info(input_video)
    if not info.get("has_audio"):
        filter_complex = f"[1:a]volume={music_volume},atrim=0:{duration:.3f}[a]"
    else:
        filter_complex = (
            f"[0:a]volume={original_volume}[a0];"
            f"[1:a]volume={music_volume},atrim=0:{duration:.3f}[a1];"
            "[a0][a1]amix=inputs=2:duration=first:dropout_transition=2[a]"
        )

    command = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_video),
        "-stream_loop",
        "-1",
        "-i",
        str(music_path),
        "-filter_complex",
        filter_complex,
        "-map",
        "0:v:0",
        "-map",
        "[a]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    run_command(command)


def _escape_drawtext_text(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("%", r"\%")
        .replace("\n", r"\n")
    )


def add_text_overlay(
    input_video: str | Path,
    output_path: str | Path,
    text: str,
    *,
    position: str = "bottom",
    font_size: int = 64,
    font_color: str = "white",
    border_color: str = "black",
    start_time: float = 0.0,
    end_time: Optional[float] = None,
) -> None:
    check_ffmpeg()
    text = _escape_drawtext_text(text)
    positions = {
        "top": "x=(w-text_w)/2:y=80",
        "center": "x=(w-text_w)/2:y=(h-text_h)/2",
        "bottom": "x=(w-text_w)/2:y=h-text_h-140",
        "top-left": "x=60:y=80",
        "top-right": "x=w-text_w-60:y=80",
        "bottom-left": "x=60:y=h-text_h-140",
        "bottom-right": "x=w-text_w-60:y=h-text_h-140",
    }
    xy = positions.get(position, positions["bottom"])
    if end_time is None or end_time <= start_time:
        enable = f"gte(t\\,{start_time:.3f})"
    else:
        enable = f"between(t\\,{start_time:.3f}\\,{end_time:.3f})"
    vf = (
        f"drawtext=text='{text}':fontsize={int(font_size)}:fontcolor={font_color}:"
        f"borderw=4:bordercolor={border_color}:{xy}:enable='{enable}'"
    )
    command = [
        "ffmpeg", "-y", "-i", str(input_video),
        "-vf", vf,
        "-map", "0:v:0", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "copy", "-movflags", "+faststart", str(output_path),
    ]
    run_command(command)


def apply_fades(
    input_video: str | Path,
    output_path: str | Path,
    *,
    fade_in: float = 0.0,
    fade_out: float = 0.0,
) -> None:
    check_ffmpeg()
    duration = float(get_video_info(input_video).get("duration") or 0.0)
    video_filters: List[str] = []
    audio_filters: List[str] = []
    if fade_in > 0:
        video_filters.append(f"fade=t=in:st=0:d={fade_in:.3f}")
        audio_filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
    if fade_out > 0 and duration > fade_out:
        start = max(0.0, duration - fade_out)
        video_filters.append(f"fade=t=out:st={start:.3f}:d={fade_out:.3f}")
        audio_filters.append(f"afade=t=out:st={start:.3f}:d={fade_out:.3f}")

    if not video_filters and not audio_filters:
        Path(output_path).write_bytes(Path(input_video).read_bytes())
        return

    info = get_video_info(input_video)
    if info.get("has_audio") and audio_filters:
        filter_complex = f"[0:v]{','.join(video_filters)}[v];[0:a]{','.join(audio_filters)}[a]"
        command = [
            "ffmpeg", "-y", "-i", str(input_video),
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-movflags", "+faststart", str(output_path),
        ]
    else:
        command = [
            "ffmpeg", "-y", "-i", str(input_video),
            "-vf", ",".join(video_filters),
            "-map", "0:v:0", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "copy", "-movflags", "+faststart", str(output_path),
        ]
    run_command(command)


def change_speed(
    input_video: str | Path,
    output_path: str | Path,
    *,
    speed: float = 1.0,
) -> None:
    check_ffmpeg()
    speed = float(speed or 1.0)
    if abs(speed - 1.0) < 0.001:
        Path(output_path).write_bytes(Path(input_video).read_bytes())
        return
    if speed < 0.5 or speed > 2.0:
        raise ValueError("Speed editing currently supports 0.5x to 2.0x.")
    info = get_video_info(input_video)
    v_expr = 1.0 / speed
    if info.get("has_audio"):
        filter_complex = f"[0:v]setpts={v_expr:.6f}*PTS[v];[0:a]atempo={speed:.6f}[a]"
        command = [
            "ffmpeg", "-y", "-i", str(input_video),
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-movflags", "+faststart", str(output_path),
        ]
    else:
        command = [
            "ffmpeg", "-y", "-i", str(input_video),
            "-vf", f"setpts={v_expr:.6f}*PTS",
            "-map", "0:v:0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-movflags", "+faststart", str(output_path),
        ]
    run_command(command)
