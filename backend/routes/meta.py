"""Dashboard, settings, health and user directory."""

from __future__ import annotations

import json

from flask import jsonify, request

from config import CONSTRUCTION_MODEL_NOTE, VEHICLE_CLASSES, PERSON_CLASSES
from database import db, get_settings, log_activity, query_all, query_one, utcnow
from routes.util import api, error

VEHICLES = tuple(sorted(VEHICLE_CLASSES))
PEOPLE = tuple(sorted(PERSON_CLASSES))


@api.get("/health")
def health():
    return jsonify({"status": "ok", "service": "sitefirst"})


@api.get("/dashboard")
def dashboard():
    site_id = request.args.get("site_id", type=int)
    with db() as conn:
        def count(sql, params=()):
            return conn.execute(sql, params).fetchone()[0]

        site_sql = " WHERE site_id = ?" if site_id else ""
        site_params = (site_id,) if site_id else ()
        video_site = " AND v.site_id = ?" if site_id else ""
        video_params = (site_id,) if site_id else ()

        stats = {
            "sites": count("SELECT COUNT(*) FROM sites"),
            "videos": count("SELECT COUNT(*) FROM videos" + site_sql, site_params),
            "inspections": count("SELECT COUNT(*) FROM inspections" + site_sql, site_params),
            "vehicles": count(
                f"""
                SELECT COUNT(*) FROM tracks t
                JOIN videos v ON v.latest_job_id = t.job_id
                WHERE t.class_name IN ({",".join("?" * len(VEHICLES))}) {video_site}
                """,
                VEHICLES + video_params,
            ),
            "people": count(
                f"""
                SELECT COUNT(*) FROM tracks t
                JOIN videos v ON v.latest_job_id = t.job_id
                WHERE t.class_name IN ({",".join("?" * len(PEOPLE))}) {video_site}
                """,
                PEOPLE + video_params,
            ),
            "hazards": count(
                "SELECT COUNT(*) FROM hazard_events WHERE status = 'open'"
                + (" AND site_id = ?" if site_id else ""),
                site_params,
            ),
            "pending_checks": count(
                """
                SELECT COUNT(*) FROM ground_checks g
                JOIN inspections i ON i.id = g.inspection_id
                WHERE g.status = 'pending'
                """
                + (" AND i.site_id = ?" if site_id else ""),
                site_params,
            ),
            "completed_inspections": count(
                "SELECT COUNT(*) FROM inspections WHERE status = 'reviewed'"
                + (" AND site_id = ?" if site_id else ""),
                site_params,
            ),
        }
        recent_videos = query_all(
            conn,
            "SELECT id, site_id, original_name, duration_sec, width, height, fps, status, created_at, size_bytes "
            "FROM videos" + site_sql + " ORDER BY id DESC LIMIT 6",
            site_params,
        )
        recent_activity = query_all(
            conn,
            "SELECT * FROM activity_logs"
            + (" WHERE site_id = ?" if site_id else "")
            + " ORDER BY id DESC LIMIT 8",
            site_params,
        )
        by_class = query_all(
            conn,
            f"""
            SELECT t.class_name, COUNT(*) AS count
            FROM tracks t
            JOIN videos v ON v.latest_job_id = t.job_id
            WHERE 1 = 1 {video_site}
            GROUP BY t.class_name
            ORDER BY count DESC
            """,
            video_params,
        )
        history = query_all(
            conn,
            "SELECT substr(created_at, 1, 10) AS date, COUNT(*) AS count FROM inspections"
            + site_sql
            + " GROUP BY substr(created_at, 1, 10) ORDER BY date",
            site_params,
        )
        safety = query_all(
            conn,
            "SELECT status, COUNT(*) AS count FROM hazard_events"
            + (" WHERE site_id = ?" if site_id else "")
            + " GROUP BY status",
            site_params,
        )
        inspection_status = query_all(
            conn,
            "SELECT status, COUNT(*) AS count FROM inspections" + site_sql + " GROUP BY status",
            site_params,
        )
    return jsonify(
        {
            "stats": stats,
            "recent_videos": recent_videos,
            "recent_activity": recent_activity,
            "detections_by_class": by_class,
            "inspections_by_day": history,
            "safety": safety,
            "inspection_status": inspection_status,
        }
    )


@api.get("/settings")
def read_settings():
    with db() as conn:
        settings = get_settings(conn)
        users = query_all(conn, "SELECT id, name, email, role, created_at FROM users ORDER BY id")
    settings["construction_equipment_note"] = CONSTRUCTION_MODEL_NOTE
    return jsonify({"settings": settings, "users": users})


@api.put("/settings")
def update_settings():
    payload = request.get_json(silent=True) or {}
    allowed = {"model_path", "confidence", "frame_stride", "device", "classes", "trail_seconds"}
    updates = {k: payload[k] for k in allowed if k in payload}
    if "confidence" in updates:
        updates["confidence"] = str(min(0.95, max(0.05, float(updates["confidence"]))))
    if "frame_stride" in updates:
        updates["frame_stride"] = str(max(1, min(30, int(updates["frame_stride"]))))
    if "device" in updates and updates["device"] not in {"auto", "cpu", "cuda:0"}:
        return error("Device must be auto, cpu or cuda:0.", 400)
    if "classes" in updates and isinstance(updates["classes"], list):
        updates["classes"] = ",".join(updates["classes"])
    with db() as conn:
        for key, value in updates.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
        log_activity(conn, "settings_updated", "Detection settings updated.", payload=updates)
        settings = get_settings(conn)
    return jsonify({"settings": settings})


@api.get("/system")
def system_info():
    with db() as conn:
        settings = get_settings(conn)
    try:
        from services.object_detector import model_info

        info = model_info(settings.get("model_path"))
        info["ready"] = True
    except Exception as exc:
        info = {
            "ready": False,
            "error": str(exc),
            "construction_equipment_note": CONSTRUCTION_MODEL_NOTE,
            "tracker": "ByteTrack (ultralytics bytetrack.yaml)",
        }
    return jsonify(info)


@api.get("/users")
def list_users():
    with db() as conn:
        return jsonify({"users": query_all(conn, "SELECT id, name, email, role, created_at FROM users ORDER BY id")})


@api.post("/users")
def create_user():
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    if not name:
        return error("Name is required.", 400)
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO users (name, email, role, created_at) VALUES (?, ?, ?, ?)",
            (name, (payload.get("email") or "").strip(), payload.get("role") or "supervisor", utcnow()),
        )
        user = query_one(conn, "SELECT * FROM users WHERE id = ?", (cursor.lastrowid,))
        log_activity(conn, "user_created", f"Added user {name}.", payload={"user_id": user["id"]})
    return jsonify(user), 201


@api.get("/timeline")
def timeline():
    site_id = request.args.get("site_id", type=int)
    with db() as conn:
        rows = query_all(
            conn,
            "SELECT * FROM activity_logs"
            + (" WHERE site_id = ? OR site_id IS NULL" if site_id else "")
            + " ORDER BY id DESC LIMIT 300",
            (site_id,) if site_id else (),
        )
    for row in rows:
        try:
            row["payload"] = json.loads(row["payload"] or "{}")
        except json.JSONDecodeError:
            row["payload"] = {}
    return jsonify({"events": rows})
