from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

DEFAULT_CONFIG: Dict[str, Any] = {
    "input_dir": "input",
    "output_dir": "output",
    "history_dir": "history",
    "history_enabled": True,
    "history_copy_source": False,
    "whisper_model": "base",
    "whisper_device": "cpu",
    "whisper_compute_type": "int8",
    "language": None,
    "whisper_task": "translate",
    "whisper_beam_size": 5,
    "whisper_vad_filter": True,
    "whisper_initial_prompt": "",
    "caption_source": "auto",
    "prefer_sidecar_subtitles": True,
    "allow_non_english_subtitle_fallback": False,
    "max_reels": 5,
    "min_clip_seconds": 20,
    "max_clip_seconds": 60,
    "highlight_mode": "hybrid",
    "action_sample_fps": 2.0,
    "action_use_audio": True,
    "action_use_speech": True,
    "boring_threshold": 0.28,
    "use_ollama_ai": False,
    "ollama_model": "llama3.2",
    "ollama_url": "http://localhost:11434/api/generate",
    "export_preset": "tiktok",
    "export_width": 1080,
    "export_height": 1920,
    "vertical_width": 1080,
    "vertical_height": 1920,
    "crop_mode": "smart",
    "smart_crop": True,
    "smart_crop_faces": True,
    "smart_crop_people": True,
    "smart_crop_motion": True,
    "smart_crop_dynamic": True,
    "smart_crop_full_body_priority": True,
    "auto_fit_when_subject_will_be_cut": True,
    "crop_zoom": 1.0,
    "burn_captions": True,
    "caption_font": "Arial",
    "caption_font_size": 72,
    "caption_margin_bottom": 220,
    "face_aware_crop": False,
    "music_path": "",
    "music_volume": 0.12,
    "original_volume": 1.0,
    "logo_path": "",
    "logo_width": 160,
    "logo_position": "top-right",
    "keep_temp_files": False,
    "edited_output_dir": "output/edited_reels",
}


def load_config(path: str | Path = "config.json") -> Dict[str, Any]:
    config_path = Path(path)
    if not config_path.exists():
        save_config(DEFAULT_CONFIG, config_path)
        return dict(DEFAULT_CONFIG)

    with config_path.open("r", encoding="utf-8") as file:
        user_config = json.load(file)

    config = dict(DEFAULT_CONFIG)
    config.update(user_config)
    return config


def save_config(config: Dict[str, Any], path: str | Path = "config.json") -> None:
    config_path = Path(path)
    with config_path.open("w", encoding="utf-8") as file:
        json.dump(config, file, indent=2)
        file.write("\n")


def project_path(*parts: str) -> Path:
    return Path.cwd().joinpath(*parts)
