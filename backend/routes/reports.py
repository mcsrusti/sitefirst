"""PDF inspection reports and CSV exports of stored detection data."""

from __future__ import annotations

import json

from flask import Response, jsonify, request

from database import db, log_activity, query_all, query_one, utcnow
from routes.util import api, error, latest_job, read_json
from services.auth import can_access_inspection, can_access_video, get_current_user, has_site_access, roles_required, user_site_ids
from services.report_generator import build_attendance_pdf, build_handover_pdf, build_inspection_pdf, rows_to_csv


def _bundle(inspection_id: int) -> dict | None:
    with db() as conn:
        inspection = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (inspection_id,))
        if not inspection:
            return None
        site = query_one(conn, "SELECT * FROM sites WHERE id = ?", (inspection["site_id"],))
        video = None
        summary = {}
        tracks = []
        preview = None
        latest_job_id = None
        if inspection.get("video_id"):
            video = query_one(conn, "SELECT * FROM videos WHERE id = ?", (inspection["video_id"],))
            job = latest_job(video) if video else None
            if job:
                latest_job_id = job["id"]
                tracking = read_json(job.get("tracking_path")) or {}
                summary = tracking.get("summary") or {}
                tracks = query_all(conn, "SELECT * FROM tracks WHERE job_id = ? ORDER BY track_id", (job["id"],))
                preview = job.get("preview_path")
        site_map = query_one(conn, "SELECT * FROM site_maps WHERE site_id = ?", (inspection["site_id"],))
        surveys = query_all(
            conn,
            "SELECT id, version_num, label, source_type, source_name, capture_date, coordinate_mode, created_at FROM site_surveys WHERE site_id = ? ORDER BY version_num DESC",
            (inspection["site_id"],),
        )
        survey_changes = query_all(
            conn,
            "SELECT * FROM survey_changes WHERE site_id = ? AND (inspection_id = ? OR inspection_id IS NULL) ORDER BY id DESC",
            (inspection["site_id"], inspection_id),
        )
        findings = query_all(conn, "SELECT * FROM findings WHERE inspection_id = ? ORDER BY id", (inspection_id,))
        hazards = query_all(
            conn,
            """
            SELECT * FROM hazard_events
            WHERE inspection_id = ? OR (video_id = ? AND ? IS NOT NULL)
            ORDER BY timestamp
            """,
            (inspection_id, inspection.get("video_id"), inspection.get("video_id")),
        )
        comparison = query_one(
            conn,
            "SELECT * FROM route_comparisons WHERE inspection_id = ? ORDER BY id DESC LIMIT 1",
            (inspection_id,),
        )
        if comparison is None and inspection.get("video_id"):
            comparison = query_one(
                conn,
                "SELECT * FROM route_comparisons WHERE video_id = ? ORDER BY id DESC LIMIT 1",
                (inspection["video_id"],),
            )
        checks = query_all(conn, "SELECT * FROM ground_checks WHERE inspection_id = ? ORDER BY id", (inspection_id,))
        decisions = query_all(
            conn,
            """
            SELECT d.*, r.name AS route_name,
                   v.original_name AS video_name, v.source AS video_source,
                   v.capture_date AS video_capture_date, v.created_at AS video_uploaded_at,
                   s.version_num AS survey_version, s.label AS survey_label
            FROM decisions d
            LEFT JOIN routes r ON r.id = d.route_id
            LEFT JOIN videos v ON v.id = d.video_id
            LEFT JOIN site_surveys s ON s.id = d.survey_id
            WHERE d.inspection_id = ?
            ORDER BY d.id DESC
            """,
            (inspection_id,),
        )
        decision = decisions[0] if decisions else None
        actions = query_all(
            conn,
            """
            SELECT a.*, r.name AS route_name
            FROM corrective_actions a
            LEFT JOIN routes r ON r.id = a.route_id
            WHERE a.inspection_id = ?
            ORDER BY a.id
            """,
            (inspection_id,),
        )
        route_name = decision.get("route_name") if decision else None
        if not route_name and decision and decision.get("route_id"):
            route = query_one(conn, "SELECT name FROM routes WHERE id = ?", (decision["route_id"],))
            route_name = route["name"] if route else None
        log_activity(
            conn,
            "report_generated",
            f"Generated report bundle for {inspection['name']}.",
            site_id=inspection["site_id"],
            video_id=inspection.get("video_id"),
            inspection_id=inspection_id,
        )
    if comparison and isinstance(comparison.get("results"), str):
        comparison["results"] = json.loads(comparison["results"])

    evidence_refs = []
    if video:
        evidence_refs.append({
            "kind": "drone_video",
            "label": video["original_name"],
            "source": video.get("source") or "",
            "capture_date": video.get("capture_date") or "",
            "uploaded_at": video["created_at"],
            "url": f"/api/videos/{video['id']}/file",
        })
        if latest_job_id:
            evidence_refs.append({
                "kind": "annotated_video",
                "label": f"Annotated video (job #{latest_job_id})",
                "url": f"/api/videos/{video['id']}/annotated",
            })
            evidence_refs.append({
                "kind": "evidence_frame",
                "label": "Peak detection evidence frame",
                "url": f"/api/jobs/{latest_job_id}/preview",
            })
    for f in findings:
        if f.get("photo_path"):
            evidence_refs.append({
                "kind": "finding_photo",
                "label": f["description"][:80],
                "timestamp": f.get("timestamp"),
                "url": f"/api/findings/{f['id']}/photo",
            })
    for c in checks:
        if c.get("evidence_path"):
            evidence_refs.append({
                "kind": "ground_check_evidence",
                "label": c["description"][:80],
                "status": c["status"],
                "url": f"/api/ground-checks/{c['id']}/evidence",
            })
    for a in actions:
        if a.get("evidence_path"):
            evidence_refs.append({
                "kind": "action_verification_evidence",
                "label": a["description"][:80],
                "verifier_name": a.get("verifier_name") or "",
                "verified_at": a.get("verified_at"),
                "url": f"/api/actions/{a['id']}/evidence",
            })
    if site_map and site_map.get("current_survey_id"):
        evidence_refs.append({
            "kind": "site_map_survey",
            "label": f"Site map v{site_map.get('version_num') or 1}",
            "url": f"/api/surveys/{site_map['current_survey_id']}/image",
        })

    return {
        "inspection": inspection,
        "site": site,
        "video": video,
        "site_map": site_map,
        "surveys": surveys,
        "survey_changes": survey_changes,
        "findings": findings,
        "summary": summary,
        "tracks": tracks,
        "hazards": hazards,
        "comparison": comparison,
        "checks": checks,
        "decision": decision,
        "decisions": decisions,
        "actions": actions,
        "route_name": route_name,
        "preview_path": preview,
        "evidence_references": evidence_refs,
        "generated_at": utcnow(),
    }


