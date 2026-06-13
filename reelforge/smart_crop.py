from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

Box = Tuple[float, float, float, float, float, str]


@dataclass
class CropKeyframe:
    time: float
    x: float
    y: float
    method: str = "center"
    face_boxes: int = 0
    person_boxes: int = 0
    motion_boxes: int = 0

    def to_dict(self) -> Dict[str, float | int | str]:
        return asdict(self)


@dataclass
class SmartCropResult:
    x: float = 0.5
    y: float = 0.5
    confidence: float = 0.0
    method: str = "center"
    render_mode: str = "follow_crop"
    face_boxes: int = 0
    person_boxes: int = 0
    motion_boxes: int = 0
    sample_frames: int = 0
    auto_sample_count: int = 0
    keyframes: List[Dict[str, float | int | str]] = field(default_factory=list)
    note: str = "No subject detected; center crop used."

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _resize_for_detection(frame, max_width: int = 640):
    import cv2

    height, width = frame.shape[:2]
    if width <= max_width:
        return frame, 1.0
    scale = max_width / float(width)
    resized = cv2.resize(frame, (max_width, int(height * scale)))
    return resized, scale


def _add_box(boxes: List[Box], x: float, y: float, w: float, h: float, weight: float, kind: str) -> None:
    if w <= 0 or h <= 0:
        return
    boxes.append((x, y, x + w, y + h, weight, kind))


def _detect_faces(frame, boxes: List[Box]) -> int:
    """Detect faces and expand the face box into an estimated upper/full-body region.

    This helps vertical framing even when the full body detector misses the person.
    """
    import cv2

    resized, scale = _resize_for_detection(frame, 640)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    detector = cv2.CascadeClassifier(cascade_path)
    if detector.empty():
        return 0

    detections = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(36, 36))
    count = 0
    for x, y, w, h in detections:
        # A face is usually near the top of a body. Expand downwards strongly so the crop
        # is encouraged to keep torso/legs instead of cutting at the neck.
        x0 = (x - w * 0.90) / scale
        y0 = (y - h * 0.90) / scale
        ww = (w * 2.80) / scale
        hh = (h * 6.20) / scale
        _add_box(boxes, x0, y0, ww, hh, 5.0, "face_body_estimate")
        count += 1
    return count


def _detect_people(frame, boxes: List[Box]) -> int:
    """Best-effort full-body detection using OpenCV HOG.

    It is free and offline. It is not as strong as paid/cloud pose models, but it gives
    ReelForge an automatic full-body target before falling back to face estimates and motion.
    """
    import cv2

    resized, scale = _resize_for_detection(frame, 520)
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    rects, weights = hog.detectMultiScale(
        resized,
        winStride=(8, 8),
        padding=(10, 10),
        scale=1.04,
    )

    count = 0
    for i, (x, y, w, h) in enumerate(rects):
        confidence = float(weights[i]) if len(weights) > i else 0.0
        if confidence < 0.10:
            continue
        # Add protective padding around the detected body. This is what makes the crop
        # keep the full body instead of only following the face.
        x0 = (x - w * 0.22) / scale
        y0 = (y - h * 0.14) / scale
        ww = (w * 1.44) / scale
        hh = (h * 1.28) / scale
        _add_box(boxes, x0, y0, ww, hh, 7.0 + confidence, "person_full_body")
        count += 1
    return count


def _detect_motion(prev_small, frame, boxes: List[Box]) -> Tuple[object, int]:
    """Detect moving regions. This can follow moving people, hands, products, cars, etc."""
    import cv2

    height, width = frame.shape[:2]
    small_w = 360
    small_h = max(1, int(height * (small_w / width)))
    small = cv2.resize(frame, (small_w, small_h))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (7, 7), 0)

    if prev_small is None:
        return gray, 0

    diff = cv2.absdiff(prev_small, gray)
    _, thresh = cv2.threshold(diff, 22, 255, cv2.THRESH_BINARY)
    thresh = cv2.dilate(thresh, None, iterations=2)
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    count = 0
    scale_x = width / small_w
    scale_y = height / small_h
    frame_area = width * height
    for contour in contours:
        area = cv2.contourArea(contour)
        # Ignore tiny flicker and huge full-screen cuts/flashes.
        if area < 150 or area > small_w * small_h * 0.60:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        original_area_ratio = (w * scale_x * h * scale_y) / frame_area
        if original_area_ratio < 0.002:
            continue
        x0 = (x - w * 0.25) * scale_x
        y0 = (y - h * 0.25) * scale_y
        ww = w * 1.50 * scale_x
        hh = h * 1.50 * scale_y
        _add_box(boxes, x0, y0, ww, hh, 2.4, "motion")
        count += 1

    return gray, count


