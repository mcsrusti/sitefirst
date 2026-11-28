"""Runtime paths and tunable defaults.

Paths honour environment variables so tests can use a temporary data root
without importing a second copy of the application.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

USER_ROLES = ("admin", "supervisor", "safety_officer", "worker", "project_manager")
ENTRY_STATUSES = ("open", "restricted", "closed")

# COCO classes the default YOLOv8 checkpoint can actually detect.
# Construction equipment is intentionally absent: a COCO model does not
# reliably recognise excavators, cranes, bulldozers or forklifts.
COCO_CLASS_NAMES = {
    0: "person",
    1: "bicycle",
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}

VEHICLE_CLASSES = {"bicycle", "car", "motorcycle", "bus", "truck"}
PERSON_CLASSES = {"person"}

DEFAULT_CLASS_FILTER = ["person", "bicycle", "car", "motorcycle", "bus", "truck"]

CONSTRUCTION_MODEL_NOTE = (
    "The bundled YOLOv8 weights are the COCO pretrained model. They detect people and "
    "common road vehicles (car, motorcycle, bus, truck, bicycle). They do not reliably "
    "identify excavators, bulldozers, cranes, forklifts or other heavy plant. To detect "
    "construction equipment, train or obtain a custom YOLO model and set its .pt path in Settings."
)

MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v", ".wmv", ".mpeg", ".mpg"}
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
ALLOWED_MODEL_EXTENSIONS = {".glb", ".gltf", ".obj"}

ZONE_TYPES = (
    "restricted",
    "excavation",
    "loading",
    "machinery",
    "blocked_entrance",
    "pedestrian_only",
    "warning",
)

# Person inside these zones is flagged for supervisor review.
PERSON_ZONE_TRIGGERS = {"restricted", "excavation", "machinery", "loading"}
# Vehicle inside these zones is flagged for supervisor review.
VEHICLE_ZONE_TRIGGERS = {"restricted", "pedestrian_only", "blocked_entrance"}


def data_root() -> Path:
    return Path(os.environ.get("SITEFIRST_DATA", str(BASE_DIR)))


def db_path() -> Path:
    return Path(os.environ.get("SITEFIRST_DB", str(data_root() / "data" / "sitefirst.db")))


def uploads_dir() -> Path:
    return data_root() / "uploads"


def processed_dir() -> Path:
    return data_root() / "processed"


def models_dir() -> Path:
    return data_root() / "models"


def default_model_path() -> Path:
    return models_dir() / "yolov8n.pt"


def secret_key() -> str:
    env = os.environ.get("SITEFIRST_SECRET_KEY")
    if env:
        return env
    key_file = data_root() / "data" / ".secret_key"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        val = key_file.read_text(encoding="utf-8").strip()
        if val:
            return val
    val = secrets.token_hex(32)
    key_file.write_text(val, encoding="utf-8")
    return val


def ensure_dirs() -> None:
    for path in (
        data_root() / "data",
        uploads_dir() / "videos",
        uploads_dir() / "maps",
        uploads_dir() / "models3d",
        uploads_dir() / "evidence",
        processed_dir(),
        models_dir(),
    ):
        path.mkdir(parents=True, exist_ok=True)
