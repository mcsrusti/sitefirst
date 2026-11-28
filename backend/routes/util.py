"""Shared HTTP helpers for the SITEFIRST API."""

from __future__ import annotations

import json
from pathlib import Path

from flask import Blueprint, jsonify

from database import db, query_one

api = Blueprint("api", __name__, url_prefix="/api")


def error(message: str, status: int):
    return jsonify({"error": message}), status


def read_json(path: str | None):
    if not path:
        return None
    file_path = Path(path)
    if not file_path.exists():
        return None
    return json.loads(file_path.read_text(encoding="utf-8"))


def within(root: Path, candidate: Path) -> Path:
    root = root.resolve()
    full = candidate.resolve()
    if root != full and root not in full.parents:
        raise ValueError("Refusing to access a file outside the data directory.")
    return full


def video_or_404(video_id: int):
    with db() as conn:
        video = query_one(conn, "SELECT * FROM videos WHERE id = ?", (video_id,))
    if not video:
        return None
    return video


def latest_job(video: dict):
    job_id = video.get("latest_job_id")
    if not job_id:
        with db() as conn:
            job = query_one(
                conn,
                "SELECT * FROM jobs WHERE video_id = ? AND status = 'completed' ORDER BY id DESC LIMIT 1",
                (video["id"],),
            )
        return job
    with db() as conn:
        return query_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))


def load_zones(conn, site_id: int) -> list[dict]:
    zones = []
    for zone in conn.execute("SELECT * FROM zones WHERE site_id = ? ORDER BY id", (site_id,)):
        item = dict(zone)
        item["polygon"] = json.loads(item["polygon"])
        zones.append(item)
    return zones


def normalize_points(raw) -> list[list[float]]:
    """Accept [[x, y], ...] or [{x, y}, ...] and store a uniform list of pairs."""
    if not isinstance(raw, list):
        raise ValueError("Points must be a list.")
    points = []
    for item in raw:
        if isinstance(item, dict):
            if "x" not in item or "y" not in item:
                raise ValueError("Each point needs x and y.")
            points.append([float(item["x"]), float(item["y"])])
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            points.append([float(item[0]), float(item[1])])
        else:
            raise ValueError("Each point must be [x, y] or {x, y}.")
    return points


def map_transform(site_map: dict | None, tracking: dict | None = None):
    """Return (transform_fn, coordinate_mode) for mapping video tracks onto the site map.

    Uses exact identity for video-frame maps, 3x3 homography when calibrated, and
    proportional video-to-map scaling as an approximate fallback for uncalibrated
    aerial images so route/zone comparisons always produce an honest result.
    """
    from services.route_analyzer import homography_transform, identity

    if not site_map or not site_map.get("image_path"):
        return identity, "video_pixels"
    mode = site_map.get("coordinate_mode") or "aerial_pixels"
    if mode == "video_pixels":
        return identity, "video_pixels"
    raw = site_map.get("homography")
    if raw:
        matrix = json.loads(raw) if isinstance(raw, str) else raw
        return homography_transform(matrix), "calibrated_map_pixels"

    mw = float(site_map.get("width") or 0)
    mh = float(site_map.get("height") or 0)
    vw = float((tracking or {}).get("width") or 0)
    vh = float((tracking or {}).get("height") or 0)
    if mw > 0 and mh > 0 and vw > 0 and vh > 0:
        sx = mw / vw
        sy = mh / vh

        def _scaled(x: float, y: float) -> tuple[float, float]:
            return float(x) * sx, float(y) * sy

        return _scaled, "uncalibrated_scaled_pixels"
    return identity, "uncalibrated_aerial_pixels"
