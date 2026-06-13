from __future__ import annotations

import math
from typing import Iterable, List, Sequence

from .models import ClipPlan, TranscriptSegment
from .ollama_client import ask_ollama_for_highlights
from .action_selector import action_highlight_selection

HOOK_KEYWORDS = [
    "important", "secret", "mistake", "problem", "solution", "best", "worst",
    "never", "always", "why", "how", "what", "money", "ai", "business",
    "exam", "pass", "fail", "learn", "remember", "simple", "easy", "fast",
    "warning", "truth", "story", "listen", "watch", "step", "tips", "hack",
]


def transcript_to_text(segments: Sequence[TranscriptSegment]) -> str:
    lines = []
    for segment in segments:
        lines.append(f"[{segment.start:.1f}-{segment.end:.1f}] {segment.text}")
    return "\n".join(lines)


def _score_segment(segment: TranscriptSegment) -> float:
    text = segment.text.lower()
    score = 0.0

    for keyword in HOOK_KEYWORDS:
        if keyword in text:
            score += 1.5

    if "?" in segment.text:
        score += 2.0
    if "!" in segment.text:
        score += 1.0
    if any(char.isdigit() for char in segment.text):
        score += 0.6

    word_count = len(segment.text.split())
    duration = max(0.1, segment.end - segment.start)
    words_per_second = word_count / duration
    if words_per_second > 2.0:
        score += 0.8

    if 6 <= word_count <= 35:
        score += 0.5

    return score


def _overlaps(a: ClipPlan, b: ClipPlan, padding: float = 3.0) -> bool:
    return not (a.end + padding <= b.start or b.end + padding <= a.start)


def _normalize_clip_to_limits(
    clip: ClipPlan,
    video_duration: float,
    min_clip_seconds: int,
    max_clip_seconds: int,
) -> ClipPlan:
    start = max(0.0, clip.start)
    end = min(video_duration, clip.end)
    duration = end - start

    if duration < min_clip_seconds:
        extra = min_clip_seconds - duration
        start = max(0.0, start - extra / 2)
        end = min(video_duration, end + extra / 2)
        if end - start < min_clip_seconds:
            end = min(video_duration, start + min_clip_seconds)

    if end - start > max_clip_seconds:
        end = start + max_clip_seconds

    return ClipPlan(start=start, end=end, title=clip.title, reason=clip.reason, score=clip.score)


def keyword_highlight_selection(
    segments: Sequence[TranscriptSegment],
    *,
    max_reels: int,
    min_clip_seconds: int,
    max_clip_seconds: int,
    video_duration: float,
) -> List[ClipPlan]:
    if not segments:
        return []

    scored = [(index, _score_segment(segment)) for index, segment in enumerate(segments)]
    scored.sort(key=lambda item: item[1], reverse=True)

    candidates: List[ClipPlan] = []
    for index, score in scored:
        if score <= 0:
            continue

        start = max(0.0, segments[index].start - 1.5)
        end = segments[index].end + 1.5
        text_parts = [segments[index].text]

        cursor = index + 1
        while end - start < min_clip_seconds and cursor < len(segments):
            end = segments[cursor].end + 1.0
            text_parts.append(segments[cursor].text)
            cursor += 1

        # Add a little more context if still below the ideal short-form duration.
        while end - start < min(max_clip_seconds, min_clip_seconds + 10) and cursor < len(segments):
            if segments[cursor].end - start > max_clip_seconds:
                break
            end = segments[cursor].end + 0.5
            text_parts.append(segments[cursor].text)
            cursor += 1

        title_text = " ".join(text_parts).strip()
        title = title_text[:68] + ("..." if len(title_text) > 68 else "")
        candidate = ClipPlan(
            start=start,
            end=min(video_duration, end),
            title=title or "Auto selected reel",
            reason="Selected by keyword, question, number, or speech-density scoring.",
            score=score,
        )
        candidate = _normalize_clip_to_limits(
            candidate,
            video_duration,
            min_clip_seconds,
            max_clip_seconds,
        )
        if candidate.duration >= min_clip_seconds * 0.75:
            candidates.append(candidate)

    if not candidates:
        # Fallback: create evenly spaced clips from the video.
        fallback_duration = min(max_clip_seconds, max(min_clip_seconds, 30))
        step = max(fallback_duration, video_duration / max(1, max_reels))
        cursor = 0.0
        while cursor < video_duration and len(candidates) < max_reels:
            candidates.append(
                ClipPlan(
                    start=cursor,
                    end=min(video_duration, cursor + fallback_duration),
                    title="Fallback reel",
                    reason="No strong transcript hook was found, so this clip was created from the timeline.",
                    score=0.1,
                )
            )
            cursor += step

    selected: List[ClipPlan] = []
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        if any(_overlaps(candidate, existing) for existing in selected):
            continue
        selected.append(candidate)
        if len(selected) >= max_reels:
            break

    selected.sort(key=lambda item: item.start)
    return selected


