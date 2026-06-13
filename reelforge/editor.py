from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional, Sequence

from .captions import segments_for_clip, write_ass, write_srt
from .ffmpeg_utils import burn_ass_subtitles, cut_resized_clip, mix_background_music, overlay_logo
from .models import ClipPlan, TranscriptSegment
from .utils import clean_filename, ensure_dir


def render_clip(
    source_video: str | Path,
    clip: ClipPlan,
    segments: Sequence[TranscriptSegment],
    job_dir: str | Path,
    index: int,
    *,
    width: int,
    height: int,
    burn_captions: bool,
    caption_font: str,
    caption_font_size: int,
    caption_margin_bottom: int,
    crop_focus_x: Optional[float],
    crop_focus_y: Optional[float],
    crop_keyframes: Optional[Sequence[dict]] = None,
    framing_mode: str = "follow_crop",
    crop_zoom: float = 1.0,
    logo_path: str = "",
    logo_width: int = 160,
    logo_position: str = "top-right",
    music_path: str = "",
    music_volume: float = 0.12,
    original_volume: float = 1.0,
    keep_temp_files: bool = False,
) -> Path:
    job_dir = ensure_dir(job_dir)
    temp_dir = ensure_dir(job_dir / "temp")
    caption_dir = ensure_dir(job_dir / "captions")

    safe_title = clean_filename(clip.title, fallback=f"reel-{index}")
    final_output = job_dir / f"reel_{index:02d}_{safe_title}.mp4"

    stage = temp_dir / f"{index:02d}_01_framed.mp4"
    cut_resized_clip(
        source_video,
        stage,
        clip.start,
        clip.end,
        width,
        height,
        focus_x=crop_focus_x,
        focus_y=crop_focus_y,
        crop_keyframes=crop_keyframes,
        framing_mode=framing_mode,
        zoom=crop_zoom,
    )

    local_segments = segments_for_clip(segments, clip.start, clip.end)
    ass_path = caption_dir / f"reel_{index:02d}.ass"
    srt_path = caption_dir / f"reel_{index:02d}.srt"
    write_ass(
        ass_path,
        local_segments,
        width=width,
        height=height,
        font=caption_font,
        font_size=caption_font_size,
        margin_bottom=caption_margin_bottom,
    )
    write_srt(srt_path, local_segments)

    stage_counter = 2
    if burn_captions and local_segments:
        next_stage = temp_dir / f"{index:02d}_{stage_counter:02d}_captions.mp4"
        burn_ass_subtitles(stage, ass_path, next_stage)
        stage = next_stage
        stage_counter += 1

    if logo_path and Path(logo_path).exists():
        next_stage = temp_dir / f"{index:02d}_{stage_counter:02d}_logo.mp4"
        overlay_logo(stage, logo_path, next_stage, logo_width=logo_width, position=logo_position)
        stage = next_stage
        stage_counter += 1

    if music_path and Path(music_path).exists():
        next_stage = temp_dir / f"{index:02d}_{stage_counter:02d}_music.mp4"
        mix_background_music(
            stage,
            music_path,
            next_stage,
            duration=clip.duration,
            music_volume=music_volume,
            original_volume=original_volume,
        )
        stage = next_stage

    shutil.copy2(stage, final_output)

    if not keep_temp_files:
        shutil.rmtree(temp_dir, ignore_errors=True)

    return final_output
