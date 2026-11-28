"""QR-based construction site entry/exit sessions, scanning verification and live attendance."""

from __future__ import annotations

import base64
import io
import json
import secrets
from datetime import datetime, timedelta, timezone

import qrcode
from flask import Response, jsonify, request

from config import ENTRY_STATUSES
from database import db, log_activity, query_all, query_one, utcnow
from routes.util import api, error
from services.auth import (
    check_rate_limit,
    decrypt_qr_token,
    encrypt_qr_token,
    get_current_user,
    has_site_access,
    hash_token,
    log_audit,
    login_required,
    notify_site_roles,
    notify_user,
    roles_required,
    user_site_ids,
)


def _extract_token(raw_input: str) -> str:
    raw = (raw_input or "").strip()
    if not raw:
        return ""
    if raw.startswith("{"):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and obj.get("token"):
                return str(obj["token"]).strip()
        except json.JSONDecodeError:
            pass
    return raw


def _qr_png_bytes(payload_obj: dict) -> bytes:
    img = qrcode.make(json.dumps(payload_obj, separators=(",", ":")))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _qr_data_url(payload_obj: dict) -> str:
    b64 = base64.b64encode(_qr_png_bytes(payload_obj)).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _calc_duration_minutes(entry_time: str | None, exit_time: str | None) -> float | None:
    if not entry_time or not exit_time:
        return None
    try:
        t0 = datetime.fromisoformat(entry_time)
        t1 = datetime.fromisoformat(exit_time)
        return round(max(0.0, (t1 - t0).total_seconds() / 60.0), 1)
    except ValueError:
        return None


def _session_public(row: dict, include_qr: bool = True) -> dict:
    now = utcnow()
    active = row.get("revoked_at") is None and row["expires_at"] > now
    data = {
        "id": row["id"],
        "site_id": row["site_id"],
        "site_name": row.get("site_name") or "",
        "session_type": row["session_type"],
        "duration_minutes": row.get("duration_minutes") or 15,
        "expires_at": row["expires_at"],
        "revoked_at": row.get("revoked_at"),
        "created_at": row["created_at"],
        "active": active,
    }
    if include_qr and active and row.get("token_enc"):
        try:
            raw_token = decrypt_qr_token(row["token_enc"])
            payload = {"sitefirst_qr": 1, "token": raw_token, "type": row["session_type"], "site_id": row["site_id"]}
            data["qr_image_data_url"] = _qr_data_url(payload)
            data["token"] = raw_token
        except Exception:
            pass
    return data


@api.put("/sites/<int:site_id>/entry-status")
@roles_required("admin", "supervisor", "safety_officer")
def update_site_entry_status(site_id: int):
    actor = get_current_user()
    payload = request.get_json(silent=True) or {}
    entry_status = (payload.get("entry_status") or "").strip().lower()
    if entry_status not in ENTRY_STATUSES:
        return error("Entry status must be open, restricted or closed.", 400)
    reason = (payload.get("restriction_reason") or "").strip()
    announcements = (payload.get("safety_announcements") or "").strip()

    with db() as conn:
        if not has_site_access(conn, actor, site_id):
            return error("You do not have permission for this site.", 403)
        site = query_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
        if not site:
            return error("Site not found.", 404)
        allow_override = (
            1 if payload.get("allow_supervisor_override", site.get("allow_supervisor_override", 1)) else 0
        )
        conn.execute(
            """
            UPDATE sites
            SET entry_status = ?, restriction_reason = ?, safety_announcements = ?, allow_supervisor_override = ?
            WHERE id = ?
            """,
            (
                entry_status,
                reason if "restriction_reason" in payload else (site.get("restriction_reason") or ""),
                announcements if "safety_announcements" in payload else (site.get("safety_announcements") or ""),
                allow_override,
                site_id,
            ),
        )
        updated = query_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
        log_audit(
            conn,
            actor["id"],
            "site_entry_status_changed",
            site_id=site_id,
            record_type="site",
            record_id=site_id,
            details=f"Entry status set to {entry_status}: {reason}",
        )
        log_activity(
            conn,
            "site_entry_status_changed",
            f"Site {site['name']} entry status changed to {entry_status.upper()}.",
            site_id=site_id,
            payload={"entry_status": entry_status, "reason": reason},
        )
        if entry_status in {"restricted", "closed"}:
            notify_site_roles(
                conn,
                site_id,
                ("supervisor", "safety_officer", "worker", "project_manager"),
                f"Site entry {entry_status}: {site['name']}",
                reason or f"Entry status changed to {entry_status.upper()} by {actor.get('full_name') or actor['name']}.",
                exclude_user_id=actor["id"],
                link_path="/",
            )
        elif announcements and announcements != (site.get("safety_announcements") or ""):
            notify_site_roles(
                conn,
                site_id,
                ("worker", "safety_officer", "supervisor"),
                f"Safety announcement — {site['name']}",
                announcements,
                exclude_user_id=actor["id"],
                link_path="/",
            )
    return jsonify({"site": updated})


