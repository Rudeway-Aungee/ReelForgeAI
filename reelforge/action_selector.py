from __future__ import annotations

import math
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import cv2
import numpy as np

from .models import ClipPlan, TranscriptSegment
from .utils import clean_filename, write_json


@dataclass
class ActionSample:
    time: float
    motion: float
    audio: float = 0.0
    speech: float = 0.0
    score: float = 0.0

    def to_dict(self) -> Dict:
        return asdict(self)


def _safe_percentile(values: Sequence[float], percentile: float, default: float = 1.0) -> float:
    cleaned = [float(v) for v in values if math.isfinite(float(v))]
    if not cleaned:
        return default
    value = float(np.percentile(np.array(cleaned, dtype=np.float32), percentile))
    if value <= 1e-9:
        return default
    return value


def _norm(value: float, scale: float) -> float:
    if scale <= 1e-9:
        return 0.0
    return max(0.0, min(1.0, float(value) / float(scale)))


def sample_video_motion(
    video_path: str | Path,
    *,
    video_duration: float,
    sample_fps: float = 2.0,
    max_width: int = 192,
) -> List[Tuple[float, float]]:
    """Return (time, motion_score) samples based on frame difference.

    This is intentionally lightweight so it works locally for long videos. It catches
    action, camera movement, moving people, vehicles, hand movement, and other object
    motion. It does not need a paid AI model.
    """
    path = str(video_path)
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return []

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
    duration = float(video_duration or (total_frames / fps if fps else 0.0))
    if duration <= 0:
        duration = float(total_frames / fps) if fps else 0.0
    if duration <= 0:
        cap.release()
        return []

    interval = max(0.25, 1.0 / max(0.1, float(sample_fps)))
    times = np.arange(0.0, duration, interval, dtype=np.float32)

    prev_gray = None
    samples: List[Tuple[float, float]] = []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        h, w = frame.shape[:2]
        if w > max_width:
            new_h = max(2, int(round(h * (max_width / w))))
            frame = cv2.resize(frame, (max_width, new_h), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        if prev_gray is None:
            motion = 0.0
        else:
            diff = cv2.absdiff(gray, prev_gray)
            # Weighted motion: average difference plus moving-pixel percentage.
            mean_diff = float(np.mean(diff)) / 255.0
            moving_pixels = float(np.mean(diff > 18))
            motion = (0.55 * mean_diff) + (0.45 * moving_pixels)
        samples.append((float(t), motion))
        prev_gray = gray

    cap.release()
    return samples


def audio_energy_samples(
    video_path: str | Path,
    *,
    video_duration: float,
    bucket_seconds: float = 0.5,
    sample_rate: int = 8000,
) -> List[Tuple[float, float]]:
    """Return normalized-ish audio RMS samples using FFmpeg decoded PCM.

    Loud music, shouting, impacts, cheering, and sudden sound often mark interesting
    action moments. If audio decoding fails, return an empty list and continue with
    visual motion only.
    """
    bucket_seconds = max(0.2, float(bucket_seconds))
    bytes_per_sample = 2
    samples_per_bucket = max(1, int(sample_rate * bucket_seconds))
    bytes_per_bucket = samples_per_bucket * bytes_per_sample
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "s16le",
        "-",
    ]
    try:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except Exception:
        return []

    samples: List[Tuple[float, float]] = []
    if proc.stdout is None:
        return []

    t = 0.0
    try:
        while True:
            chunk = proc.stdout.read(bytes_per_bucket)
            if not chunk:
                break
            if len(chunk) < 4:
                break
            arr = np.frombuffer(chunk, dtype=np.int16).astype(np.float32)
            if arr.size == 0:
                continue
            rms = float(np.sqrt(np.mean(np.square(arr)))) / 32768.0
            samples.append((t, rms))
            t += bucket_seconds
            if video_duration and t > video_duration + bucket_seconds:
                break
    finally:
        try:
            proc.kill()
        except Exception:
            pass
    return samples


