from __future__ import annotations

import json
import re
from typing import Any, Dict, List

import requests

from .models import ClipPlan


def _extract_json_object(text: str) -> Dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("Ollama did not return JSON.")
    return json.loads(match.group(0))


def ask_ollama_for_highlights(
    transcript_text: str,
    *,
    model: str,
    url: str,
    max_reels: int,
    min_clip_seconds: int,
    max_clip_seconds: int,
) -> List[ClipPlan]:
    prompt = f"""
You are an expert short-form video editor.

Task:
From the transcript below, choose the best {max_reels} moments for TikTok/Reels/Shorts.
Prefer moments with a strong hook, useful lesson, surprising statement, emotional moment, funny moment, or clear question-and-answer.

Rules:
- Each clip must be between {min_clip_seconds} and {max_clip_seconds} seconds.
- Return only valid JSON.
- Use this JSON shape:
{{
  "clips": [
    {{"start": 12.5, "end": 52.5, "title": "Short title", "reason": "Why this is a strong reel", "score": 8.5}}
  ]
}}

Transcript:
{transcript_text[:12000]}
""".strip()

    response = requests.post(
        url,
        json={
            "model": model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
        },
        timeout=120,
    )
    response.raise_for_status()
    payload = response.json()
    raw_response = payload.get("response", "")
    data = _extract_json_object(raw_response)

    clips: List[ClipPlan] = []
    for item in data.get("clips", []):
        try:
            start = float(item["start"])
            end = float(item["end"])
            if end <= start:
                continue
            clips.append(
                ClipPlan(
                    start=start,
                    end=end,
                    title=str(item.get("title", "AI selected clip")),
                    reason=str(item.get("reason", "Selected by local AI.")),
                    score=float(item.get("score", 0.0)),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue

    return clips
