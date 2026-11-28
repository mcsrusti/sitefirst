"""Dashboard, settings, health, timeline and user directory (RBAC-scoped)."""

from __future__ import annotations

import json

from flask import jsonify, request

from config import CONSTRUCTION_MODEL_NOTE, PERSON_CLASSES, VEHICLE_CLASSES
from database import db, get_settings, log_activity, query_all, query_one, utcnow
from routes.util import api, error
from services.auth import (
    can_access_ground_check,
    can_access_hazard,
    can_access_inspection,
    can_access_video,
    get_current_user,
    has_site_access,
    login_required,
    public_user,
    roles_required,
    user_site_ids,
)

VEHICLES = tuple(sorted(VEHICLE_CLASSES))
PEOPLE = tuple(sorted(PERSON_CLASSES))


@api.get("/health")
def health():
    return jsonify({"status": "ok", "service": "sitefirst"})


@api.get("/dashboard")
@login_required
def dashboard():
    user = get_current_user()
    site_id = request.args.get("site_id", type=int)

    with db() as conn:
        allowed_sites = user_site_ids(conn, user)
        if site_id:
            if site_id not in allowed_sites:
                return error("You do not have access to this site.", 403)
            target_sites = [site_id]
        else:
            target_sites = allowed_sites

        if not target_sites:
            return jsonify({
                "role": user["role"],
                "stats": {
                    "sites": 0, "videos": 0, "inspections": 0, "vehicles": 0,
                    "people": 0, "hazards": 0, "pending_checks": 0, "completed_inspections": 0,
                },
                "recent_videos": [], "recent_activity": [], "detections_by_class": [],
                "inspections_by_day": [], "safety": [], "inspection_status": [],
            })

        placeholders = ",".join("?" * len(target_sites))

        all_videos = query_all(
            conn, f"SELECT * FROM videos WHERE site_id IN ({placeholders}) ORDER BY id DESC", target_sites
        )
        videos = [v for v in all_videos if can_access_video(conn, user, v)]
        video_ids = [v["id"] for v in videos]
        job_ids = [v["latest_job_id"] for v in videos if v.get("latest_job_id")]

        all_insps = query_all(
            conn, f"SELECT * FROM inspections WHERE site_id IN ({placeholders}) ORDER BY id DESC", target_sites
        )
        insps = [i for i in all_insps if can_access_inspection(conn, user, i)]

        all_hazards = query_all(
            conn, f"SELECT * FROM hazard_events WHERE site_id IN ({placeholders}) ORDER BY id DESC", target_sites
        )
        hazards = [h for h in all_hazards if can_access_hazard(conn, user, h)]

        all_checks = query_all(
            conn, f"SELECT * FROM ground_checks WHERE site_id IN ({placeholders}) ORDER BY id DESC", target_sites
        )
        checks = [c for c in all_checks if can_access_ground_check(conn, user, c)]

        vehicles_count = 0
        people_count = 0
        by_class = []
        if job_ids and user["role"] != "worker":
            jp = ",".join("?" * len(job_ids))
            vehicles_count = conn.execute(
                f"SELECT COUNT(*) FROM tracks WHERE job_id IN ({jp}) AND class_name IN ({','.join('?' * len(VEHICLES))})",
                (*job_ids, *VEHICLES),
            ).fetchone()[0]
            people_count = conn.execute(
                f"SELECT COUNT(*) FROM tracks WHERE job_id IN ({jp}) AND class_name IN ({','.join('?' * len(PEOPLE))})",
                (*job_ids, *PEOPLE),
            ).fetchone()[0]
            by_class = query_all(
                conn,
                f"SELECT class_name, COUNT(*) AS count FROM tracks WHERE job_id IN ({jp}) GROUP BY class_name ORDER BY count DESC",
                job_ids,
            )

        day_counts: dict[str, int] = {}
        insp_status_counts: dict[str, int] = {}
        for insp in insps:
            day = (insp.get("created_at") or "")[:10]
            if day:
                day_counts[day] = day_counts.get(day, 0) + 1
            st = insp.get("status") or "draft"
            insp_status_counts[st] = insp_status_counts.get(st, 0) + 1

        safety_counts: dict[str, int] = {}
        for h in hazards:
            st = h.get("status") or "open"
            safety_counts[st] = safety_counts.get(st, 0) + 1

        act_sql = f"SELECT * FROM activity_logs WHERE site_id IN ({placeholders})"
        if user["role"] == "worker":
            act_sql += " AND event_type IN ('site_entry_status_changed', 'route_approved', 'worker_entry', 'worker_exit', 'ground_check_updated')"
        act_sql += " ORDER BY id DESC LIMIT 10"
        recent_activity = query_all(conn, act_sql, target_sites)

        stats = {
            "sites": len(target_sites),
            "videos": len(videos),
            "inspections": len(insps),
            "vehicles": vehicles_count,
            "people": people_count,
            "hazards": sum(1 for h in hazards if h.get("status") in {"open", "pending", "verified"}),
            "pending_checks": sum(1 for c in checks if c.get("status") == "pending"),
            "completed_inspections": sum(1 for i in insps if i.get("status") == "reviewed"),
        }
        if user["role"] == "worker":
            inside_cnt = conn.execute(
                "SELECT COUNT(*) FROM site_entry_logs WHERE worker_id = ? AND entry_status = 'inside' AND exit_time IS NULL",
                (user["id"],),
            ).fetchone()[0]
            stats["checked_in"] = inside_cnt

    return jsonify({
        "role": user["role"],
        "stats": stats,
        "recent_videos": videos[:6],
        "recent_activity": recent_activity,
        "detections_by_class": by_class,
        "inspections_by_day": [{"date": d, "count": c} for d, c in sorted(day_counts.items())],
        "safety": [{"status": k, "count": v} for k, v in safety_counts.items()],
        "inspection_status": [{"status": k, "count": v} for k, v in insp_status_counts.items()],
    })


