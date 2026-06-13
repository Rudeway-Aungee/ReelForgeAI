from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class ExportPreset:
    key: str
    label: str
    width: int
    height: int
    description: str

    @property
    def ratio_label(self) -> str:
        from math import gcd
        divisor = gcd(self.width, self.height)
        return f"{self.width // divisor}:{self.height // divisor}"


EXPORT_PRESETS: Dict[str, ExportPreset] = {
    "tiktok": ExportPreset("tiktok", "TikTok / Vertical", 1080, 1920, "9:16 vertical short video"),
    "youtube_shorts": ExportPreset("youtube_shorts", "YouTube Shorts", 1080, 1920, "9:16 vertical short video"),
    "instagram_reels": ExportPreset("instagram_reels", "Instagram Reels", 1080, 1920, "9:16 vertical reel"),
    "facebook_reels": ExportPreset("facebook_reels", "Facebook Reels", 1080, 1920, "9:16 vertical reel"),
    "stories": ExportPreset("stories", "Stories: Instagram/Facebook/WhatsApp", 1080, 1920, "9:16 full-screen story"),
    "instagram_feed_portrait": ExportPreset("instagram_feed_portrait", "Instagram Feed Portrait", 1080, 1350, "4:5 portrait feed post"),
    "instagram_square": ExportPreset("instagram_square", "Instagram/Facebook Square", 1080, 1080, "1:1 square post"),
    "youtube_landscape": ExportPreset("youtube_landscape", "YouTube Landscape", 1920, 1080, "16:9 standard YouTube video"),
    "facebook_landscape": ExportPreset("facebook_landscape", "Facebook Landscape", 1280, 720, "16:9 social landscape video"),
    "x_landscape": ExportPreset("x_landscape", "X/Twitter Landscape", 1280, 720, "16:9 social landscape video"),
    "custom": ExportPreset("custom", "Custom Size", 1080, 1920, "Use export_width and export_height from config or CLI"),
}


PRESET_ALIASES = {
    "yt": "youtube_shorts",
    "youtube": "youtube_shorts",
    "shorts": "youtube_shorts",
    "ig": "instagram_reels",
    "instagram": "instagram_reels",
    "reels": "instagram_reels",
    "fb": "facebook_reels",
    "facebook": "facebook_reels",
    "square": "instagram_square",
    "portrait": "instagram_feed_portrait",
    "landscape": "youtube_landscape",
}


def normalize_preset_name(value: str | None) -> str:
    key = (value or "tiktok").strip().lower().replace("-", "_").replace(" ", "_")
    return PRESET_ALIASES.get(key, key)


def parse_size(value: str) -> Tuple[int, int]:
    cleaned = value.lower().replace(" ", "")
    if "x" not in cleaned:
        raise ValueError("Size must look like 1080x1920, 1080x1080, or 1920x1080.")
    width_text, height_text = cleaned.split("x", 1)
    width = int(width_text)
    height = int(height_text)
    if width < 240 or height < 240:
        raise ValueError("Width and height should both be at least 240 pixels.")
    return width, height


def resolve_export_size(config: Dict[str, Any]) -> Tuple[int, int, str]:
    """Return export width, height, and preset key.

    New configs use export_preset/export_width/export_height.
    Older configs used vertical_width/vertical_height, so those remain supported.
    """
    preset_key = normalize_preset_name(str(config.get("export_preset", "tiktok")))

    if preset_key == "custom":
        width = int(config.get("export_width") or config.get("vertical_width") or 1080)
        height = int(config.get("export_height") or config.get("vertical_height") or 1920)
        return width, height, preset_key

    preset = EXPORT_PRESETS.get(preset_key, EXPORT_PRESETS["tiktok"])
    return preset.width, preset.height, preset.key


def preset_table() -> str:
    lines = ["Available export presets:"]
    for key, preset in EXPORT_PRESETS.items():
        lines.append(f"- {key}: {preset.label} | {preset.width}x{preset.height} | {preset.ratio_label} | {preset.description}")
    return "\n".join(lines)