def speech_activity_samples(
    segments: Sequence[TranscriptSegment], *, video_duration: float, bucket_seconds: float = 0.5) -> List[Tuple[float, float]]:
    if not segments or video_duration <= 0:
        return []
    buckets = int(math.ceil(video_duration / bucket_seconds))
    scores = np.zeros(max(1, buckets), dtype=np.float32)
    for segment in segments:
        start = max(0, int(segment.start / bucket_seconds))
        end = min(buckets - 1, int(max(segment.end, segment.start + bucket_seconds) / bucket_seconds))
        duration = max(0.2, segment.end - segment.start)
        words = len(segment.text.split())
        density = min(1.0, (words / duration) / 3.0)
        punctuation_bonus = 0.15 if ("!" in segment.text or "?" in segment.text) else 0.0
        value = min(1.0, density + punctuation_bonus)
        scores[start : end + 1] = np.maximum(scores[start : end + 1], value)
    return [(i * bucket_seconds, float(v)) for i, v in enumerate(scores)]


def _value_at(samples: Sequence[Tuple[float, float]], t: float, default: float = 0.0) -> float:
    if not samples:
        return default
    # Samples are evenly spaced enough; nearest previous sample is fine.
    times = [item[0] for item in samples]
    idx = np.searchsorted(times, t, side="right") - 1
    if idx < 0:
        return default
    idx = min(idx, len(samples) - 1)
    return float(samples[idx][1])


def build_action_timeline(
    video_path: str | Path,
    *,
    video_duration: float,
    segments: Sequence[TranscriptSegment] | None = None,
    sample_fps: float = 2.0,
    include_audio: bool = True,
    include_speech: bool = True,
    motion_weight: float = 0.58,
    audio_weight: float = 0.27,
    speech_weight: float = 0.15,
) -> List[ActionSample]:
    motion_raw = sample_video_motion(video_path, video_duration=video_duration, sample_fps=sample_fps)
    if not motion_raw:
        return []

    audio_raw = audio_energy_samples(video_path, video_duration=video_duration, bucket_seconds=1.0 / max(0.1, sample_fps)) if include_audio else []
    speech_raw = speech_activity_samples(segments or [], video_duration=video_duration, bucket_seconds=1.0 / max(0.1, sample_fps)) if include_speech else []

    motion_scale = _safe_percentile([v for _, v in motion_raw], 92, default=max([v for _, v in motion_raw] or [1.0]))
    audio_scale = _safe_percentile([v for _, v in audio_raw], 88, default=max([v for _, v in audio_raw] or [1.0]))

    timeline: List[ActionSample] = []
    for t, motion in motion_raw:
        motion_n = _norm(motion, motion_scale)
        audio_n = _norm(_value_at(audio_raw, t), audio_scale) if audio_raw else 0.0
        speech_n = _value_at(speech_raw, t) if speech_raw else 0.0
        score = (motion_weight * motion_n) + (audio_weight * audio_n) + (speech_weight * speech_n)
        timeline.append(ActionSample(time=float(t), motion=motion_n, audio=audio_n, speech=speech_n, score=float(score)))
    return timeline


