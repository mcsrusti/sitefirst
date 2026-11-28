"""Video probing and frame extraction. Original files are never modified."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


def probe_video(path: Path) -> dict:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        raise ValueError(
            "OpenCV could not open this video. Use MP4, AVI, MOV, MKV or WebM with a common codec."
        )
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    capture.release()
    if width <= 0 or height <= 0:
        raise ValueError("The file opened but has no readable video frames.")
    if fps <= 1:
        fps = 25.0
    duration = (frames / fps) if frames > 0 and fps > 0 else None
    return {
        "fps": fps,
        "width": width,
        "height": height,
        "frame_count": frames,
        "duration_sec": duration,
    }


def extract_frame_jpeg(path: Path, timestamp: float, max_width: int = 1600) -> bytes:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        raise ValueError("Could not open video to extract a frame.")
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 25)
    frame_index = max(0, int(timestamp * fps))
    capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
    ok, frame = capture.read()
    if not ok:
        capture.set(cv2.CAP_PROP_POS_MSEC, max(0, timestamp) * 1000)
        ok, frame = capture.read()
    capture.release()
    if not ok or frame is None:
        raise ValueError("Could not read a frame at that timestamp.")
    h, w = frame.shape[:2]
    if w > max_width:
        scale = max_width / w
        frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
    ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise ValueError("Could not encode the frame.")
    return encoded.tobytes()


def encode_jpeg(image: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise ValueError("Could not encode image.")
    return encoded.tobytes()
