"""Authentication, registration, password reset and user profile routes."""

from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone

from flask import jsonify, request, session

from database import db, query_all, query_one, utcnow
from routes.util import api, error
from services.auth import (
    check_rate_limit,
    get_current_user,
    hash_password,
    hash_token,
    issue_auth_token,
    log_audit,
    login_required,
    public_user,
    user_site_ids,
    verify_password,
)


def _valid_email(email: str) -> bool:
    return "@" in email and "." in email.split("@")[-1] and len(email) <= 254


@api.get("/auth/status")
def auth_status():
    with db() as conn:
        has_admin = conn.execute(
            "SELECT 1 FROM users WHERE role = 'admin' AND password_hash != '' LIMIT 1"
        ).fetchone()
    user = get_current_user()
    return jsonify({"needs_admin_setup": has_admin is None, "user": public_user(user)})


@api.post("/auth/setup-admin")
def setup_first_admin():
    """One-time bootstrap endpoint; permanently locks once any admin exists."""
    payload = request.get_json(silent=True) or {}
    full_name = (payload.get("full_name") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    phone = (payload.get("phone") or "").strip()
    password = payload.get("password") or ""
    confirm = payload.get("confirm_password") or ""
    if not full_name or not _valid_email(email):
        return error("Full name and a valid email address are required.", 400)
    if len(password) < 8:
        return error("Password must be at least 8 characters.", 400)
    if password != confirm:
        return error("Passwords do not match.", 400)

    with db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM users WHERE role = 'admin' AND password_hash != '' LIMIT 1"
        ).fetchone()
        if exists:
            return error("An administrator account already exists. Ask an admin to create new accounts.", 403)
        dup = query_one(conn, "SELECT id FROM users WHERE LOWER(email) = ?", (email,))
        if dup:
            return error("An account with this email already exists.", 409)
        now = utcnow()
        cur = conn.execute(
            """
            INSERT INTO users (name, full_name, email, phone, password_hash, role, account_status, created_at)
            VALUES (?, ?, ?, ?, ?, 'admin', 'active', ?)
            """,
            (full_name, full_name, email, phone, hash_password(password), now),
        )
        uid = cur.lastrowid
        conn.execute("UPDATE users SET worker_code = printf('SF-%04d', id) WHERE id = ?", (uid,))
        user = query_one(conn, "SELECT * FROM users WHERE id = ?", (uid,))
        log_audit(conn, uid, "admin_bootstrap", record_type="user", record_id=uid, details=f"Created initial admin {email}")

    session["user_id"] = user["id"]
    session.permanent = True
    return jsonify({"user": public_user(user), "token": issue_auth_token(user["id"])}), 201


