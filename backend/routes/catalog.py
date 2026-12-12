"""Sites, aerial maps, calibration, zones, pins, routes and 3D models."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from flask import jsonify, request, send_file
from werkzeug.utils import secure_filename
from PIL import Image

from config import (
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_MODEL_EXTENSIONS,
    ZONE_TYPES,
    uploads_dir,
)
from database import db, log_activity, query_all, query_one, utcnow
from routes.util import api, error, latest_job, load_zones, map_transform, normalize_points, read_json, within
from services.media import extract_frame_jpeg
from services.geometry import point_in_polygon, point_to_polyline_distance
from services.reconstruction import build_orthomosaic, extract_video_keyframes, reconstruct_from_images
from services.route_analyzer import build_ai_survey, compare_routes, compute_homography, evaluate_zones, identity


def _site(conn, site_id):
    return query_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))


@api.get("/sites")
def list_sites():
    with db() as conn:
        sites = query_all(conn, "SELECT * FROM sites ORDER BY id")
        for site in sites:
            site["video_count"] = conn.execute(
                "SELECT COUNT(*) FROM videos WHERE site_id = ?", (site["id"],)
            ).fetchone()[0]
            site["inspection_count"] = conn.execute(
                "SELECT COUNT(*) FROM inspections WHERE site_id = ?", (site["id"],)
            ).fetchone()[0]
    return jsonify({"sites": sites})


@api.post("/sites")
def create_site():
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    if not name:
        return error("Site name is required.", 400)
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO sites (name, location, description, created_at) VALUES (?, ?, ?, ?)",
            (name, (payload.get("location") or "").strip(), (payload.get("description") or "").strip(), utcnow()),
        )
        site = _site(conn, cursor.lastrowid)
        log_activity(conn, "site_created", f"Registered site {name}.", site_id=site["id"])
    return jsonify(site), 201


@api.put("/sites/<int:site_id>")
def update_site(site_id: int):
    payload = request.get_json(silent=True) or {}
    with db() as conn:
        current = _site(conn, site_id)
        if not current:
            return error("Site not found.", 404)
        name = (payload.get("name") or current["name"]).strip()
        if not name:
            return error("Site name is required.", 400)
        conn.execute(
            "UPDATE sites SET name = ?, location = ?, description = ? WHERE id = ?",
            (
                name,
                payload.get("location", current["location"]),
                payload.get("description", current["description"]),
                site_id,
            ),
        )
        site = _site(conn, site_id)
        log_activity(conn, "site_updated", f"Updated site {name}.", site_id=site_id)
    return jsonify(site)


@api.delete("/sites/<int:site_id>")
def delete_site(site_id: int):
    with db() as conn:
        site = _site(conn, site_id)
        if not site:
            return error("Site not found.", 404)
        remaining = conn.execute("SELECT COUNT(*) FROM sites").fetchone()[0]
        if remaining <= 1:
            return error("Keep at least one site so footage has somewhere to live.", 400)
        conn.execute("DELETE FROM sites WHERE id = ?", (site_id,))
        log_activity(conn, "site_deleted", f"Deleted site {site['name']}.")
    return jsonify({"deleted": site_id})


def _public_map(row: dict | None) -> dict | None:
    if not row:
        return None
    data = dict(row)
    data["homography"] = json.loads(data["homography"]) if data.get("homography") else None
    data["calibration_points"] = json.loads(data["calibration_points"]) if data.get("calibration_points") else []
    version = "".join(ch for ch in (data.get("updated_at") or "") if ch.isalnum()) or "1"
    data["image_url"] = f"/api/sites/{data['site_id']}/map/image?v={version}" if data.get("image_path") else None
    data["model_url"] = f"/api/sites/{data['site_id']}/model?v={version}" if data.get("model_path") else None
    return data


@api.get("/sites/<int:site_id>/map")
def get_map(site_id: int):
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
    return jsonify({"map": _public_map(row)})


@api.post("/sites/<int:site_id>/map")
def upload_map(site_id: int):
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return error("Choose an aerial image.", 400)
    extension = Path(secure_filename(upload.filename)).suffix.lower() or Path(upload.filename).suffix.lower()
    if extension not in ALLOWED_IMAGE_EXTENSIONS:
        return error("Aerial background must be JPG, PNG, WEBP or BMP.", 400)
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
    stored = uploads_dir() / "maps" / f"site-{site_id}-{uuid.uuid4().hex}{extension}"
    stored.parent.mkdir(parents=True, exist_ok=True)
    upload.save(stored)
    with Image.open(stored) as image:
        width, height = image.size
    now = utcnow()
    source_name = (request.form.get("source_name") or "").strip()
    capture_date = (request.form.get("capture_date") or "").strip()
    notes = (request.form.get("notes") or "").strip()
    custom_label = (request.form.get("label") or "").strip()
    with db() as conn:
        next_ver = conn.execute(
            "SELECT COALESCE(MAX(version_num), 0) + 1 FROM site_surveys WHERE site_id = ?", (site_id,)
        ).fetchone()[0]
        label = custom_label or f"Survey v{next_ver}"
        survey_cur = conn.execute(
            """
            INSERT INTO site_surveys (
                site_id, version_num, label, source_type, source_name, capture_date,
                image_path, width, height, coordinate_mode, notes, created_at
            ) VALUES (?, ?, ?, 'aerial_image', ?, ?, ?, ?, ?, 'aerial_pixels', ?, ?)
            """,
            (site_id, next_ver, label, source_name, capture_date, str(stored), width, height, notes, now),
        )
        survey_id = survey_cur.lastrowid
        existing = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        if existing:
            conn.execute(
                """
                UPDATE site_maps
                SET image_path = ?, width = ?, height = ?, coordinate_mode = 'aerial_pixels',
                    homography = NULL, calibration_points = NULL, source_video_id = NULL,
                    current_survey_id = ?, version_num = ?, updated_at = ?
                WHERE site_id = ?
                """,
                (str(stored), width, height, survey_id, next_ver, now, site_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO site_maps (
                    site_id, image_path, width, height, coordinate_mode,
                    current_survey_id, version_num, updated_at
                ) VALUES (?, ?, ?, ?, 'aerial_pixels', ?, ?, ?)
                """,
                (site_id, str(stored), width, height, survey_id, next_ver, now),
            )
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        log_activity(
            conn,
            "map_uploaded",
            f"Uploaded aerial survey {label}. Previous calibration was cleared.",
            site_id=site_id,
            payload={"survey_id": survey_id, "version_num": next_ver, "source_name": source_name, "capture_date": capture_date},
        )
    return jsonify({"map": _public_map(row), "survey_id": survey_id})