def _merge_clip_lists(
    clip_lists: Sequence[Sequence[ClipPlan]],
    *,
    max_reels: int,
    video_duration: float,
    min_clip_seconds: int,
    max_clip_seconds: int,
) -> List[ClipPlan]:
    candidates: List[ClipPlan] = []
    for clips in clip_lists:
        for clip in clips:
            candidates.append(
                _normalize_clip_to_limits(
                    clip,
                    video_duration,
                    min_clip_seconds,
                    max_clip_seconds,
                )
            )

    selected: List[ClipPlan] = []
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        if any(_overlaps(candidate, existing, padding=2.0) for existing in selected):
            continue
        selected.append(candidate)
        if len(selected) >= max_reels:
            break
    selected.sort(key=lambda item: item.start)
    return selected


def select_highlights(
    segments: Sequence[TranscriptSegment],
    *,
    video_duration: float,
    max_reels: int,
    min_clip_seconds: int,
    max_clip_seconds: int,
    use_ollama_ai: bool = False,
    ollama_model: str = "llama3.2",
    ollama_url: str = "http://localhost:11434/api/generate",
    video_path: str | None = None,
    highlight_mode: str = "hybrid",
    action_sample_fps: float = 2.0,
    action_use_audio: bool = True,
    action_use_speech: bool = True,
    boring_threshold: float = 0.28,
    action_report_path: str | None = None,
) -> List[ClipPlan]:
    highlight_mode = str(highlight_mode or "hybrid").lower().strip()
    if highlight_mode == "ai":
        use_ollama_ai = True

    if use_ollama_ai and segments:
        try:
            print("Asking Ollama to choose highlights...")
            ai_clips = ask_ollama_for_highlights(
                transcript_to_text(segments),
                model=ollama_model,
                url=ollama_url,
                max_reels=max_reels,
                min_clip_seconds=min_clip_seconds,
                max_clip_seconds=max_clip_seconds,
            )
            normalized: List[ClipPlan] = []
            for clip in ai_clips:
                clip.reason = "Selected by local Ollama AI. " + (clip.reason or "")
                clip.score = max(float(clip.score or 0.0), 1.0)
                normalized.append(
                    _normalize_clip_to_limits(
                        clip,
                        video_duration,
                        min_clip_seconds,
                        max_clip_seconds,
                    )
                )
            if normalized and highlight_mode == "ai":
                return normalized[:max_reels]
            if normalized and highlight_mode == "hybrid":
                # Hybrid still checks action so visually exciting parts can beat plain talking clips.
                ai_candidates = normalized[: max_reels * 2]
            else:
                ai_candidates = []
        except Exception as exc:
            print(f"Ollama highlight selection failed, using local fallback. Reason: {exc}")
            ai_candidates = []
    else:
        ai_candidates = []

    speech_candidates = keyword_highlight_selection(
        segments,
        max_reels=max_reels * 2 if highlight_mode == "hybrid" else max_reels,
        min_clip_seconds=min_clip_seconds,
        max_clip_seconds=max_clip_seconds,
        video_duration=video_duration,
    )

    if highlight_mode == "speech" or not video_path:
        return speech_candidates[:max_reels]

    if highlight_mode in {"action", "hybrid", "best", "skip_boring"}:
        print("Scanning video for action, movement, audio peaks, and boring sections...")
        action_candidates = action_highlight_selection(
            video_path,
            segments=segments,
            video_duration=video_duration,
            max_reels=max_reels * 2 if highlight_mode == "hybrid" else max_reels,
            min_clip_seconds=min_clip_seconds,
            max_clip_seconds=max_clip_seconds,
            sample_fps=action_sample_fps,
            include_audio=action_use_audio,
            include_speech=action_use_speech,
            boring_threshold=boring_threshold,
            output_report_path=action_report_path,
        )
        if highlight_mode == "action" or highlight_mode in {"best", "skip_boring"}:
            if action_candidates:
                return action_candidates[:max_reels]
            return speech_candidates[:max_reels]

        # Hybrid combines action clips with speech hooks. Action clips get a small boost
        # so the output prefers best parts instead of long boring dialogue.
        boosted_action: List[ClipPlan] = []
        for clip in action_candidates:
            boosted_action.append(
                ClipPlan(
                    start=clip.start,
                    end=clip.end,
                    title=clip.title,
                    reason=clip.reason,
                    score=float(clip.score) + 0.35,
                )
            )
        return _merge_clip_lists(
            [boosted_action, ai_candidates, speech_candidates],
            max_reels=max_reels,
            video_duration=video_duration,
            min_clip_seconds=min_clip_seconds,
            max_clip_seconds=max_clip_seconds,
        )

    return speech_candidates[:max_reels]