@api.get("/qr/sessions")
@roles_required("admin", "supervisor", "safety_officer")
def list_qr_sessions():
    actor = get_current_user()
    site_id = request.args.get("site_id", type=int)
    with db() as conn:
        allowed_sites = user_site_ids(conn, actor)
        if site_id:
            if site_id not in allowed_sites:
                return error("You do not have access to this site.", 403)
            target_sites = [site_id]
        else:
            target_sites = allowed_sites
        if not target_sites:
            return jsonify({"sessions": []})
        placeholders = ",".join("?" * len(target_sites))
        rows = query_all(
            conn,
            f"""
            SELECT q.*, s.name AS site_name
            FROM qr_sessions q
            JOIN sites s ON s.id = q.site_id
            WHERE q.site_id IN ({placeholders})
            ORDER BY q.id DESC LIMIT 40
            """,
            target_sites,
        )
    include_qr = actor["role"] in {"admin", "supervisor"}
    return jsonify({"sessions": [_session_public(r, include_qr=include_qr) for r in rows]})


@api.post("/qr/sessions")
@roles_required("admin", "supervisor")
def create_qr_session():
    actor = get_current_user()
    payload = request.get_json(silent=True) or {}
    site_id = payload.get("site_id")
    session_type = (payload.get("session_type") or "entry").strip().lower()
    duration = int(payload.get("duration_minutes") or 15)
    duration = max(1, min(1440, duration))
    regenerate = payload.get("regenerate", True)

    if not site_id:
        return error("Select a construction site.", 400)
    if session_type not in {"entry", "exit"}:
        return error("Session type must be entry or exit.", 400)

    with db() as conn:
        if not has_site_access(conn, actor, int(site_id)):
            return error("You are not authorized to generate QR codes for this site.", 403)
        site = query_one(conn, "SELECT * FROM sites WHERE id = ?", (int(site_id),))
        if not site:
            return error("Site not found.", 404)
        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
        now = now_dt.isoformat()
        expires = (now_dt + timedelta(minutes=duration)).isoformat()

        if regenerate:
            conn.execute(
                """
                UPDATE qr_sessions SET revoked_at = ?
                WHERE site_id = ? AND session_type = ? AND revoked_at IS NULL
                """,
                (now, int(site_id), session_type),
            )

        raw_token = secrets.token_urlsafe(32)
        cur = conn.execute(
            """
            INSERT INTO qr_sessions (
                site_id, created_by, token_hash, token_enc, session_type, duration_minutes, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(site_id),
                actor["id"],
                hash_token(raw_token),
                encrypt_qr_token(raw_token),
                session_type,
                duration,
                expires,
                now,
            ),
        )
        row = query_one(
            conn,
            "SELECT q.*, s.name AS site_name FROM qr_sessions q JOIN sites s ON s.id = q.site_id WHERE q.id = ?",
            (cur.lastrowid,),
        )
        log_audit(
            conn,
            actor["id"],
            f"qr_{session_type}_generated",
            site_id=int(site_id),
            record_type="qr_session",
            record_id=row["id"],
            details=f"Valid {duration} min until {expires}",
        )
        log_activity(
            conn,
            f"qr_{session_type}_generated",
            f"Generated {session_type.upper()} QR session for {site['name']} ({duration} min).",
            site_id=int(site_id),
            payload={"qr_session_id": row["id"], "expires_at": expires},
        )
        notify_site_roles(
            conn,
            int(site_id),
            ("supervisor", "safety_officer"),
            f"{session_type.upper()} QR code generated",
            f"A new {session_type} QR code for {site['name']} is active for {duration} minutes.",
            exclude_user_id=actor["id"],
            link_path="/qr-management",
        )
    return jsonify({"session": _session_public(row, include_qr=True)}), 201


@api.get("/qr/sessions/<int:session_id>/image")
@roles_required("admin", "supervisor")
def qr_session_image(session_id: int):
    actor = get_current_user()
    with db() as conn:
        row = query_one(conn, "SELECT * FROM qr_sessions WHERE id = ?", (session_id,))
    if not row:
        return error("QR session not found.", 404)
    if not has_site_access(conn, actor, row["site_id"]):
        return error("Forbidden.", 403)
    if not row.get("token_enc"):
        return error("QR image unavailable.", 404)
    raw_token = decrypt_qr_token(row["token_enc"])
    png = _qr_png_bytes(
        {"sitefirst_qr": 1, "token": raw_token, "type": row["session_type"], "site_id": row["site_id"]}
    )
    return Response(png, mimetype="image/png")


@api.post("/qr/sessions/<int:session_id>/revoke")
@roles_required("admin", "supervisor")
def revoke_qr_session(session_id: int):
    actor = get_current_user()
    with db() as conn:
        row = query_one(
            conn,
            "SELECT q.*, s.name AS site_name FROM qr_sessions q JOIN sites s ON s.id = q.site_id WHERE q.id = ?",
            (session_id,),
        )
        if not row:
            return error("QR session not found.", 404)
        if not has_site_access(conn, actor, row["site_id"]):
            return error("Forbidden.", 403)
        now = utcnow()
        if not row.get("revoked_at"):
            conn.execute("UPDATE qr_sessions SET revoked_at = ? WHERE id = ?", (now, session_id))
            log_audit(
                conn,
                actor["id"],
                "qr_session_revoked",
                site_id=row["site_id"],
                record_type="qr_session",
                record_id=session_id,
            )
            notify_site_roles(
                conn,
                row["site_id"],
                ("supervisor", "safety_officer"),
                f"{row['session_type'].upper()} QR revoked",
                f"QR session #{session_id} for {row['site_name']} was revoked.",
                exclude_user_id=actor["id"],
                link_path="/qr-management",
            )
        updated = query_one(
            conn,
            "SELECT q.*, s.name AS site_name FROM qr_sessions q JOIN sites s ON s.id = q.site_id WHERE q.id = ?",
            (session_id,),
        )
    return jsonify({"session": _session_public(updated, include_qr=False)})


def _evaluate_scan(conn, worker: dict, raw_input: str, expected_type: str | None = None):
    """Run complete server-side QR verification; return (result_dict, error_message, status_code)."""
    token = _extract_token(raw_input)
    if not token:
        return None, "Invalid QR code.", 400
    qr = query_one(conn, "SELECT * FROM qr_sessions WHERE token_hash = ?", (hash_token(token),))
    if not qr:
        return None, "Invalid QR code.", 404
    if expected_type and qr["session_type"] != expected_type:
        return qr, f"Invalid QR code. Expected {expected_type} QR, got {qr['session_type']} QR.", 400
    if qr.get("revoked_at"):
        return qr, "QR code revoked.", 400
    now = utcnow()
    if qr["expires_at"] <= now:
        return qr, "QR code expired.", 400

    site = query_one(conn, "SELECT * FROM sites WHERE id = ?", (qr["site_id"],))
    if not site:
        return qr, "Site not found.", 404
    if (worker.get("account_status") or "active") != "active":
        return qr, "Worker account is not active.", 403
    if not has_site_access(conn, worker, site["id"]):
        return qr, "Worker not assigned to this site.", 403

    pending_checks = conn.execute(
        """
        SELECT COUNT(*) FROM ground_checks
        WHERE site_id = ? AND status = 'pending'
        """,
        (site["id"],),
    ).fetchone()[0]

    if qr["session_type"] == "entry":
        active_entry = query_one(
            conn,
            """
            SELECT * FROM site_entry_logs
            WHERE worker_id = ? AND site_id = ? AND entry_status = 'inside' AND exit_time IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (worker["id"], site["id"]),
        )
        if active_entry:
            return qr, "Already checked in.", 409

        entry_status = (site.get("entry_status") or "open").lower()
        if entry_status == "closed":
            return qr, "Site entry closed.", 403
        if entry_status == "restricted":
            reason = site.get("restriction_reason") or "Contact your site supervisor."
            return qr, f"Site entry currently restricted. {reason}", 403

        flagged_insp = conn.execute(
            """
            SELECT id FROM inspections
            WHERE site_id = ? AND status = 'hazard_flagged'
            ORDER BY id DESC LIMIT 1
            """,
            (site["id"],),
        ).fetchone()
        reviewed_insp = conn.execute(
            """
            SELECT id FROM inspections
            WHERE site_id = ? AND status = 'reviewed'
            ORDER BY id DESC LIMIT 1
            """,
            (site["id"],),
        ).fetchone()
        if flagged_insp and (not reviewed_insp or flagged_insp["id"] > reviewed_insp["id"]):
            return qr, "Entry not approved.", 403

        approved_routes = query_all(
            conn,
            "SELECT id, name, entrance, destination FROM routes WHERE site_id = ? AND approval_status = 'approved' ORDER BY id",
            (site["id"],),
        )
        return {
            "verified": True,
            "qr": qr,
            "site": site,
            "pending_checks_count": pending_checks,
            "approved_routes": approved_routes,
        }, None, 200

    # Exit scan checks
    active_entry = query_one(
        conn,
        """
        SELECT * FROM site_entry_logs
        WHERE worker_id = ? AND site_id = ? AND entry_status = 'inside' AND exit_time IS NULL
        ORDER BY id DESC LIMIT 1
        """,
        (worker["id"], site["id"]),
    )
    if not active_entry:
        return qr, "No active entry found. Cannot exit without a valid previous entry.", 400
    return {
        "verified": True,
        "qr": qr,
        "site": site,
        "active_entry": active_entry,
        "pending_checks_count": pending_checks,
    }, None, 200


