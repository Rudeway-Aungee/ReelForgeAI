from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from .ffmpeg_utils import (
    add_text_overlay,
    apply_fades,
    change_speed,
    cut_resized_clip,
    get_video_info,
    mix_background_music,
    overlay_logo,
)
from .utils import clean_filename, ensure_dir


def edit_existing_reel(
    input_video: str | Path,
    output_dir: str | Path = "output/edited_reels",
    *,
    output_name: Optional[str] = None,
    width: int = 1080,
    height: int = 1920,
    trim_start: float = 0.0,
    trim_end: Optional[float] = None,
    framing_mode: str = "manual_crop",
    focus_x: float = 0.5,
    focus_y: float = 0.5,
    zoom: float = 1.0,
    music_path: str = "",
    music_volume: float = 0.12,
    original_volume: float = 1.0,
    overlay_path: str = "",
    overlay_width: int = 180,
    overlay_position: str = "top-right",
    text_overlay: str = "",
    text_position: str = "bottom",
    text_size: int = 64,
    text_start: float = 0.0,
    text_end: Optional[float] = None,
    speed: float = 1.0,
    fade_in: float = 0.0,
    fade_out: float = 0.0,
    keep_temp_files: bool = False,
) -> Path:
    """Edit an already-created reel.

    Supported free editing features:
    - cut/trim start and end
    - change output ratio/size
    - manual crop/framing with x/y focus and zoom
    - full-frame blurred-background fit
    - add music and control original/music volume
    - add image overlay/logo/watermark
    - add text overlay
    - speed change
    - fade in/out
    """
    input_video = Path(input_video)
    if not input_video.exists():
        raise FileNotFoundError(f"Input reel not found: {input_video}")

    info = get_video_info(input_video)
    source_duration = float(info.get("duration") or 0.0)
    start = max(0.0, float(trim_start or 0.0))
    end = float(trim_end) if trim_end is not None else source_duration
    end = min(source_duration, max(start + 0.1, end))

    output_dir = ensure_dir(output_dir)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if not output_name:
        output_name = f"edited_{stamp}_{clean_filename(input_video.stem)}.mp4"
    elif not output_name.lower().endswith(".mp4"):
        output_name += ".mp4"
    final_output = output_dir / output_name

    temp_dir = ensure_dir(output_dir / f"temp_edit_{stamp}")
    stage = temp_dir / "01_trim_frame.mp4"

    render_mode = "fit_blur" if framing_mode in {"fit_blur", "full_frame", "full-body-fit"} else "follow_crop"
    crop_focus_x = None if framing_mode == "center" else float(focus_x)
    crop_focus_y = None if framing_mode == "center" else float(focus_y)

    cut_resized_clip(
        input_video,
        stage,
        start,
        end,
        int(width),
        int(height),
        focus_x=crop_focus_x,
        focus_y=crop_focus_y,
        framing_mode=render_mode,
        zoom=float(zoom or 1.0),
    )

    counter = 2
    current_duration = max(0.1, end - start)

    if abs(float(speed or 1.0) - 1.0) > 0.001:
        next_stage = temp_dir / f"{counter:02d}_speed.mp4"
        change_speed(stage, next_stage, speed=float(speed))
        stage = next_stage
        current_duration = current_duration / float(speed)
        counter += 1

    if overlay_path and Path(overlay_path).exists():
        next_stage = temp_dir / f"{counter:02d}_overlay.mp4"
        overlay_logo(stage, overlay_path, next_stage, logo_width=int(overlay_width), position=overlay_position)
        stage = next_stage
        counter += 1

    if text_overlay.strip():
        next_stage = temp_dir / f"{counter:02d}_text.mp4"
        add_text_overlay(
            stage,
            next_stage,
            text_overlay,
            position=text_position,
            font_size=int(text_size),
            start_time=float(text_start or 0.0),
            end_time=text_end,
        )
        stage = next_stage
        counter += 1

    if fade_in > 0 or fade_out > 0:
        next_stage = temp_dir / f"{counter:02d}_fade.mp4"
        apply_fades(stage, next_stage, fade_in=float(fade_in or 0.0), fade_out=float(fade_out or 0.0))
        stage = next_stage
        counter += 1

    if music_path and Path(music_path).exists():
        next_stage = temp_dir / f"{counter:02d}_music.mp4"
        mix_background_music(
            stage,
            music_path,
            next_stage,
            duration=current_duration,
            music_volume=float(music_volume),
            original_volume=float(original_volume),
        )
        stage = next_stage

    shutil.copy2(stage, final_output)
    if not keep_temp_files:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return final_output
