from __future__ import annotations

import argparse
from pathlib import Path

from reelforge.config import DEFAULT_CONFIG, load_config, save_config
from reelforge.crop_presets import EXPORT_PRESETS, parse_size, preset_table, resolve_export_size
from reelforge.history import find_output_sessions, format_session_line, list_sessions
from reelforge.manual_edit import edit_existing_reel
from reelforge.pipeline import process_video
from reelforge.url_sources import (
    create_youtube_helper_record,
    download_direct_video_url,
    is_youtube_url,
    save_direct_download_record,
    save_youtube_helper_record,
)
from reelforge.youtube_uploader import save_upload_results, upload_video_to_youtube


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ReelForge AI - free AI reels automation")
    parser.add_argument("--video", type=str, help="Path to the video you want to turn into reels.")
    parser.add_argument("--config", type=str, default="config.json", help="Path to config JSON file.")
    parser.add_argument("--init-config", action="store_true", help="Create a fresh config.json file and exit.")
    parser.add_argument("--list-presets", action="store_true", help="Show available video ratio/export presets and exit.")
    parser.add_argument("--history", action="store_true", help="Show previous ReelForge sessions and exit.")
    parser.add_argument("--history-limit", type=int, default=20, help="Number of history sessions to show.")
    parser.add_argument("--copy-source", action="store_true", help="Copy the original full video into the session folder so history remains viewable even if the input video is moved.")
    parser.add_argument("--max-reels", type=int, help="Maximum number of reels to export.")
    parser.add_argument("--min-seconds", type=int, help="Minimum seconds per reel.")
    parser.add_argument("--max-seconds", type=int, help="Maximum seconds per reel.")
    parser.add_argument("--ai", action="store_true", help="Use Ollama local AI to choose highlights.")
    parser.add_argument(
        "--highlight-mode",
        choices=["hybrid", "action", "speech", "ai"],
        help="Choose how reels are selected: hybrid=action+speech, action=movement/audio peaks, speech=spoken hooks, ai=Ollama.",
    )
    parser.add_argument("--action-reels", action="store_true", help="Create reels from action/best parts and skip boring low-motion sections.")
    parser.add_argument("--skip-boring", action="store_true", help="Alias for --action-reels.")
    parser.add_argument("--action-sample-fps", type=float, help="How often to sample video motion for action detection. 2.0 is a good default.")
    parser.add_argument("--boring-threshold", type=float, help="Boring/action cutoff from 0.10 to 0.60. Higher means stricter action selection.")
    parser.add_argument("--no-action-audio", action="store_true", help="Disable audio peak scoring for action/best-part selection.")
    parser.add_argument("--no-action-speech", action="store_true", help="Disable speech activity scoring for action/best-part selection.")
    parser.add_argument("--face", action="store_true", help="Legacy option: use simple face-aware crop.")
    parser.add_argument("--no-captions", action="store_true", help="Do not burn captions into the reels.")
    parser.add_argument(
        "--caption-source",
        choices=["auto", "existing_english", "create"],
        help="Caption source: auto=use existing English subtitles first, otherwise create; existing_english=only use embedded/sidecar English subtitles; create=always use Whisper.",
    )
    parser.add_argument(
        "--caption-task",
        choices=["translate", "transcribe"],
        help="Whisper caption mode when captions must be created. Use 'translate' for English captions, or 'transcribe' for original-language captions.",
    )
    parser.add_argument(
        "--source-language",
        type=str,
        help="Optional spoken language code such as en, es, fr, hi, zh. Leave blank for auto-detect. For Chinese videos, try --source-language zh.",
    )
    parser.add_argument("--whisper-model", type=str, help="Whisper model for generated captions. Try small or medium for better Chinese-to-English captions.")
    parser.add_argument("--whisper-beam-size", type=int, help="Whisper beam size for generated captions. Higher can improve accuracy but is slower.")
    parser.add_argument("--no-sidecar-subtitles", action="store_true", help="Do not check same-folder .srt/.ass/.vtt subtitle files before using embedded subtitles or Whisper.")
    parser.add_argument(
        "--preset",
        type=str,
        choices=sorted(EXPORT_PRESETS.keys()),
        help="Output ratio/platform preset. Example: tiktok, youtube_shorts, instagram_reels, facebook_reels, instagram_square, youtube_landscape, custom.",
    )
    parser.add_argument(
        "--platform",
        type=str,
        choices=sorted(EXPORT_PRESETS.keys()),
        help="Same as --preset. Use this when thinking by platform.",
    )
    parser.add_argument(
        "--size",
        type=str,
        help="Custom output size such as 1080x1920, 1080x1080, 1080x1350, or 1920x1080. This automatically uses preset=custom.",
    )
    parser.add_argument(
        "--crop-mode",
        choices=["smart", "face", "center"],
        help="Crop method: smart keeps people/faces/motion in frame; face follows faces only; center uses center crop.",
    )
    parser.add_argument("--smart-crop", action="store_true", help="Use smart people/face/motion crop.")
    parser.add_argument("--no-smart-crop", action="store_true", help="Disable smart crop and use center crop unless --crop-mode is set.")
    parser.add_argument("--no-motion", action="store_true", help="Disable motion detection inside smart crop.")
    parser.add_argument("--no-body", action="store_true", help="Disable full-body/person detection inside smart crop.")
    parser.add_argument("--no-face-detect", action="store_true", help="Disable face detection inside smart crop.")
    parser.add_argument("--music", type=str, help="Optional background music file path.")
    parser.add_argument("--logo", type=str, help="Optional logo/watermark image path.")

    # URL source helpers and YouTube upload.
    parser.add_argument("--source-url", type=str, help="Download a direct video file URL (.mp4/.mov/.mkv/.webm/.m4v/.avi/.ts) and create reels from it. YouTube URLs are not downloaded here.")
    parser.add_argument("--url-max-mb", type=int, default=1024, help="Maximum size for direct video URL downloads, in MB. Default: 1024.")
    parser.add_argument("--youtube-helper-url", type=str, help="Create a YouTube metadata/timestamp helper record. This does not download YouTube video.")
    parser.add_argument("--youtube-helper-transcript", type=str, default="", help="Optional pasted transcript text for the YouTube helper record.")
    parser.add_argument("--youtube-helper-notes", type=str, default="", help="Optional timestamp notes for the YouTube helper record.")
    parser.add_argument("--youtube-link", type=str, help="Deprecated alias for --youtube-helper-url when no --video is supplied, or source metadata when used with --video.")
    parser.add_argument("--upload-youtube", action="store_true", help="After exporting reels, upload them to your connected YouTube channel using the official YouTube Data API.")
    parser.add_argument("--youtube-client-secrets", type=str, default="client_secrets.json", help="Google OAuth client secrets JSON file for YouTube upload.")
    parser.add_argument("--youtube-token-file", type=str, default="youtube_token.json", help="Saved OAuth token file for YouTube upload.")
    parser.add_argument("--youtube-title", type=str, default="", help="Base YouTube title. Reel number is added when uploading multiple reels.")
    parser.add_argument("--youtube-description", type=str, default="", help="YouTube description for uploaded reels.")
    parser.add_argument("--youtube-tags", type=str, default="", help="Comma-separated YouTube tags.")
    parser.add_argument("--youtube-privacy", choices=["private", "unlisted", "public"], default="private", help="YouTube privacy status for uploads. Default is private for safety.")
    parser.add_argument("--youtube-category", type=str, default="22", help="YouTube category ID. 22 = People & Blogs.")
    parser.add_argument("--made-for-kids", action="store_true", help="Mark uploaded YouTube reels as made for kids.")

    # Edit an already-created reel without rerunning the full AI pipeline.
    parser.add_argument("--edit-reel", type=str, help="Path to an existing reel/video you want to edit manually.")
    parser.add_argument("--edit-output", type=str, help="Optional output filename for the edited reel.")
    parser.add_argument("--trim-start", type=float, default=0.0, help="Start cut time inside the existing reel, in seconds.")
    parser.add_argument("--trim-end", type=float, help="End cut time inside the existing reel, in seconds.")
    parser.add_argument("--manual-focus-x", type=float, default=0.5, help="Manual crop focus left/right: 0=left, 0.5=center, 1=right.")
    parser.add_argument("--manual-focus-y", type=float, default=0.5, help="Manual crop focus up/down: 0=top, 0.5=center, 1=bottom.")
    parser.add_argument("--zoom", type=float, default=1.0, help="Manual crop zoom. 1.0=no extra zoom, 1.2=zoom in.")
    parser.add_argument("--framing-mode", choices=["manual_crop", "center", "fit_blur"], default="manual_crop", help="Manual edit framing: crop, center crop, or full-frame blurred-background fit.")
    parser.add_argument("--overlay", type=str, help="Image overlay/logo/watermark path for manual editing.")
    parser.add_argument("--overlay-position", choices=["top-right", "top-left", "bottom-right", "bottom-left", "center"], default="top-right")
    parser.add_argument("--overlay-width", type=int, default=180)
    parser.add_argument("--text", type=str, default="", help="Text overlay to add to the edited reel.")
    parser.add_argument("--text-position", choices=["top", "center", "bottom", "top-left", "top-right", "bottom-left", "bottom-right"], default="bottom")
    parser.add_argument("--text-size", type=int, default=64)
    parser.add_argument("--speed", type=float, default=1.0, help="Speed change for manual edit, 0.5 to 2.0.")
    parser.add_argument("--fade-in", type=float, default=0.0)
    parser.add_argument("--fade-out", type=float, default=0.0)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.list_presets:
        print(preset_table())
        return

    if args.init_config:
        save_config(DEFAULT_CONFIG, args.config)
        print(f"Created {args.config}")
        return

    config = load_config(args.config)

    if args.history:
        sessions = list_sessions(config, limit=args.history_limit)
        if not sessions:
            sessions = find_output_sessions(config.get("output_dir", "output"))[: args.history_limit]
        if not sessions:
            print("No sessions found yet. Create reels first, then run --history again.")
            return
        print("ReelForge AI History")
        print("-" * 80)
        for session in sessions:
            print(format_session_line(session))
        print("-" * 80)
        print("Tip: run the dashboard with: streamlit run streamlit_app.py")
        return

    preset = args.preset or args.platform
    if preset:
        config["export_preset"] = preset
    if args.size:
        width, height = parse_size(args.size)
        config["export_preset"] = "custom"
        config["export_width"] = width
        config["export_height"] = height
        config["vertical_width"] = width
        config["vertical_height"] = height

    if args.edit_reel:
        width, height, _ = resolve_export_size(config)
        edited = edit_existing_reel(
            args.edit_reel,
            output_dir=config.get("edited_output_dir", "output/edited_reels"),
            output_name=args.edit_output,
            width=width,
            height=height,
            trim_start=args.trim_start,
            trim_end=args.trim_end,
            framing_mode=args.framing_mode,
            focus_x=args.manual_focus_x,
            focus_y=args.manual_focus_y,
            zoom=args.zoom,
            music_path=args.music or "",
            music_volume=float(config.get("music_volume", 0.12)),
            original_volume=float(config.get("original_volume", 1.0)),
            overlay_path=args.overlay or args.logo or "",
            overlay_width=args.overlay_width,
            overlay_position=args.overlay_position,
            text_overlay=args.text,
            text_position=args.text_position,
            text_size=args.text_size,
            speed=args.speed,
            fade_in=args.fade_in,
            fade_out=args.fade_out,
        )
        print(f"Edited reel saved: {edited}")
        return

    # Source helpers. A direct video URL is downloaded into input/downloaded_sources, then treated like any local input file.
    if args.source_url:
        if is_youtube_url(args.source_url):
            parser.error("--source-url is for direct video files only. Use --youtube-helper-url for YouTube metadata/timestamp helper records.")
        print("Downloading direct video URL into input/downloaded_sources...")
        download = download_direct_video_url(
            args.source_url,
            output_dir=Path(config.get("input_dir", "input")) / "downloaded_sources",
            max_mb=int(args.url_max_mb),
        )
        record_path = save_direct_download_record(download)
        args.video = download.path
        print(f"Downloaded source: {download.path}")
        print(f"Download record saved: {record_path}")

    helper_url = args.youtube_helper_url or (args.youtube_link if args.youtube_link and not args.video else "")
    if helper_url and not args.video and not args.source_url:
        record = create_youtube_helper_record(
            helper_url,
            transcript_text=args.youtube_helper_transcript,
            timestamp_notes=args.youtube_helper_notes,
        )
        record_path = save_youtube_helper_record(record)
        print("YouTube helper record saved.")
        print(f"- Title: {record.title}")
        print(f"- Channel/author: {record.author_name or 'Unknown'}")
        print(f"- File: {record_path}")
        print("This helper stores metadata/notes only. To render reels, use --video with a local file or --source-url with a direct video file URL.")
        return

    if not args.video:
        parser.error("Please provide --video input/my_video.mp4, --source-url https://.../video.mp4, --youtube-helper-url, or --edit-reel output/reel.mp4")

    if args.max_reels is not None:
        config["max_reels"] = args.max_reels
    if args.min_seconds is not None:
        config["min_clip_seconds"] = args.min_seconds
    if args.max_seconds is not None:
        config["max_clip_seconds"] = args.max_seconds
    if args.ai:
        config["use_ollama_ai"] = True
        config["highlight_mode"] = "ai"
    if args.highlight_mode:
        config["highlight_mode"] = args.highlight_mode
    if args.action_reels or args.skip_boring:
        config["highlight_mode"] = "action"
    if args.action_sample_fps is not None:
        config["action_sample_fps"] = max(0.2, float(args.action_sample_fps))
    if args.boring_threshold is not None:
        config["boring_threshold"] = max(0.05, min(0.95, float(args.boring_threshold)))
    if args.no_action_audio:
        config["action_use_audio"] = False
    if args.no_action_speech:
        config["action_use_speech"] = False
    if args.face:
        config["crop_mode"] = "face"
        config["face_aware_crop"] = True
    if args.no_captions:
        config["burn_captions"] = False
    if args.caption_source:
        config["caption_source"] = args.caption_source
    if args.caption_task:
        config["whisper_task"] = args.caption_task
    if args.source_language:
        config["language"] = args.source_language
    if args.whisper_model:
        config["whisper_model"] = args.whisper_model
    if args.whisper_beam_size is not None:
        config["whisper_beam_size"] = max(1, int(args.whisper_beam_size))
    if args.no_sidecar_subtitles:
        config["prefer_sidecar_subtitles"] = False


    if args.crop_mode:
        config["crop_mode"] = args.crop_mode
        config["smart_crop"] = args.crop_mode == "smart"
    if args.smart_crop:
        config["crop_mode"] = "smart"
        config["smart_crop"] = True
    if args.no_smart_crop:
        config["crop_mode"] = "center"
        config["smart_crop"] = False
    if args.no_motion:
        config["smart_crop_motion"] = False
    if args.no_body:
        config["smart_crop_people"] = False
    if args.no_face_detect:
        config["smart_crop_faces"] = False

    if args.music:
        config["music_path"] = args.music
    if args.logo:
        config["logo_path"] = args.logo
    if args.copy_source:
        config["history_copy_source"] = True

    source_metadata_url = args.youtube_helper_url or args.youtube_link
    if source_metadata_url:
        record = create_youtube_helper_record(
            source_metadata_url,
            transcript_text=args.youtube_helper_transcript,
            timestamp_notes=args.youtube_helper_notes,
        )
        record_path = save_youtube_helper_record(record)
        config["youtube_helper_url"] = source_metadata_url
        config["youtube_helper_video_id"] = record.video_id
        config["youtube_helper_record"] = str(record_path)
        print(f"YouTube helper metadata saved: {record_path}")

    exported = process_video(Path(args.video), config)
    print("\nFinished.")
    for path in exported:
        print(f"- {path}")

    if args.upload_youtube and exported:
        print("\nUploading exported reels to YouTube...")
        tags = [tag.strip() for tag in args.youtube_tags.split(",") if tag.strip()]
        results = []
        for index, path in enumerate(exported, start=1):
            base_title = args.youtube_title or Path(path).stem
            title = base_title if len(exported) == 1 else f"{base_title} #{index}"
            result = upload_video_to_youtube(
                path,
                title=title,
                description=args.youtube_description,
                tags=tags,
                privacy_status=args.youtube_privacy,
                category_id=args.youtube_category,
                made_for_kids=args.made_for_kids,
                client_secrets_file=args.youtube_client_secrets,
                token_file=args.youtube_token_file,
            )
            results.append(result)
            print(f"Uploaded: {result.watch_url}")
        results_path = save_upload_results(results, Path(config.get("output_dir", "output")) / "youtube_uploads" / "last_uploads.json")
        print(f"Upload report saved: {results_path}")


if __name__ == "__main__":
    main()