def _record_rejection(conn, worker: dict, qr: dict | None, reason: str) -> None:
    site_id = qr["site_id"] if qr else None
    now = utcnow()
    if site_id:
        conn.execute(
            """
            INSERT INTO site_entry_logs (
                worker_id, site_id, qr_session_id, entry_time, entry_status,
                verification_status, rejection_reason, created_at
            ) VALUES (?, ?, ?, ?, 'rejected', 'REJECTED', ?, ?)
            """,
            (worker["id"], site_id, qr["id"] if qr else None, now, reason, now),
        )
        notify_site_roles(
            conn,
            site_id,
            ("supervisor", "safety_officer"),
            "Rejected site entry/exit scan",
            f"{worker.get('full_name') or worker['name']} ({worker.get('worker_code')}) scan rejected: {reason}",
            link_path="/attendance",
        )
    log_audit(
        conn,
        worker["id"],
        "qr_scan_rejected",
        site_id=site_id,
        record_type="qr_session",
        record_id=qr["id"] if qr else None,
        details=reason,
    )


@api.post("/qr/scan/verify")
@login_required
def verify_qr_scan():
    worker = get_current_user()
    if not check_rate_limit(f"qr:{worker['id']}", limit=40, window_sec=60):
        return error("Too many scan attempts. Wait a moment.", 429)

    payload = request.get_json(silent=True) or {}
    raw_token = payload.get("token") or payload.get("qr_data") or ""
    expected_type = (payload.get("session_type") or "").strip().lower() or None

    with db() as conn:
        result, err_msg, status = _evaluate_scan(conn, worker, raw_token, expected_type)
        if err_msg:
            qr = result if isinstance(result, dict) and "site_id" in result else None
            _record_rejection(conn, worker, qr, err_msg)
            return jsonify({"verified": False, "error": err_msg}), status

        site = result["site"]
        qr = result["qr"]
        resp = {
            "verified": True,
            "session_id": qr["id"],
            "session_type": qr["session_type"],
            "site": {
                "id": site["id"],
                "name": site["name"],
                "location": site.get("location") or "",
                "entry_status": site.get("entry_status") or "open",
                "safety_announcements": site.get("safety_announcements") or "",
            },
            "worker": {
                "id": worker["id"],
                "full_name": worker.get("full_name") or worker["name"],
                "worker_code": worker.get("worker_code") or f"SF-{worker['id']:04d}",
            },
            "pending_checks_count": result.get("pending_checks_count", 0),
            "approved_routes": result.get("approved_routes", []),
        }
        if result.get("pending_checks_count"):
            resp["warning"] = f"{result['pending_checks_count']} ground check(s) are still pending on this site. Follow supervisor instructions."
    return jsonify(resp)


