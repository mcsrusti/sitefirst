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
from services.auth import (
    can_access_hazard,
    can_access_inspection,
    can_access_video,
    get_current_user,
    has_site_access,
    log_audit,
    login_required,
    notify_site_roles,
    notify_user,
    roles_required,
    user_site_ids,
)
from services.media import extract_frame_jpeg
from services.geometry import point_in_polygon, point_to_polyline_distance
from services.route_analyzer import compare_routes, compute_homography, evaluate_zones


def _site(conn, site_id):
    return query_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))


@api.get("/sites")
@login_required
def list_sites():
    user = get_current_user()
    with db() as conn:
        allowed_ids = user_site_ids(conn, user)
        if not allowed_ids:
            return jsonify({"sites": []})
        placeholders = ",".join("?" * len(allowed_ids))
        sites = query_all(conn, f"SELECT * FROM sites WHERE id IN ({placeholders}) ORDER BY id", allowed_ids)
        for site in sites:
            v_rows = query_all(conn, "SELECT * FROM videos WHERE site_id = ?", (site["id"],))
            i_rows = query_all(conn, "SELECT * FROM inspections WHERE site_id = ?", (site["id"],))
            site["video_count"] = sum(1 for v in v_rows if can_access_video(conn, user, v))
            site["inspection_count"] = sum(1 for i in i_rows if can_access_inspection(conn, user, i))
    return jsonify({"sites": sites})