@api.get("/settings")
@roles_required("admin", "supervisor", "safety_officer")
def read_settings():
    with db() as conn:
        settings = get_settings(conn)
        users = query_all(conn, "SELECT * FROM users ORDER BY id")
    settings["construction_equipment_note"] = CONSTRUCTION_MODEL_NOTE
    return jsonify({"settings": settings, "users": [public_user(u) for u in users]})


@api.put("/settings")
@roles_required("admin", "supervisor")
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
@login_required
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
@roles_required("admin", "supervisor", "safety_officer")
def list_users():
    with db() as conn:
        rows = query_all(conn, "SELECT * FROM users ORDER BY id")
    return jsonify({"users": [public_user(r) for r in rows]})


@api.post("/users")
@roles_required("admin")
def create_user():
    from routes.admin import admin_create_user

    return admin_create_user()


@api.get("/timeline")
@login_required
def timeline():
    user = get_current_user()
    site_id = request.args.get("site_id", type=int)
    with db() as conn:
        allowed_sites = user_site_ids(conn, user)
        if site_id:
            if site_id not in allowed_sites:
                return error("You do not have access to this site.", 403)
            target_sites = [site_id]
        else:
            target_sites = allowed_sites
        if not target_sites:
            return jsonify({"events": []})
        placeholders = ",".join("?" * len(target_sites))
        sql = f"SELECT * FROM activity_logs WHERE site_id IN ({placeholders})"
        params: list = list(target_sites)
        if user["role"] == "admin" and not site_id:
            sql = "SELECT * FROM activity_logs WHERE (site_id IN (" + placeholders + ") OR site_id IS NULL)"
        if user["role"] == "worker":
            sql += " AND event_type IN ('site_entry_status_changed', 'route_approved', 'worker_entry', 'worker_exit', 'ground_check_updated')"
        sql += " ORDER BY id DESC LIMIT 300"
        rows = query_all(conn, sql, params)

        filtered = []
        for row in rows:
            try:
                row["payload"] = json.loads(row["payload"] or "{}")
            except json.JSONDecodeError:
                row["payload"] = {}
            if user["role"] == "supervisor":
                if row.get("video_id"):
                    v = query_one(conn, "SELECT * FROM videos WHERE id = ?", (row["video_id"],))
                    if v and not can_access_video(conn, user, v):
                        continue
                if row.get("inspection_id"):
                    i = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (row["inspection_id"],))
                    if i and not can_access_inspection(conn, user, i):
                        continue
            filtered.append(row)
    return jsonify({"events": filtered})