@api.post("/qr/scan/confirm")
@login_required
def confirm_qr_scan():
    worker = get_current_user()
    if not check_rate_limit(f"qrc:{worker['id']}", limit=30, window_sec=60):
        return error("Too many confirmation attempts. Wait a moment.", 429)

    payload = request.get_json(silent=True) or {}
    raw_token = payload.get("token") or payload.get("qr_data") or ""
    expected_type = (payload.get("session_type") or "").strip().lower() or None

    with db() as conn:
        result, err_msg, status = _evaluate_scan(conn, worker, raw_token, expected_type)
        if err_msg:
            qr = result if isinstance(result, dict) and "site_id" in result else None
            _record_rejection(conn, worker, qr, err_msg)
            return jsonify({"confirmed": False, "error": err_msg}), status

        qr = result["qr"]
        site = result["site"]
        now = utcnow()
        worker_name = worker.get("full_name") or worker["name"]

        if qr["session_type"] == "entry":
            cur = conn.execute(
                """
                INSERT INTO site_entry_logs (
                    worker_id, site_id, qr_session_id, entry_time, entry_status,
                    verification_status, created_at
                ) VALUES (?, ?, ?, ?, 'inside', 'AUTHORIZED', ?)
                """,
                (worker["id"], site["id"], qr["id"], now, now),
            )
            log_id = cur.lastrowid
            log_audit(
                conn,
                worker["id"],
                "worker_site_entry",
                site_id=site["id"],
                record_type="site_entry_log",
                record_id=log_id,
                details=f"{worker_name} checked in via QR session #{qr['id']}",
            )
            log_activity(
                conn,
                "worker_entry",
                f"{worker_name} entered {site['name']} (QR verified).",
                site_id=site["id"],
                payload={"log_id": log_id, "worker_id": worker["id"]},
            )
            notify_site_roles(
                conn,
                site["id"],
                ("supervisor", "safety_officer"),
                "Worker checked in",
                f"{worker_name} entered {site['name']} at {now}.",
                exclude_user_id=worker["id"],
                link_path="/attendance",
            )
            return jsonify({
                "confirmed": True,
                "banner": "ENTRY SUCCESSFUL",
                "log_id": log_id,
                "worker_name": worker_name,
                "worker_code": worker.get("worker_code") or f"SF-{worker['id']:04d}",
                "site_name": site["name"],
                "entry_time": now,
                "status": "AUTHORIZED",
            }), 201

        # Exit confirmation
        active_entry = result["active_entry"]
        conn.execute(
            """
            UPDATE site_entry_logs
            SET exit_time = ?, exit_qr_session_id = ?, entry_status = 'exited', verification_status = 'EXIT RECORDED'
            WHERE id = ?
            """,
            (now, qr["id"], active_entry["id"]),
        )
        duration_min = _calc_duration_minutes(active_entry["entry_time"], now)
        log_audit(
            conn,
            worker["id"],
            "worker_site_exit",
            site_id=site["id"],
            record_type="site_entry_log",
            record_id=active_entry["id"],
            details=f"{worker_name} exited via QR session #{qr['id']}",
        )
        log_activity(
            conn,
            "worker_exit",
            f"{worker_name} exited {site['name']}.",
            site_id=site["id"],
            payload={"log_id": active_entry["id"], "worker_id": worker["id"]},
        )
        notify_site_roles(
            conn,
            site["id"],
            ("supervisor",),
            "Worker exited site",
            f"{worker_name} exited {site['name']} at {now}.",
            exclude_user_id=worker["id"],
            link_path="/attendance",
        )
        return jsonify({
            "confirmed": True,
            "banner": "EXIT SUCCESSFUL",
            "log_id": active_entry["id"],
            "worker_name": worker_name,
            "worker_code": worker.get("worker_code") or f"SF-{worker['id']:04d}",
            "site_name": site["name"],
            "entry_time": active_entry["entry_time"],
            "exit_time": now,
            "duration_minutes": duration_min,
            "status": "EXIT RECORDED",
        }), 200


