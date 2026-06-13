from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from .crop_presets import EXPORT_PRESETS, resolve_export_size
from .editor import render_clip
from .face_tracker import average_face_center_x
from .ffmpeg_utils import check_ffmpeg, get_video_info, repair_ts_to_mp4
from .highlight_selector import select_highlights
from .history import create_session_record, register_session
from .smart_crop import analyze_smart_crop
from .subtitle_sources import resolve_caption_segments
from .transcriber import transcribe_video
from .utils import clean_filename, ensure_dir, write_json


def process_video(video_path: str | Path, config: Dict[str, Any]) -> List[Path]:
    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video not found: {video_path}")

    check_ffmpeg()
    output_root = ensure_dir(config.get("output_dir", "output"))
    job_name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{clean_filename(video_path.stem)}"
    job_dir = ensure_dir(output_root / job_name)

    width, height, preset_key = resolve_export_size(config)
    preset = EXPORT_PRESETS.get(preset_key)
    preset_label = preset.label if preset else "Custom"
    print(f"Output job folder: {job_dir}")
    print(f"Export format: {preset_label} ({width}x{height})")

    source_video_path = video_path
    processing_video_path = video_path
    if video_path.suffix.lower() == ".ts" and bool(config.get("auto_repair_ts", True)):
        repaired_dir = ensure_dir(job_dir / "working_source")
        repaired_path = repaired_dir / f"{clean_filename(video_path.stem)}_clean.mp4"
        print("Detected .ts source. Creating a clean MP4 working copy to avoid H.264 reference/timestamp errors...")
        processing_video_path = repair_ts_to_mp4(video_path, repaired_path)
        print(f"Clean working video: {processing_video_path}")

    info = get_video_info(processing_video_path)
    video_duration = float(info.get("duration") or 0.0)
    if video_duration <= 0:
        raise RuntimeError("Could not detect video duration.")

    caption_detection_path = source_video_path if source_video_path.exists() else processing_video_path
    caption_result = resolve_caption_segments(caption_detection_path, job_dir, config)
    if caption_result.segments:
        segments = caption_result.segments
        print(f"Caption source: {caption_result.source} ({len(segments)} segments)")
        print("Using existing English subtitle/caption text for reel captions.")
    elif str(config.get("caption_source", "auto")).lower().strip() == "existing_english":
        print("Caption source: existing English subtitle requested, but none was found. Captions will not be generated.")
        segments = []
    else:
        print("Caption source: no usable English subtitle track found. Creating English captions with Whisper.")
        segments = transcribe_video(
            processing_video_path,
            model_name=config.get("whisper_model", "base"),
            device=config.get("whisper_device", "cpu"),
            compute_type=config.get("whisper_compute_type", "int8"),
            language=config.get("language"),
            task=config.get("whisper_task", "translate"),
            beam_size=int(config.get("whisper_beam_size", 5)),
            vad_filter=bool(config.get("whisper_vad_filter", True)),
            initial_prompt=str(config.get("whisper_initial_prompt", "")),
        )
        fallback_report = dict(caption_result.report or {})
        fallback_report.update({
            "selected_source": "whisper_generated_english" if str(config.get("whisper_task", "translate")).lower() == "translate" else "whisper_generated_original_language",
            "segments": len(segments),
            "whisper_model": config.get("whisper_model", "base"),
            "whisper_task": config.get("whisper_task", "translate"),
            "language": config.get("language"),
        })
        write_json(job_dir / "caption_source.json", fallback_report)
    write_json(job_dir / "transcript.json", [segment.to_dict() for segment in segments])

    action_report_path = job_dir / "action_analysis.json"
    clips = select_highlights(
        segments,
        video_duration=video_duration,
        max_reels=int(config.get("max_reels", 5)),
        min_clip_seconds=int(config.get("min_clip_seconds", 20)),
        max_clip_seconds=int(config.get("max_clip_seconds", 60)),
        use_ollama_ai=bool(config.get("use_ollama_ai", False)),
        ollama_model=str(config.get("ollama_model", "llama3.2")),
        ollama_url=str(config.get("ollama_url", "http://localhost:11434/api/generate")),
        video_path=str(processing_video_path),
        highlight_mode=str(config.get("highlight_mode", "hybrid")),
        action_sample_fps=float(config.get("action_sample_fps", 2.0)),
        action_use_audio=bool(config.get("action_use_audio", True)),
        action_use_speech=bool(config.get("action_use_speech", True)),
        boring_threshold=float(config.get("boring_threshold", 0.28)),
        action_report_path=str(action_report_path),
    )
    write_json(job_dir / "clip_plan.json", [clip.to_dict() for clip in clips])

    if not clips:
        print("No clips were selected.")
        session = create_session_record(
            config=config,
            session_id=job_name,
            job_dir=job_dir,
            source_video_path=source_video_path,
            video_duration=video_duration,
            clips=[],
            exported_paths=[],
            export_width=width,
            export_height=height,
            preset_key=preset_key,
            preset_label=preset_label,
            crop_reports=[],
        )
        register_session(session, config)
        print(f"Session saved to history: {job_name}")
        return []

    crop_reports: List[Dict[str, Any]] = []
    exported: List[Path] = []
    for index, clip in enumerate(clips, start=1):
        print(f"\nRendering reel {index}/{len(clips)}: {clip.start:.1f}s -> {clip.end:.1f}s")
        crop_focus_x = None
        crop_focus_y = None
        crop_keyframes = None
        framing_mode = "follow_crop"

        crop_mode = str(config.get("crop_mode", "smart")).lower().strip()
        smart_crop_enabled = bool(config.get("smart_crop", True))

        if crop_mode == "smart" and smart_crop_enabled:
            try:
                crop_result = analyze_smart_crop(
                    processing_video_path,
                    clip.start,
                    clip.end,
                    output_width=width,
                    output_height=height,
                    max_samples=None,
                    detect_faces=bool(config.get("smart_crop_faces", True)),
                    detect_people=bool(config.get("smart_crop_people", True)),
                    detect_motion=bool(config.get("smart_crop_motion", True)),
                    dynamic=bool(config.get("smart_crop_dynamic", True)),
                    full_body_priority=bool(config.get("smart_crop_full_body_priority", True)),
                    auto_fit_when_subject_will_be_cut=bool(config.get("auto_fit_when_subject_will_be_cut", True)),
                )
                crop_focus_x = crop_result.x
                crop_focus_y = crop_result.y
                crop_keyframes = crop_result.keyframes
                framing_mode = crop_result.render_mode
                report = crop_result.to_dict()
                report.update({"clip_index": index, "clip_start": clip.start, "clip_end": clip.end})
                crop_reports.append(report)
                print(
                    "Smart crop: "
                    f"x={crop_focus_x:.2f}, y={crop_focus_y:.2f}, "
                    f"method={crop_result.method}, mode={crop_result.render_mode}, "
                    f"samples={crop_result.auto_sample_count}, "
                    f"faces={crop_result.face_boxes}, people={crop_result.person_boxes}, motion={crop_result.motion_boxes}"
                )
            except Exception as exc:
                print(f"Smart crop failed; using center crop. Reason: {exc}")
        elif crop_mode == "face" or bool(config.get("face_aware_crop", False)):
            try:
                crop_focus_x = average_face_center_x(processing_video_path, clip.start, clip.end)
                crop_focus_y = 0.5
                crop_keyframes = None
                framing_mode = "follow_crop"
                if crop_focus_x is not None:
                    print(f"Face-aware crop center x: {crop_focus_x:.2f}")
                else:
                    print("No face detected; using center crop.")
            except Exception as exc:
                print(f"Face detection failed; using center crop. Reason: {exc}")
        else:
            print("Crop mode: center")

        output = render_clip(
            processing_video_path,
            clip,
            segments,
            job_dir,
            index,
            width=width,
            height=height,
            burn_captions=bool(config.get("burn_captions", True)),
            caption_font=str(config.get("caption_font", "Arial")),
            caption_font_size=int(config.get("caption_font_size", 72)),
            caption_margin_bottom=int(config.get("caption_margin_bottom", 220)),
            crop_focus_x=crop_focus_x,
            crop_focus_y=crop_focus_y,
            crop_keyframes=crop_keyframes,
            framing_mode=framing_mode,
            crop_zoom=float(config.get("crop_zoom", 1.0)),
            logo_path=str(config.get("logo_path", "")),
            logo_width=int(config.get("logo_width", 160)),
            logo_position=str(config.get("logo_position", "top-right")),
            music_path=str(config.get("music_path", "")),
            music_volume=float(config.get("music_volume", 0.12)),
            original_volume=float(config.get("original_volume", 1.0)),
            keep_temp_files=bool(config.get("keep_temp_files", False)),
        )
        exported.append(output)
        print(f"Saved: {output}")

    if crop_reports:
        write_json(job_dir / "crop_analysis.json", crop_reports)
    write_json(job_dir / "exports.json", [str(path) for path in exported])

    session = create_session_record(
        config=config,
        session_id=job_name,
        job_dir=job_dir,
        source_video_path=source_video_path,
        video_duration=video_duration,
        clips=clips,
        exported_paths=exported,
        export_width=width,
        export_height=height,
        preset_key=preset_key,
        preset_label=preset_label,
        crop_reports=crop_reports,
    )
    register_session(session, config)
    print(f"Session saved to history: {job_name}")
    return exported