def _handover_payload(bundle: dict) -> dict:
    inspection = bundle["inspection"]
    decision = bundle.get("decision") or {}
    open_hazards = [h for h in (bundle.get("hazards") or []) if h.get("status") == "open"]
    pending_checks = [c for c in (bundle.get("checks") or []) if c.get("status") == "pending"]
    open_actions = [a for a in (bundle.get("actions") or []) if a.get("status") == "open"]
    closed_actions = [a for a in (bundle.get("actions") or []) if a.get("status") == "done"]
    open_changes = [c for c in (bundle.get("survey_changes") or []) if c.get("status") in ("open", "reopened_review")]
    return {
        "inspection": inspection,
        "site": bundle["site"],
        "work_area": inspection.get("work_area") or "",
        "selected_entrance": decision.get("entrance") or inspection.get("entrance") or "",
        "destination": inspection.get("destination") or "",
        "selected_route": bundle.get("route_name") or decision.get("route_id") or "",
        "latest_decision": decision or None,
        "decisions_history": bundle.get("decisions") or [],
        "video": bundle.get("video"),
        "map_version": decision.get("map_version_label") or (
            f"v{bundle['site_map'].get('version_num')}" if bundle.get("site_map") else ""
        ),
        "open_hazards": open_hazards,
        "open_actions": open_actions,
        "closed_actions": closed_actions,
        "pending_ground_checks": pending_checks,
        "survey_changes": open_changes,
        "evidence_references": bundle.get("evidence_references") or [],
        "generated_at": bundle["generated_at"],
    }