def _window_score(samples: Sequence[ActionSample], start: float, end: float, boring_threshold: float) -> Tuple[float, Dict[str, float]]:
    inside = [s for s in samples if start <= s.time <= end]
    if not inside:
        return 0.0, {"motion": 0.0, "audio": 0.0, "speech": 0.0, "active_ratio": 0.0, "peak": 0.0}
    scores = np.array([s.score for s in inside], dtype=np.float32)
    motion = float(np.mean([s.motion for s in inside]))
    audio = float(np.mean([s.audio for s in inside]))
    speech = float(np.mean([s.speech for s in inside]))
    active_ratio = float(np.mean(scores >= boring_threshold))
    # Action reels should reward peaks, not only average movement.
    peak = float(np.percentile(scores, 88))
    top_mean = float(np.mean(np.sort(scores)[-max(1, len(scores) // 4) :]))
    score = (0.42 * float(np.mean(scores))) + (0.34 * top_mean) + (0.16 * peak) + (0.08 * active_ratio)
    if active_ratio < 0.12:
        score *= 0.35
    return float(score), {"motion": motion, "audio": audio, "speech": speech, "active_ratio": active_ratio, "peak": peak}


def _overlaps(a: ClipPlan, b: ClipPlan, padding: float = 2.0) -> bool:
    return not (a.end + padding <= b.start or b.end + padding <= a.start)


def action_highlight_selection(
    video_path: str | Path,
    *,
    segments: Sequence[TranscriptSegment],
    video_duration: float,
    max_reels: int,
    min_clip_seconds: int,
    max_clip_seconds: int,
    sample_fps: float = 2.0,
    include_audio: bool = True,
    include_speech: bool = True,
    boring_threshold: float = 0.28,
    output_report_path: str | Path | None = None,
) -> List[ClipPlan]:
    """Choose clips based on motion, action, loudness, and speech activity.

    This is the feature that skips boring parts: clips with little motion, low sound,
    and weak speech activity receive low scores and are ignored.
    """
    timeline = build_action_timeline(
        video_path,
        video_duration=video_duration,
        segments=segments,
        sample_fps=sample_fps,
        include_audio=include_audio,
        include_speech=include_speech,
    )
    if not timeline:
        return []

    min_clip_seconds = int(max(3, min_clip_seconds))
    max_clip_seconds = int(max(min_clip_seconds, max_clip_seconds))
    target = float(min(max_clip_seconds, max(min_clip_seconds, 24)))
    step = max(2.0, min(8.0, target / 3.0))

    candidates: List[ClipPlan] = []
    details: List[Dict] = []
    t = 0.0
    while t < video_duration - 1.0:
        end = min(video_duration, t + target)
        score, metrics = _window_score(timeline, t, end, boring_threshold)
        if score >= boring_threshold * 0.62:
            reason = (
                "Selected as action/best-part reel: "
                f"motion={metrics['motion']:.2f}, audio={metrics['audio']:.2f}, "
                f"speech={metrics['speech']:.2f}, active={metrics['active_ratio']:.2f}."
            )
            candidates.append(
                ClipPlan(
                    start=max(0.0, t - 0.75),
                    end=min(video_duration, end + 0.75),
                    title="Action / best part",
                    reason=reason,
                    score=float(score),
                )
            )
        details.append({"start": t, "end": end, "score": score, **metrics})
        t += step

    if not candidates:
        # Last chance: use highest windows so the user still gets something.
        best = sorted(details, key=lambda item: item["score"], reverse=True)[:max_reels]
        for item in best:
            if item["score"] <= 0:
                continue
            candidates.append(
                ClipPlan(
                    start=float(item["start"]),
                    end=float(item["end"]),
                    title="Best available moment",
                    reason="No strong action was detected, so this was the highest-scoring available moment.",
                    score=float(item["score"]),
                )
            )

    selected: List[ClipPlan] = []
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        if any(_overlaps(candidate, existing, padding=max(2.0, min_clip_seconds * 0.18)) for existing in selected):
            continue
        selected.append(candidate)
        if len(selected) >= max_reels:
            break

    selected.sort(key=lambda item: item.start)

    if output_report_path:
        try:
            report = {
                "mode": "action",
                "video": str(video_path),
                "duration": video_duration,
                "sample_fps": sample_fps,
                "boring_threshold": boring_threshold,
                "timeline": [s.to_dict() for s in timeline],
                "windows": details,
                "selected": [c.to_dict() for c in selected],
            }
            write_json(Path(output_report_path), report)
        except Exception:
            pass

    return selected
