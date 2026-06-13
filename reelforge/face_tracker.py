from __future__ import annotations

from pathlib import Path
from typing import Optional


def average_face_center_x(
    video_path: str | Path,
    start: float,
    end: float,
    *,
    max_samples: int = 18,
) -> Optional[float]:
    """Return average face center as a 0..1 x coordinate.

    This is intentionally simple and free. It uses OpenCV's built-in Haar cascade.
    It works best when faces are large and front-facing. If no face is found,
    the pipeline falls back to center crop.
    """
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("opencv-python is not installed. Run: pip install -r requirements.txt") from exc

    video = cv2.VideoCapture(str(video_path))
    if not video.isOpened():
        return None

    fps = video.get(cv2.CAP_PROP_FPS) or 30.0
    width = video.get(cv2.CAP_PROP_FRAME_WIDTH) or 0
    if width <= 0:
        video.release()
        return None

    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    detector = cv2.CascadeClassifier(cascade_path)
    if detector.empty():
        video.release()
        return None

    sample_count = max(1, max_samples)
    duration = max(0.1, end - start)
    centers: list[float] = []

    for i in range(sample_count):
        time_seconds = start + (duration * i / sample_count)
        frame_number = int(time_seconds * fps)
        video.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
        ok, frame = video.read()
        if not ok or frame is None:
            continue

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(40, 40))
        if len(faces) == 0:
            continue

        # Use the largest face in this frame.
        x, y, w, h = max(faces, key=lambda item: item[2] * item[3])
        centers.append((x + w / 2) / width)

    video.release()

    if not centers:
        return None

    return sum(centers) / len(centers)