def _auto_sample_count(duration: float) -> int:
    """Automatically choose how many smart-crop samples to read.

    Short clips need denser tracking. Longer clips need enough samples to follow movement
    without making FFmpeg expressions too large.
    """
    duration = max(0.1, float(duration))
    if duration <= 15:
        samples = int(duration * 2.0) + 4
    elif duration <= 60:
        samples = int(duration * 1.1) + 6
    else:
        samples = int(duration * 0.65) + 12
    return max(8, min(64, samples))


def _crop_window(source_width: float, source_height: float, output_width: int, output_height: int) -> Tuple[float, float]:
    source_ratio = source_width / source_height
    output_ratio = output_width / output_height
    if source_ratio > output_ratio:
        crop_h = source_height
        crop_w = source_height * output_ratio
    else:
        crop_w = source_width
        crop_h = source_width / output_ratio
    return crop_w, crop_h


def _choose_crop_center(
    boxes: List[Box],
    source_width: float,
    source_height: float,
    output_width: int,
    output_height: int,
) -> Tuple[float, float, str, float, bool]:
    if not boxes or source_width <= 0 or source_height <= 0:
        return 0.5, 0.5, "center", 0.0, False

    people = [box for box in boxes if box[5] in {"person_full_body", "face_body_estimate"}]
    motion = [box for box in boxes if box[5] == "motion"]

    # Full body gets priority. Motion is included so hands/products/moving objects do not leave frame.
    used = people + motion if people else motion
    if not used:
        used = boxes

    weighted_sum_x = 0.0
    weighted_sum_y = 0.0
    total_weight = 0.0
    x1_values: List[float] = []
    y1_values: List[float] = []
    x2_values: List[float] = []
    y2_values: List[float] = []

    for x1, y1, x2, y2, weight, _kind in used:
        x1 = max(0.0, min(source_width, x1))
        y1 = max(0.0, min(source_height, y1))
        x2 = max(0.0, min(source_width, x2))
        y2 = max(0.0, min(source_height, y2))
        if x2 <= x1 or y2 <= y1:
            continue
        area_weight = max(1.0, ((x2 - x1) * (y2 - y1)) / (source_width * source_height) * 120.0)
        final_weight = weight * area_weight
        weighted_sum_x += ((x1 + x2) / 2.0) * final_weight
        weighted_sum_y += ((y1 + y2) / 2.0) * final_weight
        total_weight += final_weight
        x1_values.append(x1)
        y1_values.append(y1)
        x2_values.append(x2)
        y2_values.append(y2)

    if total_weight <= 0 or not x1_values:
        return 0.5, 0.5, "center", 0.0, False

    target_x = weighted_sum_x / total_weight
    target_y = weighted_sum_y / total_weight

    # Protective padding around the combined subject/motion area.
    pad_x = source_width * 0.10
    pad_y = source_height * 0.08
    union_x1 = max(0.0, min(x1_values) - pad_x)
    union_y1 = max(0.0, min(y1_values) - pad_y)
    union_x2 = min(source_width, max(x2_values) + pad_x)
    union_y2 = min(source_height, max(y2_values) + pad_y)

    crop_w, crop_h = _crop_window(source_width, source_height, output_width, output_height)

    def clamp_center_to_include_union(target: float, lower: float, upper: float, crop_size: float, source_size: float) -> Tuple[float, bool]:
        half = crop_size / 2.0
        min_center = half
        max_center = source_size - half
        target = max(min_center, min(max_center, target))
        union_size = upper - lower
        overflow = union_size > crop_size
        if not overflow:
            include_min = upper - half
            include_max = lower + half
            if include_min <= include_max:
                target = max(include_min, min(include_max, target))
        else:
            # Too wide/tall for this output ratio; center as best as possible.
            target = (lower + upper) / 2.0
            target = max(min_center, min(max_center, target))
        return target, overflow

    target_x, overflow_x = clamp_center_to_include_union(target_x, union_x1, union_x2, crop_w, source_width)
    target_y, overflow_y = clamp_center_to_include_union(target_y, union_y1, union_y2, crop_h, source_height)

    method = "smart-full-body-motion" if people and motion else "smart-full-body" if people else "smart-motion"
    confidence = min(1.0, len(used) / 10.0)
    return _clip01(target_x / source_width), _clip01(target_y / source_height), method, confidence, bool(overflow_x or overflow_y)


def _smooth_keyframes(keyframes: List[CropKeyframe], strength: float = 0.35) -> List[CropKeyframe]:
    if len(keyframes) <= 2:
        return keyframes
    smoothed: List[CropKeyframe] = []
    last_x = keyframes[0].x
    last_y = keyframes[0].y
    for frame in keyframes:
        # Keep center fallback stable, but smooth real subject tracking to reduce jitter.
        if frame.method != "center":
            last_x = (last_x * (1.0 - strength)) + (frame.x * strength)
            last_y = (last_y * (1.0 - strength)) + (frame.y * strength)
            smoothed.append(CropKeyframe(frame.time, _clip01(last_x), _clip01(last_y), frame.method, frame.face_boxes, frame.person_boxes, frame.motion_boxes))
        else:
            smoothed.append(frame)
    return smoothed