@api.post("/sites/<int:site_id>/map/from-frame")
def map_from_frame(site_id: int):
    payload = request.get_json(silent=True) or {}
    video_id = payload.get("video_id")
    timestamp = float(payload.get("timestamp") or 0)
    if not video_id:
        return error("Choose a video frame to use as the map background.", 400)
    with db() as conn:
        video = query_one(conn, "SELECT * FROM videos WHERE id = ? AND site_id = ?", (video_id, site_id))
    if not video:
        return error("Video not found on this site.", 404)
    jpeg = extract_frame_jpeg(Path(video["path"]), timestamp, max_width=1920)
    stored = uploads_dir() / "maps" / f"site-{site_id}-frame-{uuid.uuid4().hex[:10]}.jpg"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(jpeg)
    with Image.open(stored) as image:
        width, height = image.size
    now = utcnow()
    custom_label = (payload.get("label") or "").strip()
    with db() as conn:
        next_ver = conn.execute(
            "SELECT COALESCE(MAX(version_num), 0) + 1 FROM site_surveys WHERE site_id = ?", (site_id,)
        ).fetchone()[0]
        label = custom_label or f"Survey v{next_ver} (frame)"
        survey_cur = conn.execute(
            """
            INSERT INTO site_surveys (
                site_id, version_num, label, source_type, source_name, capture_date,
                image_path, width, height, video_id, coordinate_mode, notes, created_at
            ) VALUES (?, ?, ?, 'video_frame', ?, ?, ?, ?, ?, ?, 'video_pixels', ?, ?)
            """,
            (
                site_id,
                next_ver,
                label,
                video.get("source") or video["original_name"],
                video.get("capture_date") or "",
                str(stored),
                width,
                height,
                video_id,
                f"Extracted from {video['original_name']} at {timestamp:.1f}s",
                now,
            ),
        )
        survey_id = survey_cur.lastrowid
        existing = query_one(conn, "SELECT id FROM site_maps WHERE site_id = ?", (site_id,))
        if existing:
            conn.execute(
                """
                UPDATE site_maps
                SET image_path = ?, width = ?, height = ?, coordinate_mode = 'video_pixels',
                    homography = NULL, calibration_points = NULL, source_video_id = ?,
                    current_survey_id = ?, version_num = ?, updated_at = ?
                WHERE site_id = ?
                """,
                (str(stored), width, height, video_id, survey_id, next_ver, now, site_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO site_maps (
                    site_id, image_path, width, height, coordinate_mode, source_video_id,
                    current_survey_id, version_num, updated_at
                ) VALUES (?, ?, ?, ?, 'video_pixels', ?, ?, ?, ?)
                """,
                (site_id, str(stored), width, height, video_id, survey_id, next_ver, now),
            )
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        log_activity(
            conn,
            "map_from_frame",
            f"Set site map to {label} from {video['original_name']}. Trajectories use video pixels.",
            site_id=site_id,
            video_id=video_id,
            payload={"timestamp": timestamp, "survey_id": survey_id, "version_num": next_ver},
        )
    return jsonify({"map": _public_map(row), "survey_id": survey_id})


@api.get("/sites/<int:site_id>/map/image")
def map_image(site_id: int):
    with db() as conn:
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
    if not row or not row.get("image_path"):
        return error("No site image has been uploaded.", 404)
    path = within(uploads_dir(), Path(row["image_path"]))
    return send_file(path)


@api.post("/sites/<int:site_id>/calibration")
def calibrate(site_id: int):
    payload = request.get_json(silent=True) or {}
    pairs = payload.get("pairs") or []
    try:
        matrix = compute_homography(pairs)
    except ValueError as exc:
        return error(str(exc), 400)
    meters = payload.get("meters_per_pixel")
    with db() as conn:
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        if not row:
            return error("Upload a map image before calibrating.", 400)
        conn.execute(
            """
            UPDATE site_maps
            SET homography = ?, calibration_points = ?, meters_per_pixel = ?,
                coordinate_mode = 'aerial_pixels', updated_at = ?
            WHERE site_id = ?
            """,
            (
                json.dumps(matrix),
                json.dumps(pairs),
                float(meters) if meters not in (None, "") else None,
                utcnow(),
                site_id,
            ),
        )
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        log_activity(
            conn,
            "map_calibrated",
            f"Saved a homography from {len(pairs)} point pairs.",
            site_id=site_id,
            payload={"pairs": len(pairs)},
        )
    return jsonify({"map": _public_map(row)})


@api.delete("/sites/<int:site_id>/calibration")
def clear_calibration(site_id: int):
    with db() as conn:
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        if not row:
            return error("No map to update.", 404)
        mode = "video_pixels" if row.get("source_video_id") else "aerial_pixels"
        conn.execute(
            "UPDATE site_maps SET homography = NULL, calibration_points = NULL, coordinate_mode = ?, updated_at = ? WHERE site_id = ?",
            (mode, utcnow(), site_id),
        )
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
    return jsonify({"map": _public_map(row)})


@api.put("/sites/<int:site_id>/map/scale")
def update_map_scale(site_id: int):
    payload = request.get_json(silent=True) or {}
    raw = payload.get("meters_per_pixel")
    if raw in (None, ""):
        meters = None
    else:
        try:
            meters = float(raw)
        except (TypeError, ValueError):
            return error("Metres per pixel must be a positive number.", 400)
        if meters <= 0:
            return error("Metres per pixel must be greater than zero.", 400)
    with db() as conn:
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        if not row:
            return error("Upload a site map image before setting scale.", 400)
        conn.execute(
            "UPDATE site_maps SET meters_per_pixel = ?, updated_at = ? WHERE site_id = ?",
            (meters, utcnow(), site_id),
        )
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        log_activity(
            conn,
            "map_scale_updated",
            f"Updated site map scale to {meters} m/px." if meters else "Cleared site map metres-per-pixel scale.",
            site_id=site_id,
            payload={"meters_per_pixel": meters},
        )
    return jsonify({"map": _public_map(row)})


@api.get("/sites/<int:site_id>/pins")
def list_pins(site_id: int):
    space = request.args.get("space")
    sql = "SELECT * FROM map_pins WHERE site_id = ?"
    params: list = [site_id]
    if space:
        sql += " AND space = ?"
        params.append(space)
    sql += " ORDER BY id"
    with db() as conn:
        return jsonify({"pins": query_all(conn, sql, params)})


@api.post("/sites/<int:site_id>/pins")
def create_pin(site_id: int):
    payload = request.get_json(silent=True) or {}
    label = (payload.get("label") or "").strip()
    if not label:
        return error("Pin label is required.", 400)
    if payload.get("x") is None or payload.get("y") is None:
        return error("Pin coordinates are required.", 400)
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        cursor = conn.execute(
            """
            INSERT INTO map_pins (site_id, label, pin_type, x, y, z, space, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                site_id,
                label,
                payload.get("pin_type") or "inspection",
                float(payload["x"]),
                float(payload["y"]),
                None if payload.get("z") is None else float(payload["z"]),
                payload.get("space") or "map2d",
                payload.get("notes") or "",
                utcnow(),
            ),
        )
        pin = query_one(conn, "SELECT * FROM map_pins WHERE id = ?", (cursor.lastrowid,))
        log_activity(conn, "pin_created", f"Added pin {label}.", site_id=site_id, payload={"pin_id": pin["id"], "x": pin["x"], "y": pin["y"]})
    return jsonify(pin), 201


@api.delete("/pins/<int:pin_id>")
def delete_pin(pin_id: int):
    with db() as conn:
        pin = query_one(conn, "SELECT * FROM map_pins WHERE id = ?", (pin_id,))
        if not pin:
            return error("Pin not found.", 404)
        conn.execute("DELETE FROM map_pins WHERE id = ?", (pin_id,))
        log_activity(conn, "pin_deleted", f"Removed pin {pin['label']}.", site_id=pin["site_id"])
    return jsonify({"deleted": pin_id})


@api.get("/sites/<int:site_id>/access-points")
def list_access_points(site_id: int):
    """Return entrance and exit pins with blocked status based on blocked_entrance zones/changes."""
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        pins = query_all(
            conn,
            "SELECT * FROM map_pins WHERE site_id = ? AND space = 'map2d' AND pin_type IN ('entrance', 'exit') ORDER BY id",
            (site_id,),
        )
        zones = [z for z in load_zones(conn, site_id) if z["zone_type"] == "blocked_entrance"]
        changes = query_all(
            conn,
            "SELECT * FROM survey_changes WHERE site_id = ? AND change_type = 'blocked_entrance' AND status IN ('open', 'reopened_review')",
            (site_id,),
        )
    result = []
    for pin in pins:
        px, py = float(pin["x"]), float(pin["y"])
        reasons = []
        for z in zones:
            poly = z["polygon"]
            if point_in_polygon(px, py, poly) or point_to_polyline_distance((px, py), poly + [poly[0]]) <= 30:
                reasons.append(f"Inside/near blocked entrance zone '{z['name']}'")
        for c in changes:
            if ((float(c["x"]) - px) ** 2 + (float(c["y"]) - py) ** 2) ** 0.5 <= 45:
                reasons.append(f"Survey change: {c['title']}")
        result.append({
            **pin,
            "blocked": bool(reasons),
            "blocked_reason": "; ".join(reasons) if reasons else "",
        })
    return jsonify({"access_points": result})


@api.get("/sites/<int:site_id>/zones")
def list_zones(site_id: int):
    with db() as conn:
        return jsonify({"zones": load_zones(conn, site_id)})


@api.post("/sites/<int:site_id>/zones")
def create_zone(site_id: int):
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    zone_type = payload.get("zone_type") or "restricted"
    polygon = payload.get("polygon") or []
    if not name:
        return error("Zone name is required.", 400)
    if zone_type not in ZONE_TYPES:
        return error("Unknown zone type.", 400)
    try:
        polygon = normalize_points(polygon)
    except (TypeError, ValueError) as exc:
        return error(str(exc), 400)
    if len(polygon) < 3:
        return error("A zone needs at least three points.", 400)
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        cursor = conn.execute(
            "INSERT INTO zones (site_id, name, zone_type, polygon, created_at) VALUES (?, ?, ?, ?, ?)",
            (site_id, name, zone_type, json.dumps(polygon), utcnow()),
        )
        zone = query_one(conn, "SELECT * FROM zones WHERE id = ?", (cursor.lastrowid,))
        log_activity(conn, "zone_created", f"Drew {zone_type} zone {name}.", site_id=site_id, payload={"zone_id": zone["id"], "x": polygon[0][0], "y": polygon[0][1]})
    zone["polygon"] = polygon
    return jsonify(zone), 201


@api.delete("/zones/<int:zone_id>")
def delete_zone(zone_id: int):
    with db() as conn:
        zone = query_one(conn, "SELECT * FROM zones WHERE id = ?", (zone_id,))
        if not zone:
            return error("Zone not found.", 404)
        conn.execute("DELETE FROM zones WHERE id = ?", (zone_id,))
        log_activity(conn, "zone_deleted", f"Removed zone {zone['name']}.", site_id=zone["site_id"])
    return jsonify({"deleted": zone_id})


@api.get("/sites/<int:site_id>/routes")
def list_routes(site_id: int):
    with db() as conn:
        routes = query_all(conn, "SELECT * FROM routes WHERE site_id = ? ORDER BY id", (site_id,))
    for route in routes:
        route["points"] = json.loads(route["points"])
    return jsonify({"routes": routes})


@api.post("/sites/<int:site_id>/routes")
def create_route(site_id: int):
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    points = payload.get("points") or []
    if not name:
        return error("Route name is required.", 400)
    try:
        points = normalize_points(points)
    except (TypeError, ValueError) as exc:
        return error(str(exc), 400)
    if len(points) < 2:
        return error("A route needs at least two points.", 400)
    route_type = payload.get("route_type") or "pedestrian"
    if route_type not in {"truck", "pedestrian"}:
        return error("Route type must be truck or pedestrian.", 400)
    source = payload.get("source") or "surveyor"
    if source not in {"surveyor", "ai"}:
        source = "surveyor"
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        cursor = conn.execute(
            """
            INSERT INTO routes (site_id, inspection_id, name, entrance, destination, points, width, route_type, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                site_id,
                payload.get("inspection_id"),
                name,
                (payload.get("entrance") or "").strip(),
                (payload.get("destination") or "").strip(),
                json.dumps(points),
                float(payload.get("width") or 24),
                route_type,
                source,
                utcnow(),
            ),
        )
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (cursor.lastrowid,))
        log_activity(
            conn,
            "route_created",
            f"Saved {route_type} route {name}.",
            site_id=site_id,
            inspection_id=payload.get("inspection_id"),
            payload={"route_id": route["id"], "route_type": route_type, "source": source},
        )
    route["points"] = points
    return jsonify(route), 201


@api.put("/routes/<int:route_id>")
def update_route(route_id: int):
    payload = request.get_json(silent=True) or {}
    with db() as conn:
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        if not route:
            return error("Route not found.", 404)
        try:
            points = normalize_points(payload.get("points", json.loads(route["points"])))
        except (TypeError, ValueError) as exc:
            return error(str(exc), 400)
        if len(points) < 2:
            return error("A route needs at least two points.", 400)
        name = (payload.get("name") or route["name"]).strip()
        entrance = (payload.get("entrance") if "entrance" in payload else route.get("entrance") or "").strip()
        destination = (payload.get("destination") if "destination" in payload else route.get("destination") or "").strip()
        conn.execute(
            "UPDATE routes SET name = ?, entrance = ?, destination = ?, points = ?, width = ?, inspection_id = ? WHERE id = ?",
            (
                name,
                entrance,
                destination,
                json.dumps(points),
                float(payload.get("width") if payload.get("width") is not None else route["width"]),
                payload.get("inspection_id", route["inspection_id"]),
                route_id,
            ),
        )
        updated = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        log_activity(conn, "route_updated", f"Updated route {name}.", site_id=route["site_id"], payload={"route_id": route_id})
    updated["points"] = json.loads(updated["points"])
    return jsonify(updated)


@api.delete("/routes/<int:route_id>")
def delete_route(route_id: int):
    with db() as conn:
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        if not route:
            return error("Route not found.", 404)
        conn.execute("DELETE FROM routes WHERE id = ?", (route_id,))
        log_activity(conn, "route_deleted", f"Deleted route {route['name']}.", site_id=route["site_id"])
    return jsonify({"deleted": route_id})


@api.post("/routes/<int:route_id>/approve")
def approve_route(route_id: int):
    payload = request.get_json(silent=True) or {}
    status = payload.get("approval_status") or "approved"
    if status not in {"pending", "approved", "rejected", "needs_check"}:
        return error("Approval status must be pending, approved, rejected, or needs_check.", 400)
    approver = (payload.get("approved_by") or "").strip()
    notes = (payload.get("approval_notes") or "").strip()
    if status in {"approved", "rejected"} and not approver:
        return error("Enter the verifier / surveyor name before approving or rejecting a route.", 400)
    now = utcnow() if status != "pending" else None
    with db() as conn:
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        if not route:
            return error("Route not found.", 404)
        conn.execute(
            """
            UPDATE routes
            SET approval_status = ?, approved_by = ?, approval_notes = ?, approved_at = ?
            WHERE id = ?
            """,
            (status, approver, notes, now, route_id),
        )
        updated = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        log_activity(
            conn,
            f"route_{status}",
            f"Route '{route['name']}' marked {status.replace('_', ' ')} by {approver or 'supervisor'}.",
            site_id=route["site_id"],
            payload={"route_id": route_id, "approval_status": status, "approved_by": approver},
        )
    updated["points"] = json.loads(updated["points"])
    return jsonify(updated)


def _tracking_bundle(video_id: int, site_id: int):
    with db() as conn:
        video = query_one(conn, "SELECT * FROM videos WHERE id = ? AND site_id = ?", (video_id, site_id))
        if not video:
            return None, None, None, "Video not found on this site."
        job = latest_job(video)
        site_map = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        zones = load_zones(conn, site_id)
    if not job:
        return None, None, None, "Analyse the drone video before comparing it with the map."
    tracking = read_json(job.get("tracking_path"))
    if not tracking:
        return None, None, None, "Tracking results are missing. Run analysis again."
    return tracking, _public_map(site_map), zones, None


@api.post("/sites/<int:site_id>/evaluate")
def evaluate(site_id: int):
    payload = request.get_json(silent=True) or {}
    video_id = payload.get("video_id")
    if not video_id:
        return error("Select a video to evaluate.", 400)
    tracking, site_map, zones, problem = _tracking_bundle(video_id, site_id)
    if problem:
        return error(problem, 400)
    transform, coord_mode = map_transform(site_map, tracking)
    events = evaluate_zones(tracking["tracks"], zones, transform)
    with db() as conn:
        job_id = tracking["job_id"]
        conn.execute(
            """
            DELETE FROM hazard_events
            WHERE job_id = ? AND status = 'open' AND event_type LIKE 'zone_%'
            """,
            (job_id,),
        )
        for event in events:
            conn.execute(
                """
                INSERT INTO hazard_events (
                    site_id, video_id, job_id, track_id, event_type, class_name,
                    timestamp, end_timestamp, x, y, status, details, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
                """,
                (
                    site_id,
                    video_id,
                    job_id,
                    event["track_id"],
                    event["event_type"],
                    event["class_name"],
                    event["timestamp"],
                    event["end_timestamp"],
                    event["x"],
                    event["y"],
                    json.dumps(event["details"] | {"zone_id": event["zone_id"], "zone_name": event["zone_name"], "duration_sec": event["duration_sec"]}),
                    utcnow(),
                ),
            )
        log_activity(
            conn,
            "zones_evaluated",
            f"Compared tracks with {len(zones)} zones and flagged {len(events)} entries for review.",
            site_id=site_id,
            video_id=video_id,
            payload={"events": len(events), "coordinate_system": coord_mode},
        )
    return jsonify({"events": events, "coordinate_system": coord_mode})


@api.post("/routes/compare")
def compare():
    payload = request.get_json(silent=True) or {}
    site_id = payload.get("site_id")
    video_id = payload.get("video_id")
    route_ids = payload.get("route_ids") or []
    if not site_id or not video_id:
        return error("Site and video are required.", 400)
    tracking, site_map, zones, problem = _tracking_bundle(video_id, site_id)
    if problem:
        return error(problem, 400)
    transform, coord_mode = map_transform(site_map, tracking)
    with db() as conn:
        if route_ids:
            placeholders = ",".join("?" * len(route_ids))
            routes = query_all(
                conn,
                f"SELECT * FROM routes WHERE site_id = ? AND id IN ({placeholders})",
                (site_id, *route_ids),
            )
            if len(routes) != len(set(route_ids)):
                return error("One or more routes do not belong to this site.", 400)
        else:
            routes = query_all(conn, "SELECT * FROM routes WHERE site_id = ? ORDER BY id", (site_id,))
            route_ids = [r["id"] for r in routes]
        pins = query_all(conn, "SELECT * FROM map_pins WHERE site_id = ? AND space = 'map2d'", (site_id,))
        survey_changes = query_all(
            conn,
            "SELECT * FROM survey_changes WHERE site_id = ? AND status IN ('open', 'reopened_review')",
            (site_id,),
        )
    if not routes:
        return error("Draw and save at least one route before comparing.", 400)
    for route in routes:
        route["points"] = json.loads(route["points"])
    proximity = [e for e in tracking.get("events") or [] if e.get("event_type") == "potential_proximity"]
    meters_per_pixel = site_map.get("meters_per_pixel") if site_map else None
    results = compare_routes(
        tracking["tracks"],
        routes,
        zones,
        transform,
        proximity,
        pins=pins,
        meters_per_pixel=meters_per_pixel,
        survey_changes=survey_changes,
    )
    results["coordinate_mode"] = coord_mode
    results["meters_per_pixel"] = meters_per_pixel
    if coord_mode.startswith("uncalibrated"):
        results["calibration_note"] = (
            "Aerial image is not calibrated with 4 point pairs yet; tracks were proportionally scaled to the aerial "
            "image dimensions as an estimate. Add 4 calibration pairs on Site Map for perspective accuracy."
        )
    with db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO route_comparisons (site_id, inspection_id, video_id, job_id, results, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                site_id,
                payload.get("inspection_id"),
                video_id,
                tracking.get("job_id"),
                json.dumps(results),
                utcnow(),
            ),
        )
        saved = query_one(conn, "SELECT * FROM route_comparisons WHERE id = ?", (cursor.lastrowid,))
        log_activity(
            conn,
            "routes_compared",
            f"Compared {len(routes)} walking routes with observed tracks.",
            site_id=site_id,
            video_id=video_id,
            inspection_id=payload.get("inspection_id"),
            payload={"comparison_id": saved["id"], "route_ids": route_ids},
        )
    saved["results"] = results
    return jsonify(saved)


@api.get("/hazards")
def list_hazards():
    site_id = request.args.get("site_id", type=int)
    video_id = request.args.get("video_id", type=int)
    sql = "SELECT * FROM hazard_events WHERE 1 = 1"
    params = []
    if site_id:
        sql += " AND site_id = ?"
        params.append(site_id)
    if video_id:
        sql += " AND video_id = ?"
        params.append(video_id)
    sql += " ORDER BY id DESC"
    with db() as conn:
        hazards = query_all(conn, sql, params)
    for hazard in hazards:
        try:
            hazard["details"] = json.loads(hazard["details"] or "{}")
        except json.JSONDecodeError:
            hazard["details"] = {}
    return jsonify({"hazards": hazards})


@api.put("/hazards/<int:hazard_id>")
def update_hazard(hazard_id: int):
    payload = request.get_json(silent=True) or {}
    status = payload.get("status")
    if status not in {"open", "confirmed", "dismissed"}:
        return error("Status must be open, confirmed or dismissed.", 400)
    with db() as conn:
        hazard = query_one(conn, "SELECT * FROM hazard_events WHERE id = ?", (hazard_id,))
        if not hazard:
            return error("Event not found.", 404)
        conn.execute(
            "UPDATE hazard_events SET status = ?, notes = ? WHERE id = ?",
            (status, payload.get("notes", hazard["notes"]), hazard_id),
        )
        updated = query_one(conn, "SELECT * FROM hazard_events WHERE id = ?", (hazard_id,))
        log_activity(
            conn,
            "hazard_reviewed",
            f"Marked event {hazard_id} as {status}.",
            site_id=hazard["site_id"],
            video_id=hazard["video_id"],
            inspection_id=hazard["inspection_id"],
            payload={"hazard_id": hazard_id, "status": status, "timestamp": hazard["timestamp"]},
        )
    try:
        updated["details"] = json.loads(updated["details"] or "{}")
    except json.JSONDecodeError:
        updated["details"] = {}
    return jsonify(updated)


@api.post("/sites/<int:site_id>/model")
def upload_model(site_id: int):
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return error("Choose a GLB, GLTF or OBJ model.", 400)
    extension = Path(secure_filename(upload.filename)).suffix.lower()
    if extension not in ALLOWED_MODEL_EXTENSIONS:
        return error("Upload a .glb, .gltf or .obj model exported from OpenDroneMap or similar.", 400)
    stored = uploads_dir() / "models3d" / f"site-{site_id}{extension}"
    if stored.exists():
        stored.unlink()
    stored.parent.mkdir(parents=True, exist_ok=True)
    upload.save(stored)
    now = utcnow()
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        existing = query_one(conn, "SELECT id FROM site_maps WHERE site_id = ?", (site_id,))
        if existing:
            conn.execute(
                "UPDATE site_maps SET model_path = ?, model_name = ?, updated_at = ? WHERE site_id = ?",
                (str(stored), upload.filename, now, site_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO site_maps (site_id, model_path, model_name, coordinate_mode, updated_at)
                VALUES (?, ?, ?, 'aerial_pixels', ?)
                """,
                (site_id, str(stored), upload.filename, now),
            )
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        log_activity(conn, "model_uploaded", f"Uploaded 3D model {upload.filename}.", site_id=site_id)
    return jsonify({"map": _public_map(row)})


@api.get("/sites/<int:site_id>/model")
def download_model(site_id: int):
    with db() as conn:
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
    if not row or not row.get("model_path"):
        return error("No 3D model has been uploaded for this site.", 404)
    path = within(uploads_dir(), Path(row["model_path"]))
    return send_file(path, conditional=True, download_name=row.get("model_name") or path.name)


@api.delete("/sites/<int:site_id>/model")
def delete_model(site_id: int):
    import shutil

    with db() as conn:
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        if not row or not row.get("model_path"):
            return error("No 3D model to remove.", 404)
        path = Path(row["model_path"])
        if path.exists():
            path.unlink()
        recon_dir = uploads_dir() / "models3d" / f"site-{site_id}-recon"
        if recon_dir.exists():
            shutil.rmtree(recon_dir, ignore_errors=True)
        conn.execute("UPDATE site_maps SET model_path = NULL, model_name = NULL WHERE site_id = ?", (site_id,))
    return jsonify({"deleted": True})


@api.get("/sites/<int:site_id>/reconstruction")
def get_reconstruction(site_id: int):
    stages_path = uploads_dir() / "models3d" / f"site-{site_id}-recon" / "stages.json"
    if not stages_path.exists():
        return jsonify({"reconstruction": None})
    return jsonify({"reconstruction": json.loads(stages_path.read_text(encoding="utf-8"))})


@api.get("/sites/<int:site_id>/reconstruction/texture")
def get_reconstruction_texture(site_id: int):
    tex_path = uploads_dir() / "models3d" / f"site-{site_id}-recon" / "texture.jpg"
    if not tex_path.exists():
        return error("No reconstruction texture is stored for this site.", 404)
    return send_file(within(uploads_dir(), tex_path), mimetype="image/jpeg")


@api.post("/sites/<int:site_id>/reconstruct")
def reconstruct_site_model(site_id: int):
    import shutil

    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)

    recon_dir = uploads_dir() / "models3d" / f"site-{site_id}-recon"
    if recon_dir.exists():
        shutil.rmtree(recon_dir, ignore_errors=True)
    input_dir = recon_dir / "inputs"
    input_dir.mkdir(parents=True, exist_ok=True)

    image_paths: list[Path] = []
    source_label = "Uploaded site photos"

    uploaded_files = [f for f in request.files.getlist("files") if f and f.filename]
    if uploaded_files:
        for idx, upload in enumerate(uploaded_files):
            ext = Path(secure_filename(upload.filename)).suffix.lower() or ".jpg"
            if ext not in ALLOWED_IMAGE_EXTENSIONS:
                return error("Reconstruction photos must be JPG, PNG, WEBP or BMP.", 400)
            target = input_dir / f"view_{idx:02d}{ext}"
            upload.save(target)
            image_paths.append(target)
        source_label = f"{len(image_paths)} uploaded site photos"
    else:
        payload = request.get_json(silent=True) or request.form.to_dict() or {}
        video_id = payload.get("video_id")
        if video_id:
            with db() as conn:
                video = query_one(conn, "SELECT * FROM videos WHERE id = ? AND site_id = ?", (int(video_id), site_id))
            if not video:
                return error("Selected video does not belong to this site.", 404)
            try:
                image_paths = extract_video_keyframes(Path(video["path"]), input_dir, num_frames=int(payload.get("num_frames") or 5))
            except ValueError as exc:
                return error(str(exc), 400)
            source_label = f"Video frames: {video['original_name']}"
        else:
            return error("Upload at least 2 overlapping photos or select a drone video to reconstruct.", 400)

    try:
        built = reconstruct_from_images(image_paths, recon_dir, site_id, source_label=source_label)
    except ValueError as exc:
        shutil.rmtree(recon_dir, ignore_errors=True)
        return error(str(exc), 400)

    now = utcnow()
    model_name = f"site_{site_id}_photogrammetry.obj"
    with db() as conn:
        existing = query_one(conn, "SELECT id FROM site_maps WHERE site_id = ?", (site_id,))
        if existing:
            conn.execute(
                "UPDATE site_maps SET model_path = ?, model_name = ?, updated_at = ? WHERE site_id = ?",
                (built["obj_path"], model_name, now, site_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO site_maps (site_id, model_path, model_name, coordinate_mode, updated_at)
                VALUES (?, ?, ?, 'aerial_pixels', ?)
                """,
                (site_id, built["obj_path"], model_name, now),
            )
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        steps = built["stages"]["steps"]
        log_activity(
            conn,
            "model_reconstructed",
            (
                f"Reconstructed 3D site model ({steps['sfm']['sparse_point_count']} sparse SfM points, "
                f"{steps['mvs']['dense_point_count']} dense MVS points, {steps['mesh']['triangle_count']} mesh triangles)."
            ),
            site_id=site_id,
            payload={"source": source_label, "steps": steps},
        )
    ortho_src = recon_dir / "orthomosaic.jpg"
    if ortho_src.exists() and built["stages"].get("orthomosaic"):
        ortho_dir = uploads_dir() / "models3d" / f"site-{site_id}-ortho"
        ortho_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ortho_src, ortho_dir / "orthomosaic.jpg")
        ortho_meta = {
            **built["stages"]["orthomosaic"],
            "source_name": source_label,
            "source_kind": "photogrammetry",
            "created_at": now,
            "url": f"/api/sites/{site_id}/orthomosaic/image?v={''.join(ch for ch in now if ch.isalnum())}",
        }
        (ortho_dir / "orthomosaic.json").write_text(json.dumps(ortho_meta), encoding="utf-8")
    return jsonify({"map": _public_map(row), "reconstruction": built["stages"]}), 201


def _ortho_dir(site_id: int) -> Path:
    return uploads_dir() / "models3d" / f"site-{site_id}-ortho"


def _save_orthomosaic_image(upload, dest_jpg: Path) -> tuple[int, int]:
    tmp_path = dest_jpg.parent / f"raw-{uuid.uuid4().hex}{Path(secure_filename(upload.filename)).suffix.lower() or '.img'}"
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    upload.save(tmp_path)
    try:
        with Image.open(tmp_path) as img:
            rgb = img.convert("RGB")
            w, h = rgb.size
            rgb.save(dest_jpg, format="JPEG", quality=92)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()
    return w, h


@api.get("/sites/<int:site_id>/orthomosaic")
def get_orthomosaic(site_id: int):
    meta_path = _ortho_dir(site_id) / "orthomosaic.json"
    img_path = _ortho_dir(site_id) / "orthomosaic.jpg"
    if not meta_path.exists() or not img_path.exists():
        return jsonify({"orthomosaic": None})
    return jsonify({"orthomosaic": json.loads(meta_path.read_text(encoding="utf-8"))})


@api.get("/sites/<int:site_id>/orthomosaic/image")
def get_orthomosaic_image(site_id: int):
    img_path = _ortho_dir(site_id) / "orthomosaic.jpg"
    if not img_path.exists():
        recon_img = uploads_dir() / "models3d" / f"site-{site_id}-recon" / "orthomosaic.jpg"
        if recon_img.exists():
            return send_file(within(uploads_dir(), recon_img), mimetype="image/jpeg")
        return error("No orthomosaic has been generated or uploaded for this site.", 404)
    return send_file(within(uploads_dir(), img_path), mimetype="image/jpeg")


@api.post("/sites/<int:site_id>/orthomosaic")
def create_or_upload_orthomosaic(site_id: int):
    import shutil

    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)

    ortho_dir = _ortho_dir(site_id)
    ortho_dir.mkdir(parents=True, exist_ok=True)
    ortho_jpg = ortho_dir / "orthomosaic.jpg"
    now = utcnow()
    ver = "".join(ch for ch in now if ch.isalnum()) or "1"

    single_file = request.files.get("file")
    multi_files = [f for f in request.files.getlist("files") if f and f.filename]

    if single_file and single_file.filename:
        ext = Path(secure_filename(single_file.filename)).suffix.lower()
        if ext not in (ALLOWED_IMAGE_EXTENSIONS | {".tif", ".tiff"}):
            return error("Orthomosaic must be PNG, JPG, WEBP, BMP, or GeoTIFF (.tif/.tiff).", 400)
        try:
            w, h = _save_orthomosaic_image(single_file, ortho_jpg)
        except Exception as exc:
            return error(f"Could not read orthomosaic image: {exc}", 400)
        meta = {
            "url": f"/api/sites/{site_id}/orthomosaic/image?v={ver}",
            "width": w,
            "height": h,
            "views_stitched": 1,
            "method": "uploaded_orthomosaic",
            "source_kind": "opendronemap" if "odm" in single_file.filename.lower() or ext in {".tif", ".tiff"} else "upload",
            "source_name": single_file.filename,
            "created_at": now,
        }
    else:
        work_dir = ortho_dir / "inputs"
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True, exist_ok=True)
        image_paths: list[Path] = []
        source_name = ""
        if multi_files:
            for idx, up in enumerate(multi_files):
                ext = Path(secure_filename(up.filename)).suffix.lower() or ".jpg"
                if ext not in ALLOWED_IMAGE_EXTENSIONS:
                    return error("Stitching photos must be JPG, PNG, WEBP or BMP.", 400)
                target = work_dir / f"ortho_{idx:02d}{ext}"
                up.save(target)
                image_paths.append(target)
            source_name = f"{len(image_paths)} stitched drone photos"
        else:
            payload = request.get_json(silent=True) or request.form.to_dict() or {}
            video_id = payload.get("video_id")
            if not video_id:
                return error("Upload an orthomosaic file, 2+ overlapping photos, or select a drone video.", 400)
            with db() as conn:
                video = query_one(conn, "SELECT * FROM videos WHERE id = ? AND site_id = ?", (int(video_id), site_id))
            if not video:
                return error("Selected video does not belong to this site.", 404)
            try:
                image_paths = extract_video_keyframes(Path(video["path"]), work_dir, num_frames=int(payload.get("num_frames") or 5))
            except ValueError as exc:
                return error(str(exc), 400)
            source_name = f"Stitched from video: {video['original_name']}"

        try:
            built = build_orthomosaic(image_paths, ortho_jpg)
        except ValueError as exc:
            return error(str(exc), 400)
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

        meta = {
            "url": f"/api/sites/{site_id}/orthomosaic/image?v={ver}",
            "width": built["width"],
            "height": built["height"],
            "views_stitched": built["views_stitched"],
            "method": built["method"],
            "source_kind": "stitched",
            "source_name": source_name,
            "created_at": now,
        }

    (ortho_dir / "orthomosaic.json").write_text(json.dumps(meta), encoding="utf-8")
    with db() as conn:
        log_activity(
            conn,
            "orthomosaic_saved",
            f"Saved orthomosaic ({meta['width']}x{meta['height']}, {meta['source_name']}).",
            site_id=site_id,
            payload=meta,
        )
    return jsonify({"orthomosaic": meta}), 201


@api.post("/sites/<int:site_id>/orthomosaic/apply-to-map")
def apply_orthomosaic_to_map(site_id: int):
    import shutil

    ortho_jpg = _ortho_dir(site_id) / "orthomosaic.jpg"
    meta_path = _ortho_dir(site_id) / "orthomosaic.json"
    if not ortho_jpg.exists():
        return error("Generate or upload an orthomosaic first.", 404)
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    stored = uploads_dir() / "maps" / f"site-{site_id}-ortho-{uuid.uuid4().hex[:10]}.jpg"
    stored.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ortho_jpg, stored)
    with Image.open(stored) as image:
        width, height = image.size
    now = utcnow()
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        next_ver = conn.execute(
            "SELECT COALESCE(MAX(version_num), 0) + 1 FROM site_surveys WHERE site_id = ?", (site_id,)
        ).fetchone()[0]
        label = f"Orthomosaic v{next_ver}"
        survey_cur = conn.execute(
            """
            INSERT INTO site_surveys (
                site_id, version_num, label, source_type, source_name, capture_date,
                image_path, width, height, coordinate_mode, notes, created_at
            ) VALUES (?, ?, ?, 'orthomosaic', ?, '', ?, ?, ?, 'aerial_pixels', ?, ?)
            """,
            (
                site_id,
                next_ver,
                label,
                meta.get("source_name") or "Orthomosaic",
                str(stored),
                width,
                height,
                f"Applied from 3D Visualization orthomosaic ({meta.get('method', 'orthomosaic')})",
                now,
            ),
        )
        survey_id = survey_cur.lastrowid
        existing = query_one(conn, "SELECT id FROM site_maps WHERE site_id = ?", (site_id,))
        if existing:
            conn.execute(
                """
                UPDATE site_maps
                SET image_path = ?, width = ?, height = ?, coordinate_mode = 'aerial_pixels',
                    homography = NULL, calibration_points = NULL, source_video_id = NULL,
                    current_survey_id = ?, version_num = ?, updated_at = ?
                WHERE site_id = ?
                """,
                (str(stored), width, height, survey_id, next_ver, now, site_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO site_maps (
                    site_id, image_path, width, height, coordinate_mode,
                    current_survey_id, version_num, updated_at
                ) VALUES (?, ?, ?, ?, 'aerial_pixels', ?, ?, ?)
                """,
                (site_id, str(stored), width, height, survey_id, next_ver, now),
            )
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        log_activity(
            conn,
            "orthomosaic_applied_to_map",
            f"Set site aerial map to {label}.",
            site_id=site_id,
            payload={"survey_id": survey_id, "version_num": next_ver},
        )
    return jsonify({"map": _public_map(row), "survey_id": survey_id})


@api.post("/sites/<int:site_id>/odm-import")
def import_opendronemap_outputs(site_id: int):
    """Import OpenDroneMap outputs (odm_textured_model .glb/.gltf/.obj and/or odm_orthophoto)."""
    import shutil

    mesh_file = request.files.get("mesh")
    ortho_file = request.files.get("orthophoto")
    if (not mesh_file or not mesh_file.filename) and (not ortho_file or not ortho_file.filename):
        return error("Choose an OpenDroneMap 3D mesh (.glb/.gltf/.obj) and/or orthophoto (.png/.jpg/.tif).", 400)

    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)

    now = utcnow()
    ver = "".join(ch for ch in now if ch.isalnum()) or "1"
    ortho_meta = None

    if mesh_file and mesh_file.filename:
        ext = Path(secure_filename(mesh_file.filename)).suffix.lower()
        if ext not in ALLOWED_MODEL_EXTENSIONS:
            return error("OpenDroneMap 3D mesh must be .glb, .gltf, or .obj.", 400)
        stored = uploads_dir() / "models3d" / f"site-{site_id}{ext}"
        stored.parent.mkdir(parents=True, exist_ok=True)
        if stored.exists():
            stored.unlink()
        recon_dir = uploads_dir() / "models3d" / f"site-{site_id}-recon"
        if recon_dir.exists():
            shutil.rmtree(recon_dir, ignore_errors=True)
        mesh_file.save(stored)
        with db() as conn:
            existing = query_one(conn, "SELECT id FROM site_maps WHERE site_id = ?", (site_id,))
            if existing:
                conn.execute(
                    "UPDATE site_maps SET model_path = ?, model_name = ?, updated_at = ? WHERE site_id = ?",
                    (str(stored), mesh_file.filename, now, site_id),
                )
            else:
                conn.execute(
                    "INSERT INTO site_maps (site_id, model_path, model_name, coordinate_mode, updated_at) VALUES (?, ?, ?, 'aerial_pixels', ?)",
                    (site_id, str(stored), mesh_file.filename, now),
                )

    if ortho_file and ortho_file.filename:
        ext = Path(secure_filename(ortho_file.filename)).suffix.lower()
        if ext not in (ALLOWED_IMAGE_EXTENSIONS | {".tif", ".tiff"}):
            return error("OpenDroneMap orthophoto must be PNG, JPG, WEBP, BMP, or GeoTIFF (.tif/.tiff).", 400)
        ortho_dir = _ortho_dir(site_id)
        ortho_jpg = ortho_dir / "orthomosaic.jpg"
        try:
            w, h = _save_orthomosaic_image(ortho_file, ortho_jpg)
        except Exception as exc:
            return error(f"Could not read OpenDroneMap orthophoto: {exc}", 400)
        ortho_meta = {
            "url": f"/api/sites/{site_id}/orthomosaic/image?v={ver}",
            "width": w,
            "height": h,
            "views_stitched": 1,
            "method": "opendronemap_orthophoto",
            "source_kind": "opendronemap",
            "source_name": ortho_file.filename,
            "created_at": now,
        }
        (ortho_dir / "orthomosaic.json").write_text(json.dumps(ortho_meta), encoding="utf-8")

    with db() as conn:
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        log_activity(
            conn,
            "odm_imported",
            f"Imported OpenDroneMap assets (mesh: {mesh_file.filename if mesh_file and mesh_file.filename else '—'}, orthophoto: {ortho_file.filename if ortho_file and ortho_file.filename else '—'}).",
            site_id=site_id,
        )
    return jsonify({"map": _public_map(row), "orthomosaic": ortho_meta}), 201


# --- Survey versions & side-by-side comparison ---

CHANGE_TYPES = {"new_obstruction", "moved_equipment", "blocked_entrance", "ground_disturbance", "other"}


@api.get("/sites/<int:site_id>/ai-survey")
def get_ai_survey(site_id: int):
    video_id_raw = request.args.get("video_id")
    survey_id = request.args.get("survey_id", type=int)
    use_image_only = video_id_raw == "image"
    video_id = int(video_id_raw) if (video_id_raw and video_id_raw.isdigit()) else None

    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        site_map = _public_map(query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,)))
        survey = (
            query_one(conn, "SELECT * FROM site_surveys WHERE id = ? AND site_id = ?", (survey_id, site_id))
            if survey_id
            else query_one(conn, "SELECT * FROM site_surveys WHERE site_id = ? ORDER BY version_num DESC, id DESC LIMIT 1", (site_id,))
        )
        zones = load_zones(conn, site_id)
        routes = query_all(conn, "SELECT * FROM routes WHERE site_id = ? ORDER BY id", (site_id,))
        pins = query_all(conn, "SELECT * FROM map_pins WHERE site_id = ? AND space = 'map2d'", (site_id,))
        survey_changes = query_all(
            conn,
            "SELECT * FROM survey_changes WHERE site_id = ? AND status IN ('open', 'reopened_review')",
            (site_id,),
        )
        video = None
        if not use_image_only:
            if video_id:
                video = query_one(conn, "SELECT * FROM videos WHERE id = ? AND site_id = ?", (video_id, site_id))
            if not video:
                video = query_one(
                    conn,
                    "SELECT * FROM videos WHERE site_id = ? AND status = 'analysed' ORDER BY id DESC LIMIT 1",
                    (site_id,),
                )
        job = latest_job(video) if video else None

    for route in routes:
        route["points"] = json.loads(route["points"])

    tracking = read_json(job.get("tracking_path")) if job else None
    tracks = tracking.get("tracks") or [] if tracking else []
    proximity = [e for e in (tracking.get("events") or []) if e.get("event_type") == "potential_proximity"] if tracking else []
    transform, coord_mode = map_transform(site_map, tracking) if tracking else (identity, (site_map or {}).get("coordinate_mode") or "aerial_pixels")
    meters_per_pixel = site_map.get("meters_per_pixel") if site_map else None

    image_detections = []
    img_path = (survey or {}).get("image_path") or (site_map or {}).get("image_path")
    if img_path and Path(img_path).exists():
        try:
            from services.object_detector import detect_image_objects

            image_detections = detect_image_objects(img_path, conf=0.20)
        except Exception:
            image_detections = []

    map_w = (survey or {}).get("width") or (site_map or {}).get("width")
    map_h = (survey or {}).get("height") or (site_map or {}).get("height")

    result = build_ai_survey(
        tracks,
        routes,
        zones,
        transform,
        proximity,
        pins=pins,
        meters_per_pixel=meters_per_pixel,
        survey_changes=survey_changes,
        map_width=map_w,
        map_height=map_h,
        image_detections=[] if tracks else image_detections,
    )
    result["coordinate_mode"] = coord_mode
    result["meters_per_pixel"] = meters_per_pixel
    result["video_id"] = video["id"] if video else None
    result["video_name"] = video["original_name"] if video else None
    result["tracking_width"] = tracking.get("width") if tracking else None
    result["tracking_height"] = tracking.get("height") if tracking else None
    result["tracks"] = tracks
    result["image_detections"] = image_detections
    return jsonify(result)