@api.get("/reports/inspections/<int:inspection_id>/pdf")
@roles_required("admin", "supervisor", "safety_officer", "project_manager")
def inspection_pdf(inspection_id: int):
    user = get_current_user()
    with db() as conn:
        insp = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (inspection_id,))
        if not insp:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, insp):
            return error("You do not have access to this inspection.", 403)
    bundle = _bundle(inspection_id)
    if not bundle:
        return error("Inspection not found.", 404)
    payload = build_inspection_pdf(bundle)
    filename = f"sitefirst-inspection-{inspection_id}.pdf"
    return Response(
        payload,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api.get("/reports/videos/<int:video_id>/detections.csv")
@roles_required("admin", "supervisor", "safety_officer", "project_manager")
def detections_csv(video_id: int):
    user = get_current_user()
    job_id = request.args.get("job_id", type=int)
    with db() as conn:
        video = query_one(conn, "SELECT * FROM videos WHERE id = ?", (video_id,))
        if not video:
            return error("Video not found.", 404)
        if not can_access_video(conn, user, video):
            return error("You do not have access to this video.", 403)
        if not job_id:
            job = latest_job(video)
            job_id = job["id"] if job else None
        if not job_id:
            return error("No analysis job is available to export.", 404)
        rows = query_all(
            conn,
            """
            SELECT frame, timestamp, track_id, class_id, class_name, confidence, x1, y1, x2, y2
            FROM detections WHERE job_id = ? ORDER BY frame, id
            """,
            (job_id,),
        )
    payload = rows_to_csv(
        ["frame", "timestamp", "track_id", "class_id", "class_name", "confidence", "x1", "y1", "x2", "y2"],
        rows,
    )
    return Response(
        payload,
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="sitefirst-detections-{video_id}.csv"'},
    )


@api.get("/reports/videos/<int:video_id>/tracks.csv")
@roles_required("admin", "supervisor", "safety_officer", "project_manager")
def tracks_csv(video_id: int):
    user = get_current_user()
    with db() as conn:
        video = query_one(conn, "SELECT * FROM videos WHERE id = ?", (video_id,))
        if not video:
            return error("Video not found.", 404)
        if not can_access_video(conn, user, video):
            return error("You do not have access to this video.", 403)
        job = latest_job(video)
        if not job:
            return error("No analysis job is available to export.", 404)
        rows = query_all(conn, "SELECT * FROM tracks WHERE job_id = ? ORDER BY track_id", (job["id"],))
    payload = rows_to_csv(
        [
            "track_id",
            "class_name",
            "avg_confidence",
            "first_frame",
            "last_frame",
            "first_timestamp",
            "last_timestamp",
            "point_count",
        ],
        rows,
    )
    return Response(
        payload,
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="sitefirst-tracks-{video_id}.csv"'},
    )


@api.get("/reports/inspections/<int:inspection_id>")
@roles_required("admin", "supervisor", "safety_officer", "project_manager")
def inspection_summary(inspection_id: int):
    user = get_current_user()
    with db() as conn:
        insp = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (inspection_id,))
        if not insp:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, insp):
            return error("You do not have access to this inspection.", 403)
    bundle = _bundle(inspection_id)
    if not bundle:
        return error("Inspection not found.", 404)
    bundle.pop("preview_path", None)
    return jsonify(bundle)


@api.get("/reports/inspections/<int:inspection_id>/handover")
@roles_required("admin", "supervisor", "safety_officer", "project_manager")
def inspection_handover(inspection_id: int):
    user = get_current_user()
    with db() as conn:
        insp = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (inspection_id,))
        if not insp:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, insp):
            return error("You do not have access to this inspection.", 403)
    bundle = _bundle(inspection_id)
    if not bundle:
        return error("Inspection not found.", 404)
    return jsonify(_handover_payload(bundle))