def analyze_smart_crop(
    video_path: str | Path,
    start: float,
    end: float,
    *,
    output_width: int,
    output_height: int,
    max_samples: Optional[int] = None,
    detect_faces: bool = True,
    detect_people: bool = True,
    detect_motion: bool = True,
    dynamic: bool = True,
    full_body_priority: bool = True,
    auto_fit_when_subject_will_be_cut: bool = True,
) -> SmartCropResult:
    """Build smart framing for a clip.

    It samples the reel automatically based on duration, detects full bodies, face-based body
    estimates, and moving objects, then returns keyframes for a dynamic FFmpeg crop. If the
    selected ratio is too narrow to include the detected body/motion area, it can choose a
    blurred background fit mode so the full source frame remains visible.
    """
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("opencv-python is not installed. Run: pip install -r requirements.txt") from exc

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        return SmartCropResult(note="Could not open video; center crop used.")

    fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
    source_width = capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0
    source_height = capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0
    if source_width <= 0 or source_height <= 0:
        capture.release()
        return SmartCropResult(note="Could not read video size; center crop used.")

    duration = max(0.1, float(end) - float(start))
    sample_count = int(max_samples) if max_samples else _auto_sample_count(duration)
    sample_count = max(4, min(80, sample_count))

    total_face_count = 0
    total_person_count = 0
    total_motion_count = 0
    frames_read = 0
    prev_motion_frame = None
    keyframes: List[CropKeyframe] = []
    overflow_frames = 0
    confidence_values: List[float] = []

    for i in range(sample_count):
        time_rel = duration * (i + 0.5) / sample_count
        time_seconds = float(start) + time_rel
        frame_number = int(time_seconds * fps)
        capture.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
        ok, frame = capture.read()
        if not ok or frame is None:
            continue
        frames_read += 1

        frame_boxes: List[Box] = []
        face_count = 0
        person_count = 0
        motion_count = 0

        if detect_faces:
            face_count = _detect_faces(frame, frame_boxes)
            total_face_count += face_count
        if detect_people and full_body_priority:
            # HOG full-body detection is slower, but this version runs it on every sample
            # because the user wants the crop to follow full-body movement.
            person_count = _detect_people(frame, frame_boxes)
            total_person_count += person_count
        if detect_motion:
            prev_motion_frame, motion_count = _detect_motion(prev_motion_frame, frame, frame_boxes)
            total_motion_count += motion_count

        x, y, method, confidence, overflow = _choose_crop_center(frame_boxes, source_width, source_height, output_width, output_height)
        if overflow:
            overflow_frames += 1
        confidence_values.append(confidence)
        keyframes.append(CropKeyframe(time=time_rel, x=x, y=y, method=method, face_boxes=face_count, person_boxes=person_count, motion_boxes=motion_count))

    capture.release()

    if not keyframes:
        return SmartCropResult(auto_sample_count=sample_count, note="No frames could be sampled; center crop used.")

    if dynamic:
        keyframes = _smooth_keyframes(keyframes)
    else:
        # Static fallback: use an average point across all keyframes.
        avg_x = sum(k.x for k in keyframes) / len(keyframes)
        avg_y = sum(k.y for k in keyframes) / len(keyframes)
        keyframes = [CropKeyframe(time=0.0, x=avg_x, y=avg_y, method="static-smart")]

    # Use the median-ish/latest smoothed center as summary values.
    mid = keyframes[len(keyframes) // 2]
    x = mid.x
    y = mid.y

    detected_frames = [k for k in keyframes if k.method != "center"]
    if not detected_frames:
        method = "center"
        confidence = 0.0
    else:
        if total_person_count:
            method = "dynamic-full-body-follow"
        elif total_face_count:
            method = "dynamic-face-body-follow"
        elif total_motion_count:
            method = "dynamic-motion-follow"
        else:
            method = "dynamic-smart-follow"
        confidence = sum(confidence_values) / max(1, len(confidence_values))

    overflow_ratio = overflow_frames / max(1, frames_read)
    render_mode = "follow_crop"
    note = "Dynamic smart crop will follow full body, face estimates, and/or moving objects."
    if auto_fit_when_subject_will_be_cut and overflow_ratio >= 0.35:
        render_mode = "fit_blur"
        note = (
            "The detected subject/motion area is too large for the selected ratio in many frames, "
            "so ReelForge will use a blurred-background fit to keep the full body/frame visible."
        )
    elif method == "center":
        note = "No reliable face, full body, or motion subject found; center crop used."

    return SmartCropResult(
        x=x,
        y=y,
        confidence=confidence,
        method=method,
        render_mode=render_mode,
        face_boxes=total_face_count,
        person_boxes=total_person_count,
        motion_boxes=total_motion_count,
        sample_frames=frames_read,
        auto_sample_count=sample_count,
        keyframes=[k.to_dict() for k in keyframes],
        note=note,
    )