@api.post("/qr/override-entry")
@roles_required("admin", "supervisor")
def override_site_entry():
    actor = get_current_user()
    payload = request.get_json(silent=True) or {}
    site_id = payload.get("site_id")
    worker_id = payload.get("worker_id")
    reason = (payload.get("reason") or "").strip()
    if not site_id or not worker_id:
        return error("Site and worker are required.", 400)
    if len(reason) < 5:
        return error("Record an override reason of at least 5 characters.", 400)

    with db() as conn:
        if not has_site_access(conn, actor, int(site_id)):
            return error("You do not have permission for this site.", 403)
        site = query_one(conn, "SELECT * FROM sites WHERE id = ?", (int(site_id),))
        worker = query_one(conn, "SELECT * FROM users WHERE id = ?", (int(worker_id),))
        if not site or not worker:
            return error("Site or worker not found.", 404)
        if actor["role"] != "admin" and not site.get("allow_supervisor_override", 1):
            return error("Supervisor override is disabled by site policy.", 403)
        if not has_site_access(conn, worker, int(site_id)):
            return error("Worker is not assigned to this site.", 403)
        dup = query_one(
            conn,
            "SELECT id FROM site_entry_logs WHERE worker_id = ? AND site_id = ? AND entry_status = 'inside' AND exit_time IS NULL",
            (int(worker_id), int(site_id)),
        )
        if dup:
            return error("Worker is already checked in at this site.", 409)
        now = utcnow()
        cur = conn.execute(
            """
            INSERT INTO site_entry_logs (
                worker_id, site_id, entry_time, entry_status, verification_status,
                override_by, override_reason, created_at
            ) VALUES (?, ?, ?, 'inside', 'SUPERVISOR_OVERRIDE', ?, ?, ?)
            """,
            (int(worker_id), int(site_id), now, actor["id"], reason, now),
        )
        log_id = cur.lastrowid
        log_audit(
            conn,
            actor["id"],
            "supervisor_entry_override",
            site_id=int(site_id),
            record_type="site_entry_log",
            record_id=log_id,
            details=f"Override entry for worker #{worker_id}: {reason}",
        )
        notify_user(
            conn,
            int(worker_id),
            f"Supervisor authorized entry — {site['name']}",
            f"Entry authorized via supervisor override by {actor.get('full_name') or actor['name']}: {reason}",
            site_id=int(site_id),
            link_path="/worker/attendance",
        )
        notify_site_roles(
            conn,
            int(site_id),
            ("safety_officer",),
            f"Supervisor entry override — {site['name']}",
            f"{actor.get('full_name') or actor['name']} authorized override entry for {worker.get('full_name') or worker['name']}: {reason}",
            exclude_user_id=actor["id"],
            link_path="/attendance",
        )
    return jsonify({"override": True, "log_id": log_id, "entry_time": now}), 201