@api.post("/sites")
@roles_required("admin", "supervisor")
def create_site():
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    if not name:
        return error("Site name is required.", 400)
    with db() as conn:
        now = utcnow()
        cursor = conn.execute(
            """
            INSERT INTO sites (name, location, description, created_by, entry_status, safety_announcements, created_at)
            VALUES (?, ?, ?, ?, 'open', ?, ?)
            """,
            (
                name,
                (payload.get("location") or "").strip(),
                (payload.get("description") or "").strip(),
                user["id"],
                (payload.get("safety_announcements") or "").strip(),
                now,
            ),
        )
        site_id = cursor.lastrowid
        conn.execute(
            """
            INSERT OR IGNORE INTO site_members (site_id, user_id, assigned_role, assigned_by, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (site_id, user["id"], user["role"], user["id"], now),
        )
        site = _site(conn, site_id)
        log_audit(conn, user["id"], "site_created", site_id=site_id, record_type="site", record_id=site_id, details=name)
        log_activity(conn, "site_created", f"Registered site {name}.", site_id=site_id)
    return jsonify(site), 201


@api.put("/sites/<int:site_id>")
@roles_required("admin", "supervisor")
def update_site(site_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    with db() as conn:
        current = _site(conn, site_id)
        if not current:
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        name = (payload.get("name") or current["name"]).strip()
        if not name:
            return error("Site name is required.", 400)
        conn.execute(
            "UPDATE sites SET name = ?, location = ?, description = ?, safety_announcements = ? WHERE id = ?",
            (
                name,
                payload.get("location", current["location"]),
                payload.get("description", current["description"]),
                payload.get("safety_announcements", current.get("safety_announcements") or ""),
                site_id,
            ),
        )
        site = _site(conn, site_id)
        log_activity(conn, "site_updated", f"Updated site {name}.", site_id=site_id)
    return jsonify(site)


@api.delete("/sites/<int:site_id>")
@roles_required("admin", "supervisor")
def delete_site(site_id: int):
    user = get_current_user()
    with db() as conn:
        site = _site(conn, site_id)
        if not site:
            return error("Site not found.", 404)
        if user["role"] != "admin" and site.get("created_by") != user["id"]:
            return error("Only the site creator or an admin can delete this site.", 403)
        remaining = conn.execute("SELECT COUNT(*) FROM sites").fetchone()[0]
        if remaining <= 1:
            return error("Keep at least one site so footage has somewhere to live.", 400)
        conn.execute("DELETE FROM sites WHERE id = ?", (site_id,))
        log_audit(conn, user["id"], "site_deleted", record_type="site", record_id=site_id, details=site["name"])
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
@login_required
def get_map(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
    return jsonify({"map": _public_map(row)})


@api.post("/sites/<int:site_id>/map")
@roles_required("admin", "supervisor")
def upload_map(site_id: int):
    user = get_current_user()
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return error("Choose an aerial image.", 400)
    extension = Path(secure_filename(upload.filename)).suffix.lower() or Path(upload.filename).suffix.lower()
    if extension not in ALLOWED_IMAGE_EXTENSIONS:
        return error("Aerial background must be JPG, PNG, WEBP or BMP.", 400)
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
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
@roles_required("admin", "supervisor")
def map_from_frame(site_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    video_id = payload.get("video_id")
    timestamp = float(payload.get("timestamp") or 0)
    if not video_id:
        return error("Choose a video frame to use as the map background.", 400)
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        video = query_one(conn, "SELECT * FROM videos WHERE id = ? AND site_id = ?", (video_id, site_id))
        if not video:
            return error("Video not found on this site.", 404)
        if not can_access_video(conn, user, video):
            return error("You do not have access to this video.", 403)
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
@login_required
def map_image(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site map.", 403)
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
    if not row or not row.get("image_path"):
        return error("No site image has been uploaded.", 404)
    path = within(uploads_dir(), Path(row["image_path"]))
    return send_file(path)


@api.post("/sites/<int:site_id>/calibration")
@roles_required("admin", "supervisor")
def calibrate(site_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    pairs = payload.get("pairs") or []
    try:
        matrix = compute_homography(pairs)
    except ValueError as exc:
        return error(str(exc), 400)
    meters = payload.get("meters_per_pixel")
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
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
@roles_required("admin", "supervisor")
def clear_calibration(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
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


@api.get("/sites/<int:site_id>/pins")
@login_required
def list_pins(site_id: int):
    user = get_current_user()
    space = request.args.get("space")
    sql = "SELECT * FROM map_pins WHERE site_id = ?"
    params: list = [site_id]
    if space:
        sql += " AND space = ?"
        params.append(space)
    sql += " ORDER BY id"
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        return jsonify({"pins": query_all(conn, sql, params)})


@api.post("/sites/<int:site_id>/pins")
@roles_required("admin", "supervisor", "safety_officer")
def create_pin(site_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    label = (payload.get("label") or "").strip()
    if not label:
        return error("Pin label is required.", 400)
    if payload.get("x") is None or payload.get("y") is None:
        return error("Pin coordinates are required.", 400)
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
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
@roles_required("admin", "supervisor", "safety_officer")
def delete_pin(pin_id: int):
    user = get_current_user()
    with db() as conn:
        pin = query_one(conn, "SELECT * FROM map_pins WHERE id = ?", (pin_id,))
        if not pin:
            return error("Pin not found.", 404)
        if not has_site_access(conn, user, pin["site_id"]):
            return error("You do not have access to this site.", 403)
        conn.execute("DELETE FROM map_pins WHERE id = ?", (pin_id,))
        log_activity(conn, "pin_deleted", f"Removed pin {pin['label']}.", site_id=pin["site_id"])
    return jsonify({"deleted": pin_id})


@api.get("/sites/<int:site_id>/access-points")
@login_required
def list_access_points(site_id: int):
    """Return entrance and exit pins with blocked status based on blocked_entrance zones/changes."""
    user = get_current_user()
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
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
@login_required
def list_zones(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        return jsonify({"zones": load_zones(conn, site_id)})


@api.post("/sites/<int:site_id>/zones")
@roles_required("admin", "supervisor", "safety_officer")
def create_zone(site_id: int):
    user = get_current_user()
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
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        cursor = conn.execute(
            "INSERT INTO zones (site_id, name, zone_type, polygon, created_at) VALUES (?, ?, ?, ?, ?)",
            (site_id, name, zone_type, json.dumps(polygon), utcnow()),
        )
        zone = query_one(conn, "SELECT * FROM zones WHERE id = ?", (cursor.lastrowid,))
        log_activity(conn, "zone_created", f"Drew {zone_type} zone {name}.", site_id=site_id, payload={"zone_id": zone["id"], "x": polygon[0][0], "y": polygon[0][1]})
    zone["polygon"] = polygon
    return jsonify(zone), 201


@api.delete("/zones/<int:zone_id>")
@roles_required("admin", "supervisor", "safety_officer")
def delete_zone(zone_id: int):
    user = get_current_user()
    with db() as conn:
        zone = query_one(conn, "SELECT * FROM zones WHERE id = ?", (zone_id,))
        if not zone:
            return error("Zone not found.", 404)
        if not has_site_access(conn, user, zone["site_id"]):
            return error("You do not have access to this site.", 403)
        conn.execute("DELETE FROM zones WHERE id = ?", (zone_id,))
        log_activity(conn, "zone_deleted", f"Removed zone {zone['name']}.", site_id=zone["site_id"])
    return jsonify({"deleted": zone_id})


@api.get("/sites/<int:site_id>/routes")
@login_required
def list_routes(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        if user["role"] == "worker":
            routes = query_all(
                conn,
                "SELECT * FROM routes WHERE site_id = ? AND approval_status = 'approved' ORDER BY id",
                (site_id,),
            )
        else:
            routes = query_all(conn, "SELECT * FROM routes WHERE site_id = ? ORDER BY id", (site_id,))
    for route in routes:
        route["points"] = json.loads(route["points"])
    return jsonify({"routes": routes})


@api.post("/sites/<int:site_id>/routes")
@roles_required("admin", "supervisor")
def create_route(site_id: int):
    user = get_current_user()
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
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        cursor = conn.execute(
            """
            INSERT INTO routes (site_id, inspection_id, created_by, name, entrance, destination, points, width, approval_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                site_id,
                payload.get("inspection_id"),
                user["id"],
                name,
                (payload.get("entrance") or "").strip(),
                (payload.get("destination") or "").strip(),
                json.dumps(points),
                float(payload.get("width") or 24),
                utcnow(),
            ),
        )
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (cursor.lastrowid,))
        log_activity(
            conn,
            "route_created",
            f"Saved walking route {name}.",
            site_id=site_id,
            inspection_id=payload.get("inspection_id"),
            payload={"route_id": route["id"]},
        )
    route["points"] = points
    return jsonify(route), 201


