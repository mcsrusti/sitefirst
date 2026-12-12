"""YOLO loading and single-frame ByteTrack inference.

Weights are never replaced with synthetic boxes. If the checkpoint is missing
and cannot be downloaded, the caller receives a clear error.
"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

from config import CONSTRUCTION_MODEL_NOTE, default_model_path, models_dir

_lock = threading.Lock()
_model = None
_loaded_path: str | None = None


def resolve_model_file(configured: str | None) -> Path:
    """Return a local .pt path, downloading the official nano checkpoint if needed."""
    raw = (configured or "").strip() or "yolov8n.pt"
    path = Path(raw)
    if not path.is_absolute():
        candidate = models_dir() / path.name
        if candidate.exists():
            path = candidate
        elif path.exists():
            path = path.resolve()
        else:
            path = candidate
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path

    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise RuntimeError(
            "Ultralytics is not installed. Install backend requirements, then place yolov8n.pt in backend/models."
        ) from exc

    # YOLO(name) downloads an official asset into the Ultralytics weights directory.
    downloaded = YOLO(path.name)
    ckpt = Path(getattr(downloaded, "ckpt_path", "") or "")
    if ckpt.exists():
        if ckpt.resolve() != path.resolve():
            shutil.copy(ckpt, path)
        return path if path.exists() else ckpt
    raise FileNotFoundError(
        f"YOLO weights were not found at {path}. Download yolov8n.pt from "
        "https://github.com/ultralytics/assets/releases and save it as backend/models/yolov8n.pt, "
        "or set Settings → model path to an existing checkpoint. "
        "Detection is not simulated when weights are missing."
    )


def get_model(configured: str | None = None):
    global _model, _loaded_path
    path = resolve_model_file(configured)
    key = str(path.resolve())
    with _lock:
        if _model is None or _loaded_path != key:
            from ultralytics import YOLO

            _model = YOLO(key)
            _loaded_path = key
        return _model


def reset_tracker() -> None:
    """Drop ByteTrack state so a new video does not inherit old IDs."""
    with _lock:
        if _model is not None:
            _model.predictor = None


def class_name_map(model) -> dict[int, str]:
    names = getattr(model, "names", {}) or {}
    return {int(k): str(v) for k, v in names.items()}


def class_ids_for(model, requested: list[str] | None) -> tuple[list[int] | None, list[str]]:
    names = class_name_map(model)
    inverse = {v.lower(): k for k, v in names.items()}
    if not requested:
        return None, []
    ids = []
    missing = []
    for name in requested:
        key = name.strip().lower()
        if not key:
            continue
        if key in inverse:
            ids.append(inverse[key])
        else:
            missing.append(name)
    return (ids or None), missing


def detect_and_track(model, frame, *, conf: float, class_ids: list[int] | None, device: str) -> list[dict]:
    """Run YOLO detection + ByteTrack on one frame. Returns tracker boxes only."""
    kwargs = {
        "persist": True,
        "tracker": "bytetrack.yaml",
        "conf": float(conf),
        "verbose": False,
        "device": device,
        "imgsz": 640,
    }
    if class_ids:
        kwargs["classes"] = class_ids
    results = model.track(frame, **kwargs)
    if not results:
        return []
    result = results[0]
    boxes = getattr(result, "boxes", None)
    if boxes is None or boxes.xyxy is None or len(boxes) == 0:
        return []
    names = class_name_map(model)
    xyxy = boxes.xyxy.cpu().numpy()
    confs = boxes.conf.cpu().numpy() if boxes.conf is not None else [None] * len(xyxy)
    clss = boxes.cls.cpu().numpy() if boxes.cls is not None else [None] * len(xyxy)
    ids = boxes.id.cpu().numpy() if boxes.id is not None else [None] * len(xyxy)
    objects = []
    for i in range(len(xyxy)):
        class_id = int(clss[i]) if clss[i] is not None else -1
        track_id = None if ids[i] is None else int(ids[i])
        objects.append(
            {
                "track_id": track_id,
                "class_id": class_id,
                "class_name": names.get(class_id, str(class_id)),
                "confidence": float(confs[i]) if confs[i] is not None else None,
                "x1": float(xyxy[i][0]),
                "y1": float(xyxy[i][1]),
                "x2": float(xyxy[i][2]),
                "y2": float(xyxy[i][3]),
            }
        )
    return objects


def detect_image_objects(image_path: str | Path, *, conf: float = 0.25, configured_model: str | None = None) -> list[dict]:
    """Run single-image YOLO detection (no ByteTrack state) to locate standing vehicles and people."""
    import cv2

    img = cv2.imread(str(image_path))
    if img is None:
        return []
    model = get_model(configured_model)
    results = model.predict(img, conf=float(conf), verbose=False, imgsz=640)
    if not results:
        return []
    result = results[0]
    boxes = getattr(result, "boxes", None)
    if boxes is None or boxes.xyxy is None or len(boxes) == 0:
        return []
    names = class_name_map(model)
    xyxy = boxes.xyxy.cpu().numpy()
    confs = boxes.conf.cpu().numpy() if boxes.conf is not None else [None] * len(xyxy)
    clss = boxes.cls.cpu().numpy() if boxes.cls is not None else [None] * len(xyxy)
    objects = []
    for i in range(len(xyxy)):
        class_id = int(clss[i]) if clss[i] is not None else -1
        x1, y1, x2, y2 = [float(v) for v in xyxy[i]]
        objects.append(
            {
                "class_id": class_id,
                "class_name": names.get(class_id, str(class_id)),
                "confidence": float(confs[i]) if confs[i] is not None else None,
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "cx": (x1 + x2) / 2.0,
                "cy": (y1 + y2) / 2.0,
            }
        )
    return objects


def model_info(configured: str | None = None) -> dict:
    import torch

    path = resolve_model_file(configured or str(default_model_path().name))
    model = get_model(str(path))
    cuda = bool(torch.cuda.is_available())
    return {
        "model_path": str(path),
        "class_names": class_name_map(model),
        "cuda": cuda,
        "device_suggestion": "cuda:0" if cuda else "cpu",
        "tracker": "ByteTrack (ultralytics bytetrack.yaml)",
        "construction_equipment_note": CONSTRUCTION_MODEL_NOTE,
    }
