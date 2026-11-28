"""Inspections, findings, ground checks and supervisor decisions."""

from __future__ import annotations

import uuid
from pathlib import Path

from flask import jsonify, request, send_file
from werkzeug.utils import secure_filename

from config import uploads_dir
from database import db, log_activity, query_all, query_one, utcnow
from routes.util import api, error, within
from services.auth import (
    can_access_ground_check,
    can_access_inspection,
    can_access_video,
    can_edit_decisions,
    get_current_user,
    has_site_access,
    log_audit,
    login_required,
    notify_site_roles,
    notify_user,
    roles_required,
)

STATUSES = {"draft", "reviewed", "hazard_flagged", "needs_ground_verification"}
DECISIONS = {
    "hold": "hazard_flagged",
    "ground_verification": "needs_ground_verification",
    "proceed": "reviewed",
}
PHYSICAL_TEMPLATES = [
    (
        "Measure atmospheric / gas conditions with calibrated instruments before entry.",
        "high",
        "Not detectable from ordinary drone video. Requires a physical check.",
    ),
    (
        "Verify floor, slab or ground strength where people will walk or plant will stand.",
        "high",
        "Not detectable from ordinary drone video. Requires a physical check.",
    ),
    (
        "Walk the chosen route and confirm openings, barriers and blocked entrances on the ground.",
        "medium",
        "Video can suggest a blockage. Confirm it physically before entry.",
    ),
]


def _inspection(conn, inspection_id):
    return query_one(conn, "SELECT * FROM inspections WHERE id = ?", (inspection_id,))


@api.get("/inspections")
@login_required
def list_inspections():
    user = get_current_user()
    site_id = request.args.get("site_id", type=int)
    sql = "SELECT * FROM inspections"
    params = ()
    if site_id:
        sql += " WHERE site_id = ?"
        params = (site_id,)
    sql += " ORDER BY id DESC"
    with db() as conn:
        rows = query_all(conn, sql, params)
        allowed = [i for i in rows if can_access_inspection(conn, user, i)]
    return jsonify({"inspections": allowed})


