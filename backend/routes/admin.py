"""Admin user management, audit logs, system overview and site team management."""

from __future__ import annotations

from flask import jsonify, request

from config import USER_ROLES
from database import db, log_activity, query_all, query_one, utcnow
from routes.util import api, error
from services.auth import (
    get_current_user,
    has_site_access,
    hash_password,
    log_audit,
    login_required,
    notify_user,
    public_user,
    roles_required,
)


@api.get("/admin/users")
@roles_required("admin")
def admin_list_users():
    with db() as conn:
        rows = query_all(conn, "SELECT * FROM users ORDER BY id DESC")
    return jsonify({"users": [public_user(r) for r in rows]})


@api.post("/admin/users")
@roles_required("admin")
def admin_create_user():
    admin = get_current_user()
    payload = request.get_json(silent=True) or {}
    full_name = (payload.get("full_name") or payload.get("name") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    phone = (payload.get("phone") or "").strip()
    password = payload.get("password") or ""
    role = (payload.get("role") or "worker").strip()
    status = (payload.get("account_status") or "active").strip()

    if not full_name or not email or "@" not in email:
        return error("Full name and valid email address are required.", 400)
    if len(password) < 8:
        return error("Password must be at least 8 characters.", 400)
    if role not in USER_ROLES:
        return error("Invalid role.", 400)
    if status not in {"active", "inactive"}:
        return error("Account status must be active or inactive.", 400)

    with db() as conn:
        dup = query_one(conn, "SELECT id FROM users WHERE LOWER(email) = ?", (email,))
        if dup:
            return error("An account with this email already exists.", 409)
        now = utcnow()
        cur = conn.execute(
            """
            INSERT INTO users (name, full_name, email, phone, password_hash, role, account_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (full_name, full_name, email, phone, hash_password(password), role, status, now),
        )
        uid = cur.lastrowid
        conn.execute("UPDATE users SET worker_code = printf('SF-%04d', id) WHERE id = ?", (uid,))
        created = query_one(conn, "SELECT * FROM users WHERE id = ?", (uid,))
        log_audit(
            conn,
            admin["id"],
            "admin_user_created",
            record_type="user",
            record_id=uid,
            details=f"Created {email} with role {role}",
        )
        notify_user(conn, uid, "SITEFIRST account created", f"Your {role.replace('_', ' ')} account is ready.")
    return jsonify({"user": public_user(created)}), 201


@api.put("/admin/users/<int:user_id>")
@roles_required("admin")
def admin_update_user(user_id: int):
    admin = get_current_user()
    payload = request.get_json(silent=True) or {}
    with db() as conn:
        current = query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
        if not current:
            return error("User not found.", 404)
        full_name = (payload.get("full_name") or payload.get("name") or current.get("full_name") or current["name"]).strip()
        email = (payload.get("email") if "email" in payload else current.get("email") or "").strip().lower()
        phone = (payload.get("phone") if "phone" in payload else current.get("phone") or "").strip()
        role = (payload.get("role") or current["role"]).strip()
        status = (payload.get("account_status") or current.get("account_status") or "active").strip()
        if role not in USER_ROLES:
            return error("Invalid role.", 400)
        if status not in {"active", "inactive"}:
            return error("Account status must be active or inactive.", 400)
        if email:
            dup = query_one(conn, "SELECT id FROM users WHERE LOWER(email) = ? AND id != ?", (email, user_id))
            if dup:
                return error("Another user already uses that email.", 409)
        pw_hash = current.get("password_hash") or ""
        if payload.get("password"):
            if len(payload["password"]) < 8:
                return error("Password must be at least 8 characters.", 400)
            pw_hash = hash_password(payload["password"])
        conn.execute(
            """
            UPDATE users
            SET name = ?, full_name = ?, email = ?, phone = ?, role = ?, account_status = ?, password_hash = ?, updated_at = ?
            WHERE id = ?
            """,
            (full_name, full_name, email, phone, role, status, pw_hash, utcnow(), user_id),
        )
        updated = query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
        log_audit(
            conn,
            admin["id"],
            "admin_user_updated",
            record_type="user",
            record_id=user_id,
            details=f"Updated user #{user_id}: role={role}, status={status}",
        )
    return jsonify({"user": public_user(updated)})


@api.get("/admin/audit-logs")
@roles_required("admin")
def admin_audit_logs():
    action = (request.args.get("action") or "").strip()
    user_id = request.args.get("user_id", type=int)
    site_id = request.args.get("site_id", type=int)
    sql = """
        SELECT a.*, u.full_name AS user_name, u.email AS user_email, u.role AS user_role, s.name AS site_name
        FROM audit_logs a
        LEFT JOIN users u ON u.id = a.user_id
        LEFT JOIN sites s ON s.id = a.site_id
        WHERE 1 = 1
    """
    params = []
    if action:
        sql += " AND a.action LIKE ?"
        params.append(f"%{action}%")
    if user_id:
        sql += " AND a.user_id = ?"
        params.append(user_id)
    if site_id:
        sql += " AND a.site_id = ?"
        params.append(site_id)
    sql += " ORDER BY a.id DESC LIMIT 300"
    with db() as conn:
        logs = query_all(conn, sql, params)
    return jsonify({"audit_logs": logs})


@api.get("/admin/stats")
@roles_required("admin")
def admin_stats():
    with db() as conn:
        role_counts = query_all(conn, "SELECT role, COUNT(*) AS count FROM users GROUP BY role")
        total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        active_users = conn.execute("SELECT COUNT(*) FROM users WHERE account_status = 'active'").fetchone()[0]
        sites_count = conn.execute("SELECT COUNT(*) FROM sites").fetchone()[0]
        videos_count = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        inspections_count = conn.execute("SELECT COUNT(*) FROM inspections").fetchone()[0]
        open_hazards = conn.execute("SELECT COUNT(*) FROM hazard_events WHERE status IN ('open', 'pending', 'verified')").fetchone()[0]
        active_qr = conn.execute(
            "SELECT COUNT(*) FROM qr_sessions WHERE revoked_at IS NULL AND expires_at > ?", (utcnow(),)
        ).fetchone()[0]
        inside_now = conn.execute("SELECT COUNT(*) FROM site_entry_logs WHERE entry_status = 'inside' AND exit_time IS NULL").fetchone()[0]
    return jsonify({
        "total_users": total_users,
        "active_users": active_users,
        "role_counts": role_counts,
        "sites": sites_count,
        "videos": videos_count,
        "inspections": inspections_count,
        "open_hazards": open_hazards,
        "active_qr_sessions": active_qr,
        "workers_inside": inside_now,
    })


@api.get("/admin/qr-sessions")
@roles_required("admin")
def admin_qr_sessions():
    with db() as conn:
        rows = query_all(
            conn,
            """
            SELECT q.id, q.site_id, q.created_by, q.session_type, q.duration_minutes, q.expires_at, q.revoked_at, q.created_at,
                   s.name AS site_name, u.full_name AS created_by_name
            FROM qr_sessions q
            JOIN sites s ON s.id = q.site_id
            LEFT JOIN users u ON u.id = q.created_by
            ORDER BY q.id DESC LIMIT 200
            """,
        )
    return jsonify({"sessions": rows})


# --- Team directory & Site membership management ---

@api.get("/team/users")
@roles_required("admin", "supervisor", "safety_officer")
def team_directory():
    """Directory of active users for assigning site members, ground tasks or hazards."""
    role_filter = (request.args.get("role") or "").strip()
    sql = "SELECT id, full_name, name, email, phone, role, account_status, worker_code FROM users WHERE account_status = 'active'"
    params = []
    if role_filter:
        sql += " AND role = ?"
        params.append(role_filter)
    sql += " ORDER BY full_name, id"
    with db() as conn:
        rows = query_all(conn, sql, params)
    return jsonify({"users": rows})


@api.get("/sites/<int:site_id>/members")
@login_required
def list_site_members(site_id: int):
    user = get_current_user()
    with db() as conn:
        if not has_site_access(conn, user, site_id):
            return error("You do not have access to this site.", 403)
        members = query_all(
            conn,
            """
            SELECT sm.id, sm.site_id, sm.user_id, sm.assigned_role, sm.can_edit_decisions, sm.assigned_by, sm.created_at,
                   u.full_name, u.email, u.phone, u.role AS account_role, u.account_status, u.worker_code
            FROM site_members sm
            JOIN users u ON u.id = sm.user_id
            WHERE sm.site_id = ?
            ORDER BY sm.id
            """,
            (site_id,),
        )
    return jsonify({"members": members})


@api.post("/sites/<int:site_id>/members")
@roles_required("admin", "supervisor")
def add_site_member(site_id: int):
    actor = get_current_user()
    payload = request.get_json(silent=True) or {}
    user_id = payload.get("user_id")
    if not user_id:
        return error("Select a user to assign.", 400)
    can_edit = 1 if payload.get("can_edit_decisions") else 0

    with db() as conn:
        if not has_site_access(conn, actor, site_id):
            return error("You are not authorized to manage team members on this site.", 403)
        site = query_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
        target = query_one(conn, "SELECT * FROM users WHERE id = ?", (int(user_id),))
        if not site or not target:
            return error("Site or user not found.", 404)
        assigned_role = (payload.get("assigned_role") or target["role"]).strip()
        if assigned_role not in USER_ROLES:
            return error("Invalid assigned role.", 400)
        if actor["role"] != "admin" and assigned_role == "admin":
            return error("Only an admin can assign an admin role.", 403)
        conn.execute(
            """
            INSERT INTO site_members (site_id, user_id, assigned_role, can_edit_decisions, assigned_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(site_id, user_id) DO UPDATE SET
                assigned_role = excluded.assigned_role,
                can_edit_decisions = excluded.can_edit_decisions,
                assigned_by = excluded.assigned_by
            """,
            (site_id, int(user_id), assigned_role, can_edit, actor["id"], utcnow()),
        )
        member = query_one(
            conn,
            """
            SELECT sm.*, u.full_name, u.email, u.role AS account_role, u.worker_code
            FROM site_members sm JOIN users u ON u.id = sm.user_id
            WHERE sm.site_id = ? AND sm.user_id = ?
            """,
            (site_id, int(user_id)),
        )
        log_audit(
            conn,
            actor["id"],
            "site_member_assigned",
            site_id=site_id,
            record_type="site_member",
            record_id=member["id"],
            details=f"Assigned user #{user_id} as {assigned_role} on site #{site_id}",
        )
        log_activity(
            conn,
            "team_member_assigned",
            f"Assigned {target.get('full_name') or target['name']} ({assigned_role.replace('_', ' ')}) to {site['name']}.",
            site_id=site_id,
            payload={"user_id": int(user_id), "assigned_role": assigned_role},
        )
        notify_user(
            conn,
            int(user_id),
            f"Assigned to {site['name']}",
            f"You were assigned to {site['name']} as {assigned_role.replace('_', ' ')}.",
            site_id=site_id,
            link_path="/",
        )
    return jsonify({"member": member}), 201


@api.delete("/sites/<int:site_id>/members/<int:user_id>")
@roles_required("admin", "supervisor")
def remove_site_member(site_id: int, user_id: int):
    actor = get_current_user()
    with db() as conn:
        if not has_site_access(conn, actor, site_id):
            return error("You are not authorized to manage team members on this site.", 403)
        row = query_one(conn, "SELECT * FROM site_members WHERE site_id = ? AND user_id = ?", (site_id, user_id))
        if not row:
            return error("Team member not found on this site.", 404)
        conn.execute("DELETE FROM site_members WHERE id = ?", (row["id"],))
        log_audit(
            conn,
            actor["id"],
            "site_member_removed",
            site_id=site_id,
            record_type="site_member",
            record_id=row["id"],
            details=f"Removed user #{user_id} from site #{site_id}",
        )
    return jsonify({"deleted": True})
