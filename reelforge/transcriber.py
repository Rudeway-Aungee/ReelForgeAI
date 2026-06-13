from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .models import TranscriptSegment


def transcribe_video(
    video_path: str | Path,
    *,
    model_name: str = "base",
    device: str = "cpu",
    compute_type: str = "int8",
    language: Optional[str] = None,
    task: str = "translate",
    beam_size: int = 5,
    vad_filter: bool = True,
    initial_prompt: str = "",
) -> List[TranscriptSegment]:
    """Transcribe or translate a video with faster-whisper.

    task="translate" means:
        - Whisper auto-detects the spoken language when language=None.
        - The returned text is translated to English.
        - Captions generated from these segments become English captions.

    task="transcribe" means:
        - Keep the captions in the original spoken language.

    Tip for Chinese videos:
        If auto-detection gives off-track captions, use language="zh" and a larger
        model such as small or medium. This usually improves translation quality.
    """
    task = (task or "translate").strip().lower()
    if task not in {"translate", "transcribe"}:
        raise ValueError("task must be either 'translate' or 'transcribe'")

    if isinstance(language, str):
        language = language.strip() or None
        if language and language.lower() in {"auto", "detect", "auto-detect", "autodetect"}:
            language = None

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed. Run: pip install -r requirements.txt"
        ) from exc

    print(f"Loading Whisper model: {model_name} ({device}, {compute_type})")
    model = WhisperModel(model_name, device=device, compute_type=compute_type)

    mode_label = "Translating captions to English" if task == "translate" else "Transcribing original language"
    source_label = "auto-detect" if language is None else language
    print(f"{mode_label}: {video_path}")
    print(f"Source language: {source_label}")

    transcribe_kwargs = {
        "language": language,
        "task": task,
        "beam_size": max(1, int(beam_size or 5)),
        "vad_filter": bool(vad_filter),
        "word_timestamps": False,
    }
    if initial_prompt.strip():
        transcribe_kwargs["initial_prompt"] = initial_prompt.strip()

    segments, info = model.transcribe(str(video_path), **transcribe_kwargs)

    detected_language = getattr(info, "language", None)
    language_probability = getattr(info, "language_probability", None)
    if detected_language:
        if language_probability is not None:
            print(f"Detected language: {detected_language} ({language_probability:.2%})")
        else:
            print(f"Detected language: {detected_language}")
    if task == "translate":
        print("Caption output language: English")

    transcript: List[TranscriptSegment] = []
    for segment in segments:
        text = (segment.text or "").strip()
        if not text:
            continue
        transcript.append(
            TranscriptSegment(
                start=float(segment.start),
                end=float(segment.end),
                text=text,
            )
        )

    print(f"Transcript segments: {len(transcript)}")
    return transcript
