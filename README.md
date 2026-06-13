# ReelForge AI

Free/local AI reels automation for turning long videos into TikTok, YouTube Shorts, Instagram Reels, Facebook Reels, Stories, square posts, landscape videos, and custom sizes.

## Main features

- Auto-detect spoken language and create English captions with Whisper translation.
- Automatically select highlight clips from a long video.
- Optional Ollama AI highlight selection.
- Manual output ratio/platform selection.
- Full-body smart framing:
  - detects people/full bodies,
  - uses face-based body estimates,
  - detects moving people and moving objects,
  - follows movement across the reel using dynamic crop keyframes,
  - automatically uses blurred full-frame fit when a crop would cut off the body/object.
- Session history:
  - source full video,
  - created reels,
  - clip times from the full video,
  - crop analysis.
- Manual reel editor after cutting:
  - trim/cut reels,
  - change platform ratio,
  - manual crop focus X/Y,
  - zoom,
  - full-frame blurred background fit,
  - add background music,
  - control original/music volume,
  - add image overlay/logo/watermark,
  - add text overlay,
  - speed change,
  - fade in/out.

## Install

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Install FFmpeg, then close and reopen the terminal:

```bash
winget install Gyan.FFmpeg
```

Check:

```bash
ffmpeg -version
ffprobe -version
```

## Run dashboard

```bash
streamlit run streamlit_app.py
```

Dashboard tabs:

1. **Create Reels** - upload or select a full video and create reels.
2. **Edit Reels** - edit created reels manually.
3. **History** - view sessions, full source video, and reels from that video.

## Create reels from command line

```bash
python run_cli.py --video "input/my_video.mp4" --preset tiktok
```

YouTube Shorts:

```bash
python run_cli.py --video "input/my_video.mp4" --preset youtube_shorts
```

Instagram square:

```bash
python run_cli.py --video "input/my_video.mp4" --preset instagram_square
```

Custom size:

```bash
python run_cli.py --video "input/my_video.mp4" --size 1080x1350
```

## Smart full-body framing

Smart crop is on by default:

```bash
python run_cli.py --video "input/my_video.mp4" --crop-mode smart
```

Disable motion detection:

```bash
python run_cli.py --video "input/my_video.mp4" --no-motion
```

Disable body detection:

```bash
python run_cli.py --video "input/my_video.mp4" --no-body
```

The old manual setting **Smart crop samples per clip** has been removed. ReelForge now chooses the number of samples automatically based on the clip duration.

## English translated captions

Default config:

```json
"whisper_task": "translate",
"language": null
```

This means ReelForge auto-detects the spoken language and creates English captions.

Original-language captions:

```bash
python run_cli.py --video "input/my_video.mp4" --caption-task transcribe
```

## Edit a reel from command line

Trim, reframe, add text:

```bash
python run_cli.py --edit-reel "output/session/reel_01.mp4" --trim-start 2 --trim-end 25 --preset tiktok --manual-focus-x 0.55 --manual-focus-y 0.45 --zoom 1.2 --text "Follow for more"
```

Use full-frame blurred background fit to avoid cutting off the full body:

```bash
python run_cli.py --edit-reel "output/session/reel_01.mp4" --framing-mode fit_blur --preset tiktok
```

Add music and overlay:

```bash
python run_cli.py --edit-reel "output/session/reel_01.mp4" --music "assets/music/music.mp3" --overlay "assets/logos/logo.png" --overlay-position top-right
```

## View history

```bash
python run_cli.py --history
```

For history to keep its own copy of the source full video:

```bash
python run_cli.py --video "input/my_video.mp4" --copy-source
```

## CapCut-style editing UI

The dashboard editor has been redesigned into a CapCut-style workspace:

- left **Media Bin** for importing reels and selecting history clips,
- center **Preview Canvas** for video playback,
- right **Inspector** with Cut, Frame, Audio, Overlay, Text, and Effects tools,
- bottom **Timeline** showing trim start/end and selected clip duration.

This is a local Streamlit-based editor layout, not an exact CapCut clone. It keeps the ReelForge processing features while making the workflow feel closer to a modern timeline editor.

## Live preview while editing

The **Edit Reels** tab now includes a live preview panel. When **Live preview while editing** is turned on, ReelForge automatically renders a short preview clip whenever you change the editor settings, including:

- trim start/end,
- preview playhead,
- ratio/platform,
- manual frame movement,
- zoom,
- full-frame blur fit,
- background music,
- original/music volume,
- overlay/logo,
- text overlay,
- speed,
- fade in/out.

Live preview clips are cached inside:

```text
output/live_previews/
```

Use **Fast 360p** for the quickest updates, **Balanced 720p** for clearer previews, or **Final size** when you want to check the exact export size before final rendering.

Note: this is a Streamlit + FFmpeg proxy preview. It updates automatically after each control change, but it is not frame-perfect real-time dragging like a native desktop editor. For very large videos, use Fast 360p.

## Action / Best-Part Reels: Skip Boring Parts

ReelForge now has a best-part selector that can scan the full video for action and exciting moments before cutting reels.