@api.post("/inspections")
@roles_required("admin", "supervisor")
def create_inspection():
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    site_id = payload.get("site_id")
    if not name or not site_id:
        return error("Inspection name and site are required.", 400)
    status = payload.get("status") or "draft"
    if status not in STATUSES:
        return error("Unknown inspection status.", 400)
    shared = 1 if payload.get("shared_with_team") else 0
    with db() as conn:
        site = query_one(conn, "SELECT id FROM sites WHERE id = ?", (site_id,))
        if not site:
            return error("Site not found.", 404)
        if not has_site_access(conn, user, int(site_id)):
            return error("You do not have access to this site.", 403)
        if payload.get("video_id"):
            video = query_one(
                conn,
                "SELECT * FROM videos WHERE id = ? AND site_id = ?",
                (payload["video_id"], site_id),
            )
            if not video:
                return error("Selected footage does not belong to this site.", 400)
            if not can_access_video(conn, user, video):
                return error("You do not have access to the selected video.", 403)
        cursor = conn.execute(
            """
            INSERT INTO inspections (
                site_id, video_id, supervisor_id, created_by, shared_with_team,
                name, work_area, job_description, inspection_date,
                supervisor_name, entrance, destination, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                site_id,
                payload.get("video_id"),
                user["id"],
                user["id"],
                shared,
                name,
                payload.get("work_area") or "",
                payload.get("job_description") or "",
                payload.get("inspection_date") or "",
                payload.get("supervisor_name") or user.get("full_name") or user["name"],
                payload.get("entrance") or "",
                payload.get("destination") or "",
                status,
                utcnow(),
            ),
        )
        inspection = _inspection(conn, cursor.lastrowid)
        log_audit(conn, user["id"], "inspection_created", site_id=site_id, record_type="inspection", record_id=inspection["id"])
        log_activity(
            conn,
            "inspection_created",
            f"Created inspection {name}.",
            site_id=site_id,
            video_id=payload.get("video_id"),
            inspection_id=inspection["id"],
        )
    return jsonify(inspection), 201


@api.get("/inspections/<int:inspection_id>")
@login_required
def get_inspection(inspection_id: int):
    user = get_current_user()
    with db() as conn:
        inspection = _inspection(conn, inspection_id)
        if not inspection:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, inspection):
            return error("You do not have permission to view this inspection.", 403)
        inspection["findings"] = query_all(
            conn, "SELECT * FROM findings WHERE inspection_id = ? ORDER BY id", (inspection_id,)
        )
        inspection["checks"] = query_all(
            conn, "SELECT * FROM ground_checks WHERE inspection_id = ? ORDER BY id", (inspection_id,)
        )
        decisions_list = query_all(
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
        inspection["decisions"] = decisions_list
        inspection["decision"] = decisions_list[0] if decisions_list else None
        inspection["actions"] = query_all(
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
        inspection["survey_changes"] = query_all(
            conn,
            "SELECT * FROM survey_changes WHERE site_id = ? AND (inspection_id = ? OR inspection_id IS NULL) ORDER BY id DESC",
            (inspection["site_id"], inspection_id),
        )
        inspection["comparisons"] = query_all(
            conn,
            "SELECT id, video_id, job_id, created_at, results FROM route_comparisons WHERE inspection_id = ? ORDER BY id DESC",
            (inspection_id,),
        )
        inspection["hazards"] = query_all(
            conn,
            """
            SELECT * FROM hazard_events
            WHERE inspection_id = ? OR (inspection_id IS NULL AND video_id = ? AND ? IS NOT NULL)
            ORDER BY id DESC
            """,
            (inspection_id, inspection.get("video_id"), inspection.get("video_id")),
        )
    import json

    for comp in inspection["comparisons"]:
        if isinstance(comp.get("results"), str):
            try:
                comp["results"] = json.loads(comp["results"])
            except json.JSONDecodeError:
                comp["results"] = {}
    for hazard in inspection["hazards"]:
        if isinstance(hazard.get("details"), str):
            try:
                hazard["details"] = json.loads(hazard["details"] or "{}")
            except json.JSONDecodeError:
                hazard["details"] = {}
    for finding in inspection["findings"]:
        if finding.get("photo_path"):
            finding["photo_url"] = f"/api/findings/{finding['id']}/photo"
    for check in inspection["checks"]:
        if check.get("evidence_path"):
            check["evidence_url"] = f"/api/ground-checks/{check['id']}/evidence"
    for action in inspection["actions"]:
        if action.get("evidence_path"):
            action["evidence_url"] = f"/api/actions/{action['id']}/evidence"
    return jsonify(inspection)


@api.put("/inspections/<int:inspection_id>")
@roles_required("admin", "supervisor")
def update_inspection(inspection_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    with db() as conn:
        current = _inspection(conn, inspection_id)
        if not current:
            return error("Inspection not found.", 404)
        owner = current.get("supervisor_id") or current.get("created_by")
        if user["role"] != "admin" and owner != user["id"]:
            return error("Only the owning supervisor or an admin can update this inspection.", 403)
        status = payload.get("status", current["status"])
        if status not in STATUSES:
            return error("Unknown inspection status.", 400)
        shared = (
            (1 if payload["shared_with_team"] else 0)
            if "shared_with_team" in payload
            else (current.get("shared_with_team") or 0)
        )
        conn.execute(
            """
            UPDATE inspections SET
                name = ?, work_area = ?, job_description = ?, inspection_date = ?,
                supervisor_name = ?, entrance = ?, destination = ?, video_id = ?, status = ?,
                shared_with_team = ?
            WHERE id = ?
            """,
            (
                (payload.get("name") or current["name"]).strip(),
                payload.get("work_area", current["work_area"]),
                payload.get("job_description", current["job_description"]),
                payload.get("inspection_date", current["inspection_date"]),
                payload.get("supervisor_name", current["supervisor_name"]),
                payload.get("entrance", current["entrance"]),
                payload.get("destination", current["destination"]),
                payload.get("video_id", current["video_id"]),
                status,
                shared,
                inspection_id,
            ),
        )
        inspection = _inspection(conn, inspection_id)
        log_activity(
            conn,
            "inspection_updated",
            f"Updated inspection {inspection['name']}.",
            site_id=inspection["site_id"],
            inspection_id=inspection_id,
        )
    return jsonify(inspection)


@api.delete("/inspections/<int:inspection_id>")
@roles_required("admin", "supervisor")
def delete_inspection(inspection_id: int):
    user = get_current_user()
    with db() as conn:
        current = _inspection(conn, inspection_id)
        if not current:
            return error("Inspection not found.", 404)
        owner = current.get("supervisor_id") or current.get("created_by")
        if user["role"] != "admin" and owner != user["id"]:
            return error("Only the owning supervisor or an admin can delete this inspection.", 403)
        conn.execute("DELETE FROM inspections WHERE id = ?", (inspection_id,))
        log_audit(conn, user["id"], "inspection_deleted", site_id=current["site_id"], record_type="inspection", record_id=inspection_id)
        log_activity(
            conn,
            "inspection_deleted",
            f"Deleted inspection {current['name']}.",
            site_id=current["site_id"],
        )
    return jsonify({"deleted": inspection_id})


@api.post("/inspections/<int:inspection_id>/findings")
@roles_required("admin", "supervisor", "safety_officer")
def add_finding(inspection_id: int):
    user = get_current_user()
    description = (request.form.get("description") or "").strip()
    if not description and request.is_json:
        payload = request.get_json(silent=True) or {}
        description = (payload.get("description") or "").strip()
        timestamp = payload.get("timestamp")
        upload = None
    else:
        timestamp = request.form.get("timestamp", type=float)
        upload = request.files.get("photo")
    if not description:
        return error("Describe the finding.", 400)
    photo_path = None
    if upload and upload.filename:
        extension = Path(secure_filename(upload.filename)).suffix.lower() or ".jpg"
        if extension not in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
            return error("Finding photos must be JPG, PNG or WEBP.", 400)
        photo_path = uploads_dir() / "evidence" / f"finding-{uuid.uuid4().hex}{extension}"
        photo_path.parent.mkdir(parents=True, exist_ok=True)
        upload.save(photo_path)
    with db() as conn:
        inspection = _inspection(conn, inspection_id)
        if not inspection:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, inspection):
            return error("You do not have permission for this inspection.", 403)
        cursor = conn.execute(
            "INSERT INTO findings (inspection_id, description, timestamp, photo_path, created_at) VALUES (?, ?, ?, ?, ?)",
            (inspection_id, description, timestamp, str(photo_path) if photo_path else None, utcnow()),
        )
        finding = query_one(conn, "SELECT * FROM findings WHERE id = ?", (cursor.lastrowid,))
        log_activity(
            conn,
            "finding_added",
            description[:160],
            site_id=inspection["site_id"],
            video_id=inspection["video_id"],
            inspection_id=inspection_id,
            payload={
                "finding_id": finding["id"],
                "timestamp": timestamp,
                "photo_url": f"/api/findings/{finding['id']}/photo" if photo_path else None,
            },
        )
    if finding.get("photo_path"):
        finding["photo_url"] = f"/api/findings/{finding['id']}/photo"
    return jsonify(finding), 201


@api.get("/findings/<int:finding_id>/photo")
@login_required
def finding_photo(finding_id: int):
    user = get_current_user()
    with db() as conn:
        finding = query_one(conn, "SELECT * FROM findings WHERE id = ?", (finding_id,))
        if not finding or not finding.get("photo_path"):
            return error("No photo is attached to this finding.", 404)
        insp = _inspection(conn, finding["inspection_id"])
        if not can_access_inspection(conn, user, insp):
            return error("You do not have permission to view this evidence.", 403)
    return send_file(within(uploads_dir(), Path(finding["photo_path"])))


@api.get("/ground-checks")
@login_required
def list_checks():
    user = get_current_user()
    inspection_id = request.args.get("inspection_id", type=int)
    site_id = request.args.get("site_id", type=int)
    sql = """
        SELECT g.*, i.name AS inspection_name, i.site_id AS insp_site_id, s.name AS site_name,
               u.full_name AS assigned_user_name, u.worker_code AS assigned_worker_code
        FROM ground_checks g
        JOIN inspections i ON i.id = g.inspection_id
        JOIN sites s ON s.id = i.site_id
        LEFT JOIN users u ON u.id = g.assigned_to
        WHERE 1 = 1
    """
    params = []
    if inspection_id:
        sql += " AND g.inspection_id = ?"
        params.append(inspection_id)
    if site_id:
        sql += " AND i.site_id = ?"
        params.append(site_id)
    sql += " ORDER BY g.id DESC"
    with db() as conn:
        rows = query_all(conn, sql, params)
        checks = []
        for c in rows:
            c["site_id"] = c.get("site_id") or c.get("insp_site_id")
            if can_access_ground_check(conn, user, c):
                if c.get("evidence_path"):
                    c["evidence_url"] = f"/api/ground-checks/{c['id']}/evidence"
                checks.append(c)
    return jsonify({"checks": checks})


@api.post("/inspections/<int:inspection_id>/ground-checks")
@roles_required("admin", "supervisor")
def add_check(inspection_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    description = (payload.get("description") or "").strip()
    if not description:
        return error("Describe the ground check.", 400)
    priority = payload.get("priority") or "medium"
    if priority not in {"low", "medium", "high"}:
        return error("Priority must be low, medium or high.", 400)
    assigned_to = payload.get("assigned_to")
    with db() as conn:
        inspection = _inspection(conn, inspection_id)
        if not inspection:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, inspection):
            return error("You do not have permission for this inspection.", 403)
        assignee_name = (payload.get("assignee") or "").strip()
        if assigned_to:
            worker = query_one(conn, "SELECT * FROM users WHERE id = ?", (int(assigned_to),))
            if not worker:
                return error("Assigned user not found.", 404)
            if not assignee_name:
                assignee_name = worker.get("full_name") or worker["name"]
        cursor = conn.execute(
            """
            INSERT INTO ground_checks (
                site_id, inspection_id, assigned_to, assigned_by,
                description, assignee, priority, due_date, status, notes, requires_physical, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
            """,
            (
                inspection["site_id"],
                inspection_id,
                int(assigned_to) if assigned_to else None,
                user["id"],
                description,
                assignee_name,
                priority,
                payload.get("due_date") or "",
                payload.get("notes") or "",
                1 if payload.get("requires_physical", True) else 0,
                utcnow(),
            ),
        )
        check = query_one(conn, "SELECT * FROM ground_checks WHERE id = ?", (cursor.lastrowid,))
        log_audit(conn, user["id"], "ground_check_assigned", site_id=inspection["site_id"], record_type="ground_check", record_id=check["id"])
        log_activity(
            conn,
            "ground_check_assigned",
            f"Assigned ground check: {description[:140]}",
            site_id=inspection["site_id"],
            inspection_id=inspection_id,
            payload={"check_id": check["id"], "assigned_to": assigned_to},
        )
        if assigned_to:
            notify_user(
                conn,
                int(assigned_to),
                "New ground verification task",
                f"Assigned on {inspection['name']}: {description[:140]}",
                site_id=inspection["site_id"],
                link_path="/ground",
            )
    return jsonify(check), 201


@api.post("/inspections/<int:inspection_id>/ground-checks/standard")
@roles_required("admin", "supervisor")
def add_standard_checks(inspection_id: int):
    user = get_current_user()
    with db() as conn:
        inspection = _inspection(conn, inspection_id)
        if not inspection:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, inspection):
            return error("You do not have permission for this inspection.", 403)
        created = []
        for description, priority, notes in PHYSICAL_TEMPLATES:
            cursor = conn.execute(
                """
                INSERT INTO ground_checks (
                    site_id, inspection_id, assigned_by, description, assignee, priority, due_date, status, notes, requires_physical, created_at
                ) VALUES (?, ?, ?, ?, '', ?, '', 'pending', ?, 1, ?)
                """,
                (inspection["site_id"], inspection_id, user["id"], description, priority, notes, utcnow()),
            )
            created.append(query_one(conn, "SELECT * FROM ground_checks WHERE id = ?", (cursor.lastrowid,)))
        log_activity(
            conn,
            "ground_check_assigned",
            "Added standard physical checks (gas, floor strength, route walk-down).",
            site_id=inspection["site_id"],
            inspection_id=inspection_id,
        )
    return jsonify({"checks": created}), 201


@api.put("/ground-checks/<int:check_id>")
@login_required
def update_check(check_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    if request.form:
        payload = {**payload, **request.form.to_dict()}
    status = payload.get("status")
    if status and status not in {"pending", "verified", "failed", "waived"}:
        return error("Unknown verification status.", 400)
    evidence = request.files.get("evidence") if request.files else None
    evidence_path = None
    if evidence and evidence.filename:
        extension = Path(secure_filename(evidence.filename)).suffix.lower() or ".bin"
        evidence_path = uploads_dir() / "evidence" / f"check-{uuid.uuid4().hex}{extension}"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        evidence.save(evidence_path)
    with db() as conn:
        current = query_one(conn, "SELECT * FROM ground_checks WHERE id = ?", (check_id,))
        if not current:
            return error("Ground check not found.", 404)
        inspection = _inspection(conn, current["inspection_id"])
        if not can_access_ground_check(conn, user, current, inspection):
            if evidence_path and evidence_path.exists():
                evidence_path.unlink()
            return error("You do not have permission to update this ground check.", 403)
        if user["role"] == "worker":
            # Workers can only mark their own assigned check completed/pending and attach notes/evidence
            next_status = status if status in {"pending", "verified"} else current["status"]
            next_desc = current["description"]
            next_assignee = current["assignee"]
            next_assigned_to = current.get("assigned_to")
            next_priority = current["priority"]
            next_due = current["due_date"]
        else:
            next_status = status or current["status"]
            next_desc = payload.get("description") or current["description"]
            next_assignee = payload.get("assignee", current["assignee"])
            next_assigned_to = payload.get("assigned_to", current.get("assigned_to"))
            next_priority = payload.get("priority") or current["priority"]
            next_due = payload.get("due_date", current["due_date"])

        completed_by = user["id"] if next_status == "verified" else current.get("completed_by")
        completed_at = utcnow() if next_status == "verified" else current.get("completed_at")
        conn.execute(
            """
            UPDATE ground_checks
            SET description = ?, assignee = ?, assigned_to = ?, priority = ?, due_date = ?, status = ?, notes = ?,
                evidence_path = COALESCE(?, evidence_path), completed_by = ?, completed_at = ?
            WHERE id = ?
            """,
            (
                next_desc,
                next_assignee,
                next_assigned_to,
                next_priority,
                next_due,
                next_status,
                payload.get("notes", current["notes"]),
                str(evidence_path) if evidence_path else None,
                completed_by,
                completed_at,
                check_id,
            ),
        )
        updated = query_one(conn, "SELECT * FROM ground_checks WHERE id = ?", (check_id,))
        log_audit(conn, user["id"], "ground_check_updated", site_id=inspection["site_id"] if inspection else None, record_type="ground_check", record_id=check_id, details=f"status={updated['status']}")
        log_activity(
            conn,
            "ground_check_updated",
            f"Ground check {updated['status']}: {updated['description'][:120]}",
            site_id=inspection["site_id"] if inspection else None,
            inspection_id=current["inspection_id"],
            payload={"check_id": check_id, "status": updated["status"]},
        )
        if inspection and next_status == "verified":
            notify_site_roles(
                conn,
                inspection["site_id"],
                ("supervisor", "safety_officer"),
                "Ground check completed",
                f"{user.get('full_name') or user['name']} completed ground check: {updated['description'][:100]}",
                exclude_user_id=user["id"],
                link_path=f"/inspections/{inspection['id']}",
            )
    if updated.get("evidence_path"):
        updated["evidence_url"] = f"/api/ground-checks/{check_id}/evidence"
    return jsonify(updated)


@api.post("/ground-checks/<int:check_id>/reopen")
@roles_required("admin", "supervisor", "safety_officer")
def reopen_check(check_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    reason = (payload.get("reason") or "Site conditions changed; re-verification required.").strip()
    with db() as conn:
        current = query_one(conn, "SELECT * FROM ground_checks WHERE id = ?", (check_id,))
        if not current:
            return error("Ground check not found.", 404)
        inspection = _inspection(conn, current["inspection_id"])
        if not can_access_ground_check(conn, user, current, inspection):
            return error("You do not have permission for this ground check.", 403)
        conn.execute(
            "UPDATE ground_checks SET status = 'pending', notes = ? WHERE id = ?",
            (reason, check_id),
        )
        if inspection and inspection["status"] == "reviewed":
            conn.execute(
                "UPDATE inspections SET status = 'needs_ground_verification' WHERE id = ?",
                (inspection["id"],),
            )
        updated = query_one(conn, "SELECT * FROM ground_checks WHERE id = ?", (check_id,))
        log_activity(
            conn,
            "ground_check_reopened",
            f"Reopened ground check: {updated['description'][:120]} ({reason[:80]})",
            site_id=inspection["site_id"] if inspection else None,
            inspection_id=current["inspection_id"],
            payload={"check_id": check_id, "reason": reason},
        )
    return jsonify(updated)


@api.get("/ground-checks/<int:check_id>/evidence")
@login_required
def check_evidence(check_id: int):
    user = get_current_user()
    with db() as conn:
        check = query_one(conn, "SELECT * FROM ground_checks WHERE id = ?", (check_id,))
        if not check or not check.get("evidence_path"):
            return error("No evidence file is attached.", 404)
        inspection = _inspection(conn, check["inspection_id"])
        if not can_access_ground_check(conn, user, check, inspection):
            return error("You do not have permission to view this evidence.", 403)
    return send_file(within(uploads_dir(), Path(check["evidence_path"])), as_attachment=False)


@api.post("/inspections/<int:inspection_id>/decision")
@login_required
def record_decision(inspection_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    decision = payload.get("decision")
    if decision not in DECISIONS:
        return error("Choose hold, ground verification, or proceed after review.", 400)
    if not payload.get("acknowledged"):
        return error("Confirm that AI output is decision support and does not approve entry by itself.", 400)
    reason = (payload.get("reason") or "").strip()
    supervisor = (payload.get("supervisor_name") or user.get("full_name") or user["name"] or "").strip()
    if len(reason) < 10:
        return error("Record a decision reason of at least 10 characters.", 400)
    if not supervisor:
        return error("Enter the supervisor name.", 400)
    follow_ups = payload.get("follow_ups") or []
    if isinstance(follow_ups, str):
        follow_ups = [line.strip() for line in follow_ups.split("\n") if line.strip()]
    with db() as conn:
        inspection = _inspection(conn, inspection_id)
        if not inspection:
            return error("Inspection not found.", 404)
        if not can_edit_decisions(conn, user, inspection["site_id"]) or not can_access_inspection(conn, user, inspection):
            return error("You do not have permission to record operational decisions for this inspection.", 403)
        open_hazards = conn.execute(
            """
            SELECT COUNT(*) FROM hazard_events
            WHERE status = 'open' AND (inspection_id = ? OR (inspection_id IS NULL AND video_id = ?))
            """,
            (inspection_id, inspection["video_id"]),
        ).fetchone()[0]
        if decision == "proceed" and open_hazards:
            return error(
                "Resolve or dismiss open review items before choosing proceed. Hold the job or request ground verification instead.",
                400,
            )
        video_id = payload.get("video_id") or inspection.get("video_id")
        site_map = query_one(
            conn,
            "SELECT current_survey_id, version_num FROM site_maps WHERE site_id = ?",
            (inspection["site_id"],),
        )
        survey_id = payload.get("survey_id") or (site_map.get("current_survey_id") if site_map else None)
        map_version_label = ""
        if survey_id:
            survey = query_one(conn, "SELECT version_num, label FROM site_surveys WHERE id = ?", (survey_id,))
            if survey:
                map_version_label = f"v{survey['version_num']} ({survey['label']})"
        elif site_map:
            map_version_label = f"v{site_map.get('version_num') or 1}"

        cursor = conn.execute(
            """
            INSERT INTO decisions (
                inspection_id, decision, route_id, video_id, survey_id, map_version_label,
                entrance, reason, supervisor_name, acknowledged, follow_ups, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                inspection_id,
                decision,
                payload.get("route_id"),
                video_id,
                survey_id,
                map_version_label,
                payload.get("entrance") or inspection.get("entrance"),
                reason,
                supervisor,
                "\n".join(follow_ups),
                utcnow(),
            ),
        )
        decision_id = cursor.lastrowid
        for item in follow_ups:
            act_cur = conn.execute(
                """
                INSERT INTO corrective_actions (
                    inspection_id, decision_id, route_id, action_type, description, assignee, status, due_date, created_at
                ) VALUES (?, ?, ?, 'other', ?, ?, 'open', ?, ?)
                """,
                (
                    inspection_id,
                    decision_id,
                    payload.get("route_id"),
                    item,
                    payload.get("assignee") or "",
                    payload.get("due_date") or "",
                    utcnow(),
                ),
            )
            log_activity(
                conn,
                "action_assigned",
                f"Assigned action: {item[:120]}",
                site_id=inspection["site_id"],
                video_id=video_id,
                inspection_id=inspection_id,
                payload={"action_id": act_cur.lastrowid, "route_id": payload.get("route_id"), "assignee": payload.get("assignee") or ""},
            )
        conn.execute(
            "UPDATE inspections SET status = ?, supervisor_name = ?, entrance = COALESCE(?, entrance) WHERE id = ?",
            (DECISIONS[decision], supervisor, payload.get("entrance"), inspection_id),
        )
        saved = query_one(conn, "SELECT * FROM decisions WHERE id = ?", (decision_id,))
        log_activity(
            conn,
            "supervisor_decision",
            f"{supervisor} recorded decision: {decision.replace('_', ' ')}.",
            site_id=inspection["site_id"],
            video_id=video_id,
            inspection_id=inspection_id,
            payload={
                "decision_id": decision_id,
                "decision": decision,
                "route_id": payload.get("route_id"),
                "video_id": video_id,
                "survey_id": survey_id,
                "map_version_label": map_version_label,
            },
        )
    return jsonify(saved), 201


ACTION_TYPES = {"clear_entrance", "review_crossing", "change_walkway", "other"}


@api.post("/inspections/<int:inspection_id>/actions")
@roles_required("admin", "supervisor", "safety_officer")
def create_action(inspection_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    description = (payload.get("description") or "").strip()
    action_type = payload.get("action_type") or "other"
    if not description:
        return error("Describe the corrective action.", 400)
    if action_type not in ACTION_TYPES:
        return error("Unknown action type.", 400)
    with db() as conn:
        inspection = _inspection(conn, inspection_id)
        if not inspection:
            return error("Inspection not found.", 404)
        if not can_access_inspection(conn, user, inspection):
            return error("You do not have permission for this inspection.", 403)
        cursor = conn.execute(
            """
            INSERT INTO corrective_actions (
                inspection_id, route_id, action_type, description, assignee, status, due_date, created_at
            ) VALUES (?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (
                inspection_id,
                payload.get("route_id") or None,
                action_type,
                description,
                (payload.get("assignee") or "").strip(),
                (payload.get("due_date") or "").strip(),
                utcnow(),
            ),
        )
        action = query_one(conn, "SELECT * FROM corrective_actions WHERE id = ?", (cursor.lastrowid,))
        log_activity(
            conn,
            "action_assigned",
            f"Assigned {action_type.replace('_', ' ')} to {action.get('assignee') or 'crew'}: {description[:120]}",
            site_id=inspection["site_id"],
            video_id=inspection.get("video_id"),
            inspection_id=inspection_id,
            payload={
                "action_id": action["id"],
                "action_type": action_type,
                "route_id": payload.get("route_id") or None,
                "assignee": action.get("assignee") or "",
            },
        )
    return jsonify(action), 201


@api.put("/actions/<int:action_id>")
@roles_required("admin", "supervisor", "safety_officer")
def update_action(action_id: int):
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    if request.form:
        payload = {**payload, **request.form.to_dict()}
    status = payload.get("status")
    if status and status not in {"open", "done", "cancelled"}:
        return error("Status must be open, done or cancelled.", 400)
    evidence = request.files.get("evidence") if request.files else None
    evidence_path = None
    if evidence and evidence.filename:
        extension = Path(secure_filename(evidence.filename)).suffix.lower() or ".bin"
        evidence_path = uploads_dir() / "evidence" / f"action-{uuid.uuid4().hex}{extension}"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        evidence.save(evidence_path)

    with db() as conn:
        action = query_one(conn, "SELECT * FROM corrective_actions WHERE id = ?", (action_id,))
        if not action:
            if evidence_path and evidence_path.exists():
                evidence_path.unlink()
            return error("Action not found.", 404)
        inspection = _inspection(conn, action["inspection_id"])
        if not can_access_inspection(conn, user, inspection):
            if evidence_path and evidence_path.exists():
                evidence_path.unlink()
            return error("You do not have permission for this inspection.", 403)
        next_status = status or action["status"]
        verifier_name = (
            payload.get("verifier_name")
            if "verifier_name" in payload
            else (action.get("verifier_name") or "")
        ).strip()
        verification_notes = (
            payload.get("verification_notes")
            if "verification_notes" in payload
            else (action.get("verification_notes") or "")
        ).strip()
        final_evidence = str(evidence_path) if evidence_path else action.get("evidence_path")

        if next_status == "done":
            if not verifier_name or not final_evidence:
                if evidence_path and evidence_path.exists():
                    evidence_path.unlink()
                return error(
                    "Save later verification evidence and enter the verifier's name before closing this action.",
                    400,
                )

        verified_at = utcnow() if next_status == "done" else action.get("verified_at")
        conn.execute(
            """
            UPDATE corrective_actions
            SET status = ?, assignee = ?, description = ?, verifier_name = ?,
                verification_notes = ?, evidence_path = COALESCE(?, evidence_path), verified_at = ?
            WHERE id = ?
            """,
            (
                next_status,
                payload.get("assignee", action["assignee"]),
                payload.get("description") or action["description"],
                verifier_name,
                verification_notes,
                str(evidence_path) if evidence_path else None,
                verified_at,
                action_id,
            ),
        )
        updated = query_one(conn, "SELECT * FROM corrective_actions WHERE id = ?", (action_id,))
        ev_url = f"/api/actions/{action_id}/evidence" if updated.get("evidence_path") else None
        event_name = "action_closed" if next_status == "done" else "corrective_action_updated"
        msg = (
            f"Verified and closed action '{updated['description'][:100]}' (verifier: {verifier_name})."
            if next_status == "done"
            else f"Corrective action marked {next_status}."
        )
        log_activity(
            conn,
            event_name,
            msg,
            site_id=inspection["site_id"] if inspection else None,
            video_id=inspection.get("video_id") if inspection else None,
            inspection_id=action["inspection_id"],
            payload={
                "action_id": action_id,
                "verifier_name": verifier_name,
                "evidence_url": ev_url,
                "route_id": updated.get("route_id"),
            },
        )
    if updated.get("evidence_path"):
        updated["evidence_url"] = f"/api/actions/{action_id}/evidence"
    return jsonify(updated)


@api.get("/actions/<int:action_id>/evidence")
@login_required
def action_evidence(action_id: int):
    user = get_current_user()
    with db() as conn:
        action = query_one(conn, "SELECT * FROM corrective_actions WHERE id = ?", (action_id,))
        if not action or not action.get("evidence_path"):
            return error("No evidence file is attached to this action.", 404)
        inspection = _inspection(conn, action["inspection_id"])
        if not can_access_inspection(conn, user, inspection):
            return error("You do not have permission to view this evidence.", 403)
    return send_file(within(uploads_dir(), Path(action["evidence_path"])), as_attachment=False)
