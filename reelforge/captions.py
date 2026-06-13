from __future__ import annotations

from pathlib import Path
from typing import Sequence

from .models import TranscriptSegment
from .utils import seconds_to_ass_time, seconds_to_timestamp, wrap_caption_text


def _ass_escape(text: str) -> str:
    return (
        text.replace("{", "")
        .replace("}", "")
        .replace("\\", "")
        .replace("\n", " ")
        .strip()
    )


def segments_for_clip(
    segments: Sequence[TranscriptSegment],
    clip_start: float,
    clip_end: float,
) -> list[TranscriptSegment]:
    local_segments: list[TranscriptSegment] = []
    for segment in segments:
        if segment.end <= clip_start or segment.start >= clip_end:
            continue
        start = max(0.0, segment.start - clip_start)
        end = min(clip_end - clip_start, segment.end - clip_start)
        if end <= start:
            continue
        local_segments.append(TranscriptSegment(start=start, end=end, text=segment.text))
    return local_segments


def write_srt(
    path: str | Path,
    segments: Sequence[TranscriptSegment],
) -> None:
    path = Path(path)
    lines: list[str] = []
    for number, segment in enumerate(segments, start=1):
        text = segment.text.strip()
        if not text:
            continue
        lines.extend(
            [
                str(number),
                f"{seconds_to_timestamp(segment.start)} --> {seconds_to_timestamp(segment.end)}",
                text,
                "",
            ]
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def write_ass(
    path: str | Path,
    segments: Sequence[TranscriptSegment],
    *,
    width: int = 1080,
    height: int = 1920,
    font: str = "Arial",
    font_size: int = 72,
    margin_bottom: int = 220,
) -> None:
    path = Path(path)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H99000000,-1,0,0,0,100,100,0,0,1,4,2,2,70,70,{margin_bottom},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: list[str] = []
    for segment in segments:
        text = wrap_caption_text(_ass_escape(segment.text), max_chars=30)
        if not text:
            continue
        start = seconds_to_ass_time(segment.start)
        end = seconds_to_ass_time(segment.end)
        events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")

    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