It checks:

- visual movement between frames
- moving people/objects/camera movement
- audio peaks such as loud music, shouting, impact, applause, or excitement
- active speech density and speech hooks
- boring low-motion/quiet sections, which are skipped

### Recommended command

```bash
python run_cli.py --video "input/my_video.mp4" --preset tiktok --highlight-mode hybrid
```

### Action-only reels

```bash
python run_cli.py --video "input/my_video.mp4" --preset tiktok --action-reels
```

### Skip boring parts more strictly

```bash
python run_cli.py --video "input/my_video.mp4" --preset tiktok --action-reels --boring-threshold 0.38
```

### More detailed action scanning

```bash
python run_cli.py --video "input/my_video.mp4" --preset tiktok --action-reels --action-sample-fps 3
```

Higher `--action-sample-fps` can detect action more accurately, but it is slower.

### Selection modes

| Mode | Use it for |
|---|---|
| `hybrid` | Best default: action + speech hooks |
| `action` | Action scenes, sports, dancing, fights, moving objects, vehicles |
| `speech` | Podcasts, tutorials, interviews, talking videos |
| `ai` | Ollama transcript-based highlight selection |

After processing, each session folder saves:

```text
action_analysis.json
clip_plan.json
transcript.json
```

`action_analysis.json` shows how ReelForge scored the timeline and why each action reel was selected.

## Existing English subtitles/captions first

ReelForge can now use subtitles that already exist in the source video before creating new captions.

Default behaviour:

```text
auto caption source:
1. Look for same-folder English subtitle sidecar files:
   video.en.srt, video.eng.srt, video.english.srt, video.srt, .ass, or .vtt
2. Look for embedded/selectable English subtitle streams inside the video
3. If none are found, create English captions with Whisper
```

This avoids creating duplicate or off-track captions when the video already has proper English subtitles.

CLI examples:

```bash
python run_cli.py --video "input/my_video.mp4" --caption-source auto
```

Use existing English subtitles only:

```bash
python run_cli.py --video "input/my_video.mp4" --caption-source existing_english
```

Always ignore existing subtitles and generate new English captions:

```bash
python run_cli.py --video "input/my_video.mp4" --caption-source create --caption-task translate
```

For Chinese videos where generated English captions are off-track, use a stronger model and force Chinese as the source language:

```bash
python run_cli.py --video "input/my_chinese_video.mp4" --caption-source create --caption-task translate --source-language zh --whisper-model small --whisper-beam-size 8
```

For better quality, use `--whisper-model medium` if your computer can handle it.

Important: ReelForge detects text-based/selectable subtitle tracks and sidecar subtitle files. Hard-burned subtitles are already part of the picture and cannot be reliably extracted without OCR.


## YouTube Source + Channel Upload

ReelForge AI now includes a safe YouTube workflow:

- Attach a YouTube link as source metadata for videos you own, have licensed, or have permission to edit/reupload.
- Create reels from the authorized local source file in `input/`.
- Upload exported reels/Shorts to your connected YouTube channel using the official YouTube Data API.

Important: this is not a YouTube downloader and does not bypass YouTube restrictions. Do not use it to repost third-party streamer videos unless you have permission or a license that allows your intended use.

Dashboard:

```bash
streamlit run streamlit_app.py
```

Then open the `YouTube` tab.

CLI example:

```bash
python run_cli.py --youtube-link "https://www.youtube.com/watch?v=VIDEO_ID" --confirm-rights --video "input/authorized_source.mp4" --preset youtube_shorts
```

Upload example:

```bash
python run_cli.py --video "input/my_video.mp4" --preset youtube_shorts --upload-youtube --youtube-title "My Short" --youtube-privacy private
```

For full setup steps, read `docs/YOUTUBE_SETUP.md`.


## Source Options Update

The **Create Reels** tab now supports three source modes:

```text
1. Upload/local file
2. Direct video URL
3. YouTube metadata/timestamp helper
```

### Direct video URL

Use this for real video file links such as:

```text
https://example.com/video.mp4
https://example.com/video.mov
https://example.com/video.mkv
https://example.com/video.webm
https://example.com/video.ts
```

Dashboard flow:

```text
Create Reels → Direct video URL → paste link → Download direct URL into input/ → Create Reels
```

CLI example:

```bash
python run_cli.py --source-url "https://example.com/my-video.mp4" --preset youtube_shorts --highlight-mode hybrid
```

The downloaded file is saved in:

```text
input/downloaded_sources/
```

### YouTube metadata/timestamp helper

Use this for YouTube links when you want ReelForge to save the title/channel metadata, pasted transcript, and timestamp notes. This helper does not download YouTube video.

Dashboard flow:

```text
Create Reels → YouTube metadata/timestamp helper → paste YouTube link → optional transcript/notes → Create helper record
```

CLI example:

```bash
python run_cli.py --youtube-helper-url "https://www.youtube.com/watch?v=VIDEO_ID" --youtube-helper-notes "00:12 best action part"
```

Helper records are saved in:

```text
output/youtube_helpers/
```
#   R e e l F o r g e A I  
 