@api.get("/sites/<int:site_id>/surveys")
def list_surveys(site_id: int):
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        surveys = query_all(
            conn,
            """
            SELECT s.*, v.original_name AS video_name, v.source AS video_source,
                   v.capture_date AS video_capture_date, v.created_at AS video_uploaded_at
            FROM site_surveys s
            LEFT JOIN videos v ON v.id = s.video_id
            WHERE s.site_id = ?
            ORDER BY s.version_num DESC, s.id DESC
            """,
            (site_id,),
        )
    for item in surveys:
        item["image_url"] = f"/api/surveys/{item['id']}/image"
    return jsonify({"surveys": surveys})


@api.get("/surveys/<int:survey_id>/image")
def survey_image(survey_id: int):
    with db() as conn:
        survey = query_one(conn, "SELECT * FROM site_surveys WHERE id = ?", (survey_id,))
    if not survey or not survey.get("image_path"):
        return error("Survey image not found.", 404)
    path = within(uploads_dir(), Path(survey["image_path"]))
    if not path.exists():
        return error("Survey image file is missing from disk.", 404)
    return send_file(path, conditional=True)


@api.get("/sites/<int:site_id>/survey-changes")
def list_survey_changes(site_id: int):
    with db() as conn:
        changes = query_all(
            conn,
            """
            SELECT c.*, r.name AS route_name, i.name AS inspection_name,
                   os.label AS older_label, ns.label AS newer_label
            FROM survey_changes c
            LEFT JOIN routes r ON r.id = c.route_id
            LEFT JOIN inspections i ON i.id = c.inspection_id
            LEFT JOIN site_surveys os ON os.id = c.older_survey_id
            LEFT JOIN site_surveys ns ON ns.id = c.newer_survey_id
            WHERE c.site_id = ?
            ORDER BY c.id DESC
            """,
            (site_id,),
        )
    return jsonify({"changes": changes})