@api.put("/routes/<int:route_id>")
@roles_required("admin", "supervisor")
def update_route(route_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    with db() as conn:
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        if not route:
            return error("Route not found.", 404)
        if not has_site_access(conn, user, route["site_id"]):
            return error("You do not have access to this site.", 403)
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


@api.post("/routes/<int:route_id>/approval")
@roles_required("admin", "supervisor")
def approve_route(route_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    status = (payload.get("approval_status") or "").strip().lower()
    if status not in {"approved", "rejected", "pending"}:
        return error("Approval status must be approved, rejected or pending.", 400)
    with db() as conn:
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        if not route:
            return error("Route not found.", 404)
        if not has_site_access(conn, user, route["site_id"]):
            return error("You do not have access to this site.", 403)
        now = utcnow() if status == "approved" else None
        conn.execute(
            "UPDATE routes SET approval_status = ?, approved_by = ?, approved_at = ? WHERE id = ?",
            (status, user["id"] if status == "approved" else None, now, route_id),
        )
        updated = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        log_audit(conn, user["id"], f"route_{status}", site_id=route["site_id"], record_type="route", record_id=route_id)
        log_activity(conn, f"route_{status}", f"Marked route '{route['name']}' as {status}.", site_id=route["site_id"], payload={"route_id": route_id})
        if status == "approved":
            notify_site_roles(
                conn,
                route["site_id"],
                ("worker", "safety_officer", "project_manager"),
                "Approved walking route published",
                f"{route['name']} ({route.get('entrance') or 'Gate'} -> {route.get('destination') or 'Work Area'}) is approved for use.",
                exclude_user_id=user["id"],
                link_path="/worker/routes",
            )
    updated["points"] = json.loads(updated["points"])
    return jsonify(updated)


@api.post("/routes/<int:route_id>/recommend")
@roles_required("admin", "supervisor", "safety_officer")
def recommend_route_change(route_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    note = (payload.get("safety_recommendation") or "").strip()
    if not note:
        return error("Enter a safety recommendation.", 400)
    with db() as conn:
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        if not route:
            return error("Route not found.", 404)
        if not has_site_access(conn, user, route["site_id"]):
            return error("You do not have access to this site.", 403)
        conn.execute("UPDATE routes SET safety_recommendation = ? WHERE id = ?", (note, route_id))
        updated = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        log_audit(conn, user["id"], "route_safety_recommended", site_id=route["site_id"], record_type="route", record_id=route_id, details=note)
        notify_site_roles(
            conn,
            route["site_id"],
            ("supervisor",),
            f"Route safety recommendation — {route['name']}",
            f"{user.get('full_name') or user['name']}: {note}",
            exclude_user_id=user["id"],
            link_path="/routes",
        )
    updated["points"] = json.loads(updated["points"])
    return jsonify(updated)


@api.delete("/routes/<int:route_id>")
@roles_required("admin", "supervisor")
def delete_route(route_id: int):
    user = get_current_user()
    with db() as conn:
        route = query_one(conn, "SELECT * FROM routes WHERE id = ?", (route_id,))
        if not route:
            return error("Route not found.", 404)
        if not has_site_access(conn, user, route["site_id"]):
            return error("You do not have access to this site.", 403)
        conn.execute("DELETE FROM routes WHERE id = ?", (route_id,))
        log_activity(conn, "route_deleted", f"Deleted route {route['name']}.", site_id=route["site_id"])
    return jsonify({"deleted": route_id})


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
@roles_required("admin", "supervisor", "safety_officer")
def evaluate(site_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    video_id = payload.get("video_id")
    if not video_id:
        return error("Select a video to evaluate.", 400)
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        vid_row = query_one(conn, "SELECT * FROM videos WHERE id = ? AND site_id = ?", (video_id, site_id))
        if vid_row and not can_access_video(conn, user, vid_row):
            return error("You do not have access to this video.", 403)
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
@roles_required("admin", "supervisor", "safety_officer")
def compare():
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    site_id = payload.get("site_id")
    video_id = payload.get("video_id")
    route_ids = payload.get("route_ids") or []
    if not site_id or not video_id:
        return error("Site and video are required.", 400)
    with db() as conn:
        if not has_site_access(conn, user, int(site_id)):
            return error("You do not have access to this site.", 403)
        vid_row = query_one(conn, "SELECT * FROM videos WHERE id = ? AND site_id = ?", (video_id, site_id))
        if vid_row and not can_access_video(conn, user, vid_row):
            return error("You do not have access to this video.", 403)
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
    if not routes:
        return error("Draw and save at least one route before comparing.", 400)
    for route in routes:
        route["points"] = json.loads(route["points"])
    proximity = [e for e in tracking.get("events") or [] if e.get("event_type") == "potential_proximity"]
    results = compare_routes(tracking["tracks"], routes, zones, transform, proximity, pins=pins)
    results["coordinate_mode"] = coord_mode
    results["meters_per_pixel"] = site_map.get("meters_per_pixel") if site_map else None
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
@login_required
def list_hazards():
    user = get_current_user()
    site_id = request.args.get("site_id", type=int)
    video_id = request.args.get("video_id", type=int)
    sql = """
        SELECT h.*, u.full_name AS reporter_name, s.name AS site_name
        FROM hazard_events h
        LEFT JOIN users u ON u.id = h.reported_by
        LEFT JOIN sites s ON s.id = h.site_id
        WHERE 1 = 1
    """
    params = []
    if site_id:
        sql += " AND h.site_id = ?"
        params.append(site_id)
    if video_id:
        sql += " AND h.video_id = ?"
        params.append(video_id)
    sql += " ORDER BY h.id DESC"
    with db() as conn:
        rows = query_all(conn, sql, params)
        hazards = [h for h in rows if can_access_hazard(conn, user, h)]
    for hazard in hazards:
        try:
            hazard["details"] = json.loads(hazard["details"] or "{}")
        except json.JSONDecodeError:
            hazard["details"] = {}
        if hazard.get("evidence_path"):
            hazard["evidence_url"] = f"/api/hazards/{hazard['id']}/evidence"
    return jsonify({"hazards": hazards})


@api.post("/hazards")
@login_required
def report_hazard():
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    if request.form:
        payload = {**payload, **request.form.to_dict()}
    site_id = payload.get("site_id")
    description = (payload.get("description") or "").strip()
    if not site_id or not description:
        return error("Site and hazard description are required.", 400)
    site_id = int(site_id)
    evidence = request.files.get("evidence") if request.files else None
    evidence_path = None
    if evidence and evidence.filename:
        ext = Path(secure_filename(evidence.filename)).suffix.lower() or ".jpg"
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            return error("Hazard photo must be JPG, PNG, WEBP or BMP.", 400)
        evidence_path = uploads_dir() / "evidence" / f"hazard-{uuid.uuid4().hex}{ext}"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        evidence.save(evidence_path)

    with db() as conn:
        if not has_site_access(conn, user, site_id):
            if evidence_path and evidence_path.exists():
                evidence_path.unlink()
            return error("You do not have access to this site.", 403)
        cur = conn.execute(
            """
            INSERT INTO hazard_events (
                site_id, inspection_id, reported_by, event_type, status, description, evidence_path, notes, details, created_at
            ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                site_id,
                int(payload["inspection_id"]) if payload.get("inspection_id") else None,
                user["id"],
                payload.get("event_type") or "field_hazard_report",
                description,
                str(evidence_path) if evidence_path else None,
                (payload.get("notes") or "").strip(),
                json.dumps({"reported_by_name": user.get("full_name") or user["name"], "role": user["role"]}),
                utcnow(),
            ),
        )
        created = query_one(conn, "SELECT * FROM hazard_events WHERE id = ?", (cur.lastrowid,))
        log_audit(conn, user["id"], "hazard_reported", site_id=site_id, record_type="hazard", record_id=created["id"], details=description[:120])
        log_activity(conn, "hazard_reported", f"{user.get('full_name') or user['name']} reported hazard: {description[:120]}", site_id=site_id, payload={"hazard_id": created["id"]})
        notify_site_roles(
            conn,
            site_id,
            ("safety_officer", "supervisor"),
            "New hazard reported",
            f"{user.get('full_name') or user['name']}: {description[:120]}",
            exclude_user_id=user["id"],
            link_path="/hazards",
        )
    if created.get("evidence_path"):
        created["evidence_url"] = f"/api/hazards/{created['id']}/evidence"
    return jsonify(created), 201


@api.put("/hazards/<int:hazard_id>")
@roles_required("admin", "supervisor", "safety_officer")
def update_hazard(hazard_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    if request.form:
        payload = {**payload, **request.form.to_dict()}
    status = payload.get("status")
    valid_statuses = {"open", "pending", "verified", "confirmed", "dismissed", "resolved"}
    if status and status not in valid_statuses:
        return error("Status must be open, pending, verified, confirmed, dismissed or resolved.", 400)
    evidence = request.files.get("evidence") if request.files else None
    evidence_path = None
    if evidence and evidence.filename:
        ext = Path(secure_filename(evidence.filename)).suffix.lower() or ".jpg"
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            return error("Hazard photo must be JPG, PNG, WEBP or BMP.", 400)
        evidence_path = uploads_dir() / "evidence" / f"hazard-{uuid.uuid4().hex}{ext}"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        evidence.save(evidence_path)
    with db() as conn:
        hazard = query_one(conn, "SELECT * FROM hazard_events WHERE id = ?", (hazard_id,))
        if not hazard:
            if evidence_path and evidence_path.exists():
                evidence_path.unlink()
            return error("Event not found.", 404)
        if not can_access_hazard(conn, user, hazard):
            if evidence_path and evidence_path.exists():
                evidence_path.unlink()
            return error("You do not have permission for this hazard.", 403)
        next_status = status or hazard["status"]
        conn.execute(
            """
            UPDATE hazard_events
            SET status = ?, notes = ?, description = COALESCE(?, description),
                evidence_path = COALESCE(?, evidence_path), verified_by = ?
            WHERE id = ?
            """,
            (
                next_status,
                payload.get("notes", hazard["notes"]),
                payload.get("description") if "description" in payload else None,
                str(evidence_path) if evidence_path else None,
                user["id"] if next_status in {"verified", "confirmed", "resolved"} else hazard.get("verified_by"),
                hazard_id,
            ),
        )
        updated = query_one(conn, "SELECT * FROM hazard_events WHERE id = ?", (hazard_id,))
        log_audit(conn, user["id"], "hazard_reviewed", site_id=hazard.get("site_id"), record_type="hazard", record_id=hazard_id, details=f"status={next_status}")
        log_activity(
            conn,
            "hazard_reviewed",
            f"Marked event {hazard_id} as {next_status}.",
            site_id=hazard["site_id"],
            video_id=hazard["video_id"],
            inspection_id=hazard["inspection_id"],
            payload={"hazard_id": hazard_id, "status": next_status, "timestamp": hazard["timestamp"]},
        )
        if hazard.get("site_id") and next_status in {"verified", "confirmed"}:
            notify_site_roles(
                conn,
                hazard["site_id"],
                ("supervisor",),
                "Hazard verified by Safety Officer",
                f"Hazard #{hazard_id} marked {next_status}: {(updated.get('description') or updated.get('notes') or updated['event_type'])[:100]}",
                exclude_user_id=user["id"],
                link_path="/hazards",
            )
    try:
        updated["details"] = json.loads(updated["details"] or "{}")
    except json.JSONDecodeError:
        updated["details"] = {}
    if updated.get("evidence_path"):
        updated["evidence_url"] = f"/api/hazards/{hazard_id}/evidence"
    return jsonify(updated)


@api.get("/hazards/<int:hazard_id>/evidence")
@login_required
def hazard_evidence(hazard_id: int):
    user = get_current_user()
    with db() as conn:
        hazard = query_one(conn, "SELECT * FROM hazard_events WHERE id = ?", (hazard_id,))
        if not hazard or not hazard.get("evidence_path"):
            return error("No evidence photo attached to this hazard.", 404)
        if not can_access_hazard(conn, user, hazard):
            return error("You do not have permission to view this hazard evidence.", 403)
    return send_file(within(uploads_dir(), Path(hazard["evidence_path"])))


@api.post("/sites/<int:site_id>/model")
@roles_required("admin", "supervisor")
def upload_model(site_id: int):
    user = get_current_user()
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return error("Choose a GLB, GLTF or OBJ model.", 400)
    extension = Path(secure_filename(upload.filename)).suffix.lower()
    if extension not in ALLOWED_MODEL_EXTENSIONS:
        return error("Upload a .glb, .gltf or .obj model exported from OpenDroneMap or similar.", 400)
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
    stored = uploads_dir() / "models3d" / f"site-{site_id}{extension}"
    if stored.exists():
        stored.unlink()
    stored.parent.mkdir(parents=True, exist_ok=True)
    upload.save(stored)
    now = utcnow()
    with db() as conn:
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
@login_required
def download_model(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
    if not row or not row.get("model_path"):
        return error("No 3D model has been uploaded for this site.", 404)
    path = within(uploads_dir(), Path(row["model_path"]))
    return send_file(path, conditional=True, download_name=row.get("model_name") or path.name)


@api.delete("/sites/<int:site_id>/model")
@roles_required("admin", "supervisor")
def delete_model(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        row = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (site_id,))
        if not row or not row.get("model_path"):
            return error("No 3D model to remove.", 404)
        path = Path(row["model_path"])
        if path.exists():
            path.unlink()
        conn.execute("UPDATE site_maps SET model_path = NULL, model_name = NULL WHERE site_id = ?", (site_id,))
    return jsonify({"deleted": True})


# --- Survey versions & side-by-side comparison ---

CHANGE_TYPES = {"new_obstruction", "moved_equipment", "blocked_entrance", "ground_disturbance", "other"}


@api.get("/sites/<int:site_id>/surveys")
@login_required
def list_surveys(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not _site(conn, site_id):
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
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
@login_required
def survey_image(survey_id: int):
    user = get_current_user()
    with db() as conn:
        survey = query_one(conn, "SELECT * FROM site_surveys WHERE id = ?", (survey_id,))
        if not survey or not survey.get("image_path"):
            return error("Survey image not found.", 404)
        if not has_site_access(conn, user, survey["site_id"]):
            return error("You do not have access to this survey.", 403)
    path = within(uploads_dir(), Path(survey["image_path"]))
    if not path.exists():
        return error("Survey image file is missing from disk.", 404)
    return send_file(path, conditional=True)


@api.get("/sites/<int:site_id>/survey-changes")
@login_required
def list_survey_changes(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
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
@roles_required("admin", "supervisor")
def create_survey_change(site_id: int):
    user = get_current_user()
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
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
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
                    site_id, inspection_id, description, assignee, priority, due_date, status, notes, requires_physical, created_at
                ) VALUES (?, ?, ?, '', 'high', '', 'pending', ?, 1, ?)
                """,
                (
                    site_id,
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
@roles_required("admin", "supervisor")
def confirm_reopen_change(change_id: int):
    user = get_current_user()
    with db() as conn:
        change = query_one(conn, "SELECT * FROM survey_changes WHERE id = ?", (change_id,))
        if not change:
            return error("Survey change not found.", 404)
        if not has_site_access(conn, user, change["site_id"]):
            return error("You do not have access to this site.", 403)
    payload = request.get_json(silent=True) or {}
    return _confirm_and_reopen(change_id, payload.get("inspection_id"), payload.get("route_id"))


@api.delete("/survey-changes/<int:change_id>")
@roles_required("admin", "supervisor")
def delete_survey_change(change_id: int):
    user = get_current_user()
    with db() as conn:
        change = query_one(conn, "SELECT * FROM survey_changes WHERE id = ?", (change_id,))
        if not change:
            return error("Survey change not found.", 404)
        if not has_site_access(conn, user, change["site_id"]):
            return error("You do not have access to this site.", 403)
        conn.execute("DELETE FROM survey_changes WHERE id = ?", (change_id,))
    return jsonify({"deleted": change_id})