@api.get("/reports/inspections/<int:inspection_id>/handover.pdf")
@roles_required("admin", "supervisor", "safety_officer", "project_manager")
def inspection_handover_pdf(inspection_id: int):
    user = get_current_user()
    with db() as conn:
        insp = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (inspection_id,))
        if not insp:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, insp):
            return error("You do not have access to this inspection.", 403)
    bundle = _bundle(inspection_id)
    if not bundle:
        return error("Inspection not found.", 404)
    payload = build_handover_pdf(_handover_payload(bundle))
    filename = f"sitefirst-handover-{inspection_id}.pdf"
    return Response(
        payload,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api.get("/reports/inspections/<int:inspection_id>/export.json")
@roles_required("admin", "supervisor", "safety_officer", "project_manager")
def inspection_export_json(inspection_id: int):
    user = get_current_user()
    with db() as conn:
        insp = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (inspection_id,))
        if not insp:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, insp):
            return error("You do not have access to this inspection.", 403)
    bundle = _bundle(inspection_id)
    if not bundle:
        return error("Inspection not found.", 404)
    bundle.pop("preview_path", None)
    bundle["handover"] = _handover_payload(bundle)
    return Response(
        json.dumps(bundle, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="sitefirst-inspection-{inspection_id}-export.json"'},
    )


def _attendance_rows(user: dict, site_id: int | None, date_str: str, status_filter: str):
    from routes.qr import _calc_duration_minutes

    with db() as conn:
        allowed = user_site_ids(conn, user)
        if site_id:
            if site_id not in allowed:
                return None, "You do not have access to this site."
            target = [site_id]
        else:
            target = allowed
        if not target:
            return [], None
        placeholders = ",".join("?" * len(target))
        sql = f"""
            SELECT l.*, u.full_name AS worker_name, u.worker_code, s.name AS site_name
            FROM site_entry_logs l
            JOIN users u ON u.id = l.worker_id
            JOIN sites s ON s.id = l.site_id
            WHERE l.site_id IN ({placeholders})
        """
        params: list = list(target)
        if date_str:
            sql += " AND substr(COALESCE(l.entry_time, l.created_at), 1, 10) = ?"
            params.append(date_str)
        if status_filter:
            sql += " AND l.entry_status = ?"
            params.append(status_filter)
        sql += " ORDER BY l.id DESC LIMIT 500"
        rows = query_all(conn, sql, params)
    for row in rows:
        row["entry_date"] = (row.get("entry_time") or row.get("created_at") or "")[:10]
        row["duration_minutes"] = _calc_duration_minutes(row.get("entry_time"), row.get("exit_time"))
    return rows, None


@api.get("/reports/attendance/csv")
@roles_required("admin", "supervisor", "project_manager", "safety_officer")
def attendance_csv():
    user = get_current_user()
    site_id = request.args.get("site_id", type=int)
    date_str = (request.args.get("date") or "").strip()
    status_filter = (request.args.get("status") or "").strip().lower()
    rows, problem = _attendance_rows(user, site_id, date_str, status_filter)
    if problem:
        return error(problem, 403)
    payload = rows_to_csv(
        ["worker_name", "worker_code", "site_name", "entry_date", "entry_time", "exit_time", "duration_minutes", "entry_status", "verification_status"],
        rows,
    )
    return Response(
        payload,
        mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="sitefirst-attendance.csv"'},
    )


@api.get("/reports/attendance/pdf")
@roles_required("admin", "supervisor", "project_manager", "safety_officer")
def attendance_pdf():
    user = get_current_user()
    site_id = request.args.get("site_id", type=int)
    date_str = (request.args.get("date") or "").strip()
    status_filter = (request.args.get("status") or "").strip().lower()
    rows, problem = _attendance_rows(user, site_id, date_str, status_filter)
    if problem:
        return error(problem, 403)
    subtitle = f"Site attendance report{f' for {date_str}' if date_str else ''} ({len(rows)} record(s))"
    payload = build_attendance_pdf(rows, "Site Attendance Report", subtitle, utcnow())
    return Response(
        payload,
        mimetype="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="sitefirst-attendance.pdf"'},
    )
