# ReelForge AI Version Guide

## Version 1
Auto-cut clips from a long video.

## Version 2
Export reels in vertical 9:16 format.

## Version 3
Generate captions from Whisper transcription.

## Version 4
Optional local AI highlight selection using Ollama.

## Version 5
Smart crop/framing.

Current upgrade:

- dynamic full-body follow crop,
- full-body/person detection,
- face-to-body estimate detection,
- moving object/person detection,
- automatic crop sample count,
- automatic blurred full-frame fit when the body/object would be cut off.

## Version 6
Music, logo/watermark, captions, and export styling.

## Version 7
Streamlit dashboard.

Current upgrade:

- Create Reels tab,
- Edit Reels tab,
- History tab,
- manual trim/cut,
- manual crop/framing,
- platform ratio selection,
- music/overlay/text editing,
- speed and fade controls.

## Removed

The manual **Smart crop samples per clip** setting was removed. ReelForge now chooses smart crop sample count automatically based on clip duration.

## Action / Best-Part Selection Update

Added `highlight_mode` with four modes:

- `hybrid` — combines action/motion/audio/speech scoring with spoken hooks.
- `action` — selects movement-heavy and loud/active moments and skips boring sections.
- `speech` — original transcript hook selection.
- `ai` — local Ollama transcript highlight selection.

New config options:

```json
{
  "highlight_mode": "hybrid",
  "action_sample_fps": 2.0,
  "action_use_audio": true,
  "action_use_speech": true,
  "boring_threshold": 0.28
}
```

New CLI examples:

```bash
python run_cli.py --video "input/my_video.mp4" --action-reels
python run_cli.py --video "input/my_video.mp4" --highlight-mode hybrid
python run_cli.py --video "input/my_video.mp4" --action-reels --boring-threshold 0.38
```

## Caption source update

Added caption source policy:

- `auto`: use existing English subtitles first, otherwise create English captions with Whisper.
- `existing_english`: only use text-based embedded/sidecar English subtitles.
- `create`: always create captions with Whisper.

Added detection for:

- Same-folder subtitle files: `.srt`, `.ass`, `.vtt`
- Embedded/selectable English subtitle streams: SubRip, ASS/SSA, WebVTT, mov_text, text subtitles

Added better generated-caption controls:

- `--source-language zh` for Chinese videos
- `--whisper-model small` or `medium` for better Chinese-to-English translation
- `--whisper-beam-size` for accuracy/speed control


## Source Options: Direct URL + YouTube Helper

New source modes added to the Create Reels tab:

- Upload/local file
- Direct video URL, for file links ending in .mp4, .mov, .mkv, .webm, .m4v, .avi, or .ts
- YouTube metadata/timestamp helper, for saving a YouTube link, pasted transcript, and timestamp notes without downloading video

CLI examples:

```bash
python run_cli.py --source-url "https://example.com/video.mp4" --preset tiktok
python run_cli.py --youtube-helper-url "https://www.youtube.com/watch?v=VIDEO_ID" --youtube-helper-notes "00:30 best moment"
```