@api.post("/auth/register")
def register():
    ip = request.remote_addr or "local"
    if not check_rate_limit(f"reg:{ip}", limit=15, window_sec=60):
        return error("Too many registration attempts. Please wait a minute.", 429)

    payload = request.get_json(silent=True) or {}
    if payload.get("role") and payload.get("role") != "worker":
        return error("Privileged roles can only be assigned by an authorized administrator.", 403)

    full_name = (payload.get("full_name") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    phone = (payload.get("phone") or "").strip()
    password = payload.get("password") or ""
    confirm = payload.get("confirm_password") or ""

    if not full_name:
        return error("Full name is required.", 400)
    if not _valid_email(email):
        return error("Enter a valid email address.", 400)
    if len(password) < 8:
        return error("Password must be at least 8 characters.", 400)
    if password != confirm:
        return error("Password and confirm password do not match.", 400)

    with db() as conn:
        existing = query_one(conn, "SELECT id FROM users WHERE LOWER(email) = ?", (email,))
        if existing:
            return error("An account with this email already exists.", 409)
        now = utcnow()
        cur = conn.execute(
            """
            INSERT INTO users (name, full_name, email, phone, password_hash, role, account_status, created_at)
            VALUES (?, ?, ?, ?, ?, 'worker', 'active', ?)
            """,
            (full_name, full_name, email, phone, hash_password(password), now),
        )
        uid = cur.lastrowid
        conn.execute("UPDATE users SET worker_code = printf('SF-%04d', id) WHERE id = ?", (uid,))
        user = query_one(conn, "SELECT * FROM users WHERE id = ?", (uid,))
        log_audit(conn, uid, "user_registered", record_type="user", record_id=uid, details=f"Registered worker {email}")

    session["user_id"] = user["id"]
    session.permanent = True
    return jsonify({"user": public_user(user), "token": issue_auth_token(user["id"])}), 201


@api.post("/auth/login")
def login():
    ip = request.remote_addr or "local"
    if not check_rate_limit(f"login:{ip}", limit=25, window_sec=60):
        return error("Too many login attempts. Try again shortly.", 429)

    payload = request.get_json(silent=True) or {}
    email = (payload.get("email") or "").strip().lower()
    password = payload.get("password") or ""
    if not email or not password:
        return error("Email address and password are required.", 400)

    with db() as conn:
        user = query_one(conn, "SELECT * FROM users WHERE LOWER(email) = ?", (email,))
        if not user or not verify_password(password, user.get("password_hash") or ""):
            log_audit(conn, user["id"] if user else None, "login_failed", details=f"Failed login for {email}")
            return error("Invalid email or password.", 401)
        if (user.get("account_status") or "active") != "active":
            log_audit(conn, user["id"], "login_blocked_inactive", record_type="user", record_id=user["id"])
            return error("This account is deactivated. Contact an administrator.", 403)
        log_audit(conn, user["id"], "user_login", record_type="user", record_id=user["id"])

    session["user_id"] = user["id"]
    session.permanent = True
    return jsonify({"user": public_user(user), "token": issue_auth_token(user["id"])})


@api.post("/auth/logout")
def logout():
    user = get_current_user()
    if user:
        with db() as conn:
            log_audit(conn, user["id"], "user_logout", record_type="user", record_id=user["id"])
    session.clear()
    return jsonify({"logged_out": True})


@api.get("/auth/me")
@login_required
def me():
    user = get_current_user()
    with db() as conn:
        site_ids = user_site_ids(conn, user)
        sites = []
        if site_ids:
            placeholders = ",".join("?" * len(site_ids))
            sites = query_all(conn, f"SELECT id, name, location, entry_status FROM sites WHERE id IN ({placeholders}) ORDER BY id", site_ids)
    return jsonify({"user": public_user(user), "assigned_sites": sites})


@api.put("/auth/profile")
@login_required
def update_profile():
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    full_name = (payload.get("full_name") or user.get("full_name") or user["name"]).strip()
    phone = (payload.get("phone") if "phone" in payload else user.get("phone") or "").strip()
    if not full_name:
        return error("Full name cannot be empty.", 400)

    new_password = payload.get("new_password") or ""
    current_password = payload.get("current_password") or ""
    pw_hash = user.get("password_hash")
    if new_password:
        if len(new_password) < 8:
            return error("New password must be at least 8 characters.", 400)
        if not verify_password(current_password, pw_hash or ""):
            return error("Current password is incorrect.", 400)
        pw_hash = hash_password(new_password)

    with db() as conn:
        conn.execute(
            """
            UPDATE users SET name = ?, full_name = ?, phone = ?, password_hash = ?, updated_at = ?
            WHERE id = ?
            """,
            (full_name, full_name, phone, pw_hash, utcnow(), user["id"]),
        )
        updated = query_one(conn, "SELECT * FROM users WHERE id = ?", (user["id"],))
        log_audit(conn, user["id"], "profile_updated", record_type="user", record_id=user["id"])
    return jsonify({"user": public_user(updated)})


@api.post("/auth/forgot-password")
def forgot_password():
    ip = request.remote_addr or "local"
    if not check_rate_limit(f"forgot:{ip}", limit=10, window_sec=60):
        return error("Too many reset requests. Wait a minute.", 429)

    payload = request.get_json(silent=True) or {}
    email = (payload.get("email") or "").strip().lower()
    if not _valid_email(email):
        return error("Enter a valid email address.", 400)

    raw_token = None
    with db() as conn:
        user = query_one(conn, "SELECT * FROM users WHERE LOWER(email) = ?", (email,))
        if user and (user.get("account_status") or "active") == "active":
            raw_token = secrets.token_urlsafe(32)
            expires = (datetime.now(timezone.utc) + timedelta(minutes=30)).replace(microsecond=0).isoformat()
            conn.execute(
                """
                INSERT INTO password_reset_tokens (user_id, token_hash, expires_at, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (user["id"], hash_token(raw_token), expires, utcnow()),
            )
            log_audit(conn, user["id"], "password_reset_requested", record_type="user", record_id=user["id"])

    resp = {
        "message": "If an active account matches that email, a password reset link has been generated (valid for 30 minutes)."
    }
    if raw_token and os.environ.get("SITEFIRST_DEV_RESET_TOKEN", "1") != "0":
        resp["reset_token"] = raw_token
    return jsonify(resp)


@api.post("/auth/reset-password")
def reset_password():
    payload = request.get_json(silent=True) or {}
    raw_token = (payload.get("token") or "").strip()
    password = payload.get("password") or ""
    confirm = payload.get("confirm_password") or ""
    if not raw_token:
        return error("Reset token is required.", 400)
    if len(password) < 8:
        return error("Password must be at least 8 characters.", 400)
    if password != confirm:
        return error("Passwords do not match.", 400)

    now = utcnow()
    with db() as conn:
        row = query_one(
            conn,
            "SELECT * FROM password_reset_tokens WHERE token_hash = ?",
            (hash_token(raw_token),),
        )
        if not row or row.get("used_at") or row["expires_at"] < now:
            return error("Reset token is invalid or has expired.", 400)
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (hash_password(password), now, row["user_id"]),
        )
        conn.execute("UPDATE password_reset_tokens SET used_at = ? WHERE id = ?", (now, row["id"]))
        log_audit(conn, row["user_id"], "password_reset_completed", record_type="user", record_id=row["user_id"])
    return jsonify({"reset": True})