@api.get("/attendance")
@roles_required("admin", "supervisor", "safety_officer", "project_manager")
def list_attendance():
    actor = get_current_user()
    site_id = request.args.get("site_id", type=int)
    q = (request.args.get("q") or "").strip().lower()
    date_str = (request.args.get("date") or "").strip()
    status_filter = (request.args.get("status") or "").strip().lower()

    with db() as conn:
        allowed_sites = user_site_ids(conn, actor)
        if site_id:
            if site_id not in allowed_sites:
                return error("You do not have access to this site.", 403)
            target_sites = [site_id]
        else:
            target_sites = allowed_sites
        if not target_sites:
            return jsonify({
                "stats": {"workers_inside": 0, "entries_today": 0, "exits_today": 0, "rejected_today": 0},
                "inside_workers": [],
                "logs": [],
                "rejected_logs": [],
            })

        placeholders = ",".join("?" * len(target_sites))
        sql = f"""
            SELECT l.*, u.full_name AS worker_name, u.worker_code, u.email AS worker_email,
                   s.name AS site_name
            FROM site_entry_logs l
            JOIN users u ON u.id = l.worker_id
            JOIN sites s ON s.id = l.site_id
            WHERE l.site_id IN ({placeholders})
        """
        params: list = list(target_sites)
        if q:
            sql += " AND (LOWER(u.full_name) LIKE ? OR LOWER(u.worker_code) LIKE ?)"
            params.extend([f"%{q}%", f"%{q}%"])
        if date_str:
            sql += " AND substr(COALESCE(l.entry_time, l.created_at), 1, 10) = ?"
            params.append(date_str)
        if status_filter:
            sql += " AND l.entry_status = ?"
            params.append(status_filter)
        sql += " ORDER BY l.id DESC LIMIT 300"
        rows = query_all(conn, sql, params)

        today = utcnow()[:10]
        inside_rows = query_all(
            conn,
            f"""
            SELECT l.*, u.full_name AS worker_name, u.worker_code, s.name AS site_name
            FROM site_entry_logs l
            JOIN users u ON u.id = l.worker_id
            JOIN sites s ON s.id = l.site_id
            WHERE l.site_id IN ({placeholders}) AND l.entry_status = 'inside' AND l.exit_time IS NULL
            ORDER BY l.id DESC
            """,
            target_sites,
        )
        entries_today = conn.execute(
            f"""
            SELECT COUNT(*) FROM site_entry_logs
            WHERE site_id IN ({placeholders}) AND entry_status IN ('inside', 'exited')
              AND substr(entry_time, 1, 10) = ?
            """,
            (*target_sites, today),
        ).fetchone()[0]
        exits_today = conn.execute(
            f"""
            SELECT COUNT(*) FROM site_entry_logs
            WHERE site_id IN ({placeholders}) AND entry_status = 'exited'
              AND substr(exit_time, 1, 10) = ?
            """,
            (*target_sites, today),
        ).fetchone()[0]
        rejected_today = conn.execute(
            f"""
            SELECT COUNT(*) FROM site_entry_logs
            WHERE site_id IN ({placeholders}) AND entry_status = 'rejected'
              AND substr(created_at, 1, 10) = ?
            """,
            (*target_sites, today),
        ).fetchone()[0]

    for row in rows:
        row["duration_minutes"] = _calc_duration_minutes(row.get("entry_time"), row.get("exit_time"))
    rejected_logs = [r for r in rows if r["entry_status"] == "rejected"]

    return jsonify({
        "stats": {
            "workers_inside": len(inside_rows),
            "entries_today": entries_today,
            "exits_today": exits_today,
            "rejected_today": rejected_today,
        },
        "inside_workers": inside_rows,
        "logs": rows,
        "rejected_logs": rejected_logs,
    })


@api.get("/attendance/me")
@login_required
def my_attendance():
    user = get_current_user()
    with db() as conn:
        rows = query_all(
            conn,
            """
            SELECT l.*, s.name AS site_name, s.location AS site_location
            FROM site_entry_logs l
            JOIN sites s ON s.id = l.site_id
            WHERE l.worker_id = ?
            ORDER BY l.id DESC LIMIT 200
            """,
            (user["id"],),
        )
    for row in rows:
        row["duration_minutes"] = _calc_duration_minutes(row.get("entry_time"), row.get("exit_time"))
        row["entry_date"] = (row.get("entry_time") or row.get("created_at") or "")[:10]
    inside = [r for r in rows if r["entry_status"] == "inside" and not r.get("exit_time")]
    return jsonify({"logs": rows, "currently_inside": inside})