@api.post("/sites/<int:site_id>/survey-changes")
def create_survey_change(site_id: int):
    payload = request.get_json(silent=True) or {}
    older_id = payload.get("older_survey_id")
    newer_id = payload.get("newer_survey_id")
    title = (payload.get("title") or "").strip()
    change_type = payload.get("change_type") or "new_obstruction"
    if not older_id or not newer_id:
        return error("Select both a previous survey and a newer survey.", 400)
    if not title:
        return error("Enter a short title describing the site change.", 400)
    if change_type not in CHANGE_TYPES:
        return error("Unknown change type.", 400)
    if payload.get("x") is None or payload.get("y") is None:
        return error("Click a location on the survey image to pin the change.", 400)

    with db() as conn:
        older = query_one(conn, "SELECT * FROM site_surveys WHERE id = ? AND site_id = ?", (older_id, site_id))
        newer = query_one(conn, "SELECT * FROM site_surveys WHERE id = ? AND site_id = ?", (newer_id, site_id))
        if not older or not newer:
            return error("Selected surveys must belong to this site.", 404)
        cursor = conn.execute(
            """
            INSERT INTO survey_changes (
                site_id, older_survey_id, newer_survey_id, inspection_id, route_id,
                change_type, title, description, x, y, side, status, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (
                site_id,
                older_id,
                newer_id,
                payload.get("inspection_id") or None,
                payload.get("route_id") or None,
                change_type,
                title,
                (payload.get("description") or "").strip(),
                float(payload["x"]),
                float(payload["y"]),
                payload.get("side") or "newer",
                (payload.get("created_by") or "").strip(),
                utcnow(),
            ),
        )
        change_id = cursor.lastrowid
        change = query_one(conn, "SELECT * FROM survey_changes WHERE id = ?", (change_id,))
        log_activity(
            conn,
            "survey_change_pinned",
            f"Pinned site change '{title}' ({change_type.replace('_', ' ')}).",
            site_id=site_id,
            inspection_id=payload.get("inspection_id") or None,
            payload={
                "change_id": change_id,
                "survey_id": newer_id,
                "route_id": payload.get("route_id") or None,
                "x": float(payload["x"]),
                "y": float(payload["y"]),
            },
        )
    if payload.get("confirm_reopen"):
        return _confirm_and_reopen(change_id, payload.get("inspection_id"), payload.get("route_id"))
    return jsonify(change), 201


def _confirm_and_reopen(change_id: int, override_inspection_id=None, override_route_id=None):
    now = utcnow()
    with db() as conn:
        change = query_one(conn, "SELECT * FROM survey_changes WHERE id = ?", (change_id,))
        if not change:
            return error("Survey change not found.", 404)
        site_id = change["site_id"]
        route_id = override_route_id or change.get("route_id")
        target_inspection_id = override_inspection_id or change.get("inspection_id")

        inspections_to_reopen = []
        if target_inspection_id:
            insp = query_one(conn, "SELECT * FROM inspections WHERE id = ? AND site_id = ?", (target_inspection_id, site_id))
            if insp:
                inspections_to_reopen.append(insp)
        elif route_id:
            inspections_to_reopen = query_all(
                conn,
                """
                SELECT DISTINCT i.* FROM inspections i
                LEFT JOIN decisions d ON d.inspection_id = i.id
                LEFT JOIN routes r ON r.inspection_id = i.id
                WHERE i.site_id = ? AND (d.route_id = ? OR r.id = ? OR i.status = 'reviewed')
                """,
                (site_id, route_id, route_id),
            )
        else:
            inspections_to_reopen = query_all(
                conn,
                "SELECT * FROM inspections WHERE site_id = ? AND status = 'reviewed'",
                (site_id,),
            )

        reopened_ids = []
        reopened_checks = 0
        for insp in inspections_to_reopen:
            prev_decision = query_one(
                conn,
                "SELECT id, decision, supervisor_name, created_at FROM decisions WHERE inspection_id = ? ORDER BY id DESC LIMIT 1",
                (insp["id"],),
            )
            # Mark inspection for review again while preserving earlier decisions intact.
            conn.execute(
                "UPDATE inspections SET status = 'needs_ground_verification' WHERE id = ?",
                (insp["id"],),
            )
            reopened_ids.append(insp["id"])

            # Reopen existing verified route checks if present, and add a dedicated change re-check.
            existing_route_checks = query_all(
                conn,
                "SELECT id FROM ground_checks WHERE inspection_id = ? AND status = 'verified'",
                (insp["id"],),
            )
            for chk in existing_route_checks:
                conn.execute(
                    "UPDATE ground_checks SET status = 'pending', notes = ? WHERE id = ?",
                    (f"Reopened due to confirmed site change: {change['title']}", chk["id"]),
                )
                reopened_checks += 1

            conn.execute(
                """
                INSERT INTO ground_checks (
                    inspection_id, description, assignee, priority, due_date, status, notes, requires_physical, created_at
                ) VALUES (?, ?, '', 'high', '', 'pending', ?, 1, ?)
                """,
                (
                    insp["id"],
                    f"Re-verify affected route after confirmed site change: {change['title']}",
                    change.get("description") or f"Pinned on survey #{change['newer_survey_id']}",
                    now,
                ),
            )
            reopened_checks += 1

            log_activity(
                conn,
                "inspection_reopened",
                f"Reopened inspection '{insp['name']}' for review due to confirmed site change '{change['title']}'. Earlier decision preserved.",
                site_id=site_id,
                video_id=insp.get("video_id"),
                inspection_id=insp["id"],
                payload={
                    "change_id": change_id,
                    "route_id": route_id,
                    "survey_id": change["newer_survey_id"],
                    "x": change["x"],
                    "y": change["y"],
                    "preserved_decision_id": prev_decision["id"] if prev_decision else None,
                    "preserved_decision": prev_decision["decision"] if prev_decision else None,
                },
            )

        conn.execute(
            "UPDATE survey_changes SET status = 'reopened_review', reopened_at = ?, route_id = COALESCE(?, route_id), inspection_id = COALESCE(?, inspection_id) WHERE id = ?",
            (now, route_id, target_inspection_id, change_id),
        )
        updated = query_one(conn, "SELECT * FROM survey_changes WHERE id = ?", (change_id,))
    return jsonify({"change": updated, "reopened_inspections": reopened_ids, "reopened_checks": reopened_checks}), 200


@api.post("/survey-changes/<int:change_id>/confirm-reopen")
def confirm_reopen_change(change_id: int):
    payload = request.get_json(silent=True) or {}
    return _confirm_and_reopen(change_id, payload.get("inspection_id"), payload.get("route_id"))


@api.delete("/survey-changes/<int:change_id>")
def delete_survey_change(change_id: int):
    with db() as conn:
        change = query_one(conn, "SELECT * FROM survey_changes WHERE id = ?", (change_id,))
        if not change:
            return error("Survey change not found.", 404)
        conn.execute("DELETE FROM survey_changes WHERE id = ?", (change_id,))
    return jsonify({"deleted": change_id})
