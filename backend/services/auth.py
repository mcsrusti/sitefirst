"""Authentication, RBAC, data-isolation checks, audit logging and notifications."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict
from functools import wraps

from flask import g, jsonify, request, session
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from config import USER_ROLES, secret_key
from database import db, query_all, query_one, utcnow

# Sliding-window in-memory rate limiter for auth and QR scan endpoints.
_rate_lock = threading.Lock()
_rate_buckets: dict[str, list[float]] = defaultdict(list)


def check_rate_limit(key: str, limit: int = 30, window_sec: int = 60) -> bool:
    """Return True if within limit, False if throttled."""
    now = time.monotonic()
    cutoff = now - window_sec
    with _rate_lock:
        bucket = [ts for ts in _rate_buckets[key] if ts > cutoff]
        if len(bucket) >= limit:
            _rate_buckets[key] = bucket
            return False
        bucket.append(now)
        _rate_buckets[key] = bucket
        return True


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash or not password:
        return False
    return check_password_hash(stored_hash, password)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _keystream(nonce: bytes, length: int) -> bytes:
    key = secret_key().encode("utf-8")
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_qr_token(raw_token: str) -> str:
    nonce = secrets.token_bytes(12)
    pt = raw_token.encode("utf-8")
    ks = _keystream(nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    return base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_qr_token(enc: str) -> str:
    raw = base64.urlsafe_b64decode(enc.encode("ascii"))
    nonce, ct = raw[:12], raw[12:]
    ks = _keystream(nonce, len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret_key(), salt="sitefirst-auth-v1")


def issue_auth_token(user_id: int) -> str:
    return _serializer().dumps({"uid": user_id})


def verify_auth_token(token: str, max_age: int = 86400 * 7) -> int | None:
    try:
        data = _serializer().loads(token, max_age=max_age)
        return int(data.get("uid"))
    except (BadSignature, SignatureExpired, TypeError, ValueError):
        return None


def public_user(row: dict | None) -> dict | None:
    if not row:
        return None
    return {
        "id": row["id"],
        "full_name": row.get("full_name") or row.get("name") or "",
        "name": row.get("full_name") or row.get("name") or "",
        "email": row.get("email") or "",
        "phone": row.get("phone") or "",
        "role": row.get("role") or "worker",
        "account_status": row.get("account_status") or "active",
        "worker_code": row.get("worker_code") or f"SF-{row['id']:04d}",
        "created_at": row.get("created_at"),
    }


def get_current_user() -> dict | None:
    cached = getattr(g, "_current_user_loaded", False)
    if cached:
        return g._current_user

    uid = session.get("user_id")
    if not uid:
        auth_header = request.headers.get("Authorization") or ""
        if auth_header.lower().startswith("bearer "):
            uid = verify_auth_token(auth_header[7:].strip())

    user = None
    if uid:
        with db() as conn:
            row = query_one(conn, "SELECT * FROM users WHERE id = ?", (int(uid),))
        if row and (row.get("account_status") or "active") == "active":
            user = row

    g._current_user_loaded = True
    g._current_user = user
    return user


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({"error": "Authentication required."}), 401
        return fn(*args, **kwargs)

    return wrapper


def roles_required(*allowed_roles: str):
    allowed = set(allowed_roles)

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = get_current_user()
            if not user:
                return jsonify({"error": "Authentication required."}), 401
            if user.get("role") not in allowed:
                return jsonify({"error": "You do not have permission for this action."}), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def log_audit(
    conn,
    user_id: int | None,
    action: str,
    *,
    site_id: int | None = None,
    record_type: str = "",
    record_id: int | None = None,
    details: str = "",
) -> None:
    ip = ""
    try:
        ip = request.remote_addr or ""
    except RuntimeError:
        ip = ""
    conn.execute(
        """
        INSERT INTO audit_logs (user_id, site_id, action, record_type, record_id, details, ip_address, timestamp)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, site_id, action, record_type, record_id, details, ip, utcnow()),
    )


def notify_user(
    conn,
    user_id: int,
    title: str,
    message: str,
    *,
    site_id: int | None = None,
    link_path: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO notifications (user_id, site_id, title, message, link_path, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (user_id, site_id, title, message, link_path, utcnow()),
    )


def notify_site_roles(
    conn,
    site_id: int,
    roles: tuple[str, ...] | list[str],
    title: str,
    message: str,
    *,
    exclude_user_id: int | None = None,
    link_path: str = "",
) -> None:
    placeholders = ",".join("?" * len(roles))
    rows = query_all(
        conn,
        f"""
        SELECT DISTINCT u.id
        FROM users u
        LEFT JOIN site_members sm ON sm.user_id = u.id AND sm.site_id = ?
        WHERE u.account_status = 'active'
          AND (
            u.role = 'admin'
            OR (sm.site_id = ? AND COALESCE(sm.assigned_role, u.role) IN ({placeholders}))
          )
        """,
        (site_id, site_id, *roles),
    )
    for row in rows:
        if exclude_user_id and row["id"] == exclude_user_id:
            continue
        notify_user(conn, row["id"], title, message, site_id=site_id, link_path=link_path)


# --- Site & Record-Level Ownership / Data Separation ---

def user_site_ids(conn, user: dict) -> list[int]:
    if user["role"] == "admin":
        return [r["id"] for r in conn.execute("SELECT id FROM sites ORDER BY id").fetchall()]
    rows = conn.execute(
        """
        SELECT DISTINCT site_id FROM site_members WHERE user_id = ?
        UNION
        SELECT id AS site_id FROM sites WHERE created_by = ?
        """,
        (user["id"], user["id"]),
    ).fetchall()
    return [r["site_id"] for r in rows]


def has_site_access(conn, user: dict, site_id: int) -> bool:
    if user["role"] == "admin":
        return True
    row = conn.execute(
        """
        SELECT 1 FROM site_members WHERE site_id = ? AND user_id = ?
        UNION
        SELECT 1 FROM sites WHERE id = ? AND created_by = ?
        LIMIT 1
        """,
        (site_id, user["id"], site_id, user["id"]),
    ).fetchone()
    return row is not None


def site_member_row(conn, user_id: int, site_id: int) -> dict | None:
    return query_one(conn, "SELECT * FROM site_members WHERE site_id = ? AND user_id = ?", (site_id, user_id))


def can_access_video(conn, user: dict, video: dict) -> bool:
    if not video:
        return False
    role = user["role"]
    if role == "admin":
        return True
    if role == "worker":
        return False
    if not has_site_access(conn, user, video["site_id"]):
        return False
    owner_id = video.get("uploaded_by")
    if role == "supervisor":
        if owner_id == user["id"]:
            return True
        return bool(video.get("shared_with_team"))
    # safety_officer and project_manager can see shared videos or site-oversight videos on their assigned sites
    if owner_id is None or owner_id == user["id"] or video.get("shared_with_team"):
        return True
    return role in {"safety_officer", "project_manager"}


def can_access_inspection(conn, user: dict, inspection: dict) -> bool:
    if not inspection:
        return False
    role = user["role"]
    if role == "admin":
        return True
    if not has_site_access(conn, user, inspection["site_id"]):
        return False
    if role == "worker":
        # Workers only see inspection summary if they have an assigned task on it, never private supervisor files.
        assigned = conn.execute(
            "SELECT 1 FROM ground_checks WHERE inspection_id = ? AND assigned_to = ? LIMIT 1",
            (inspection["id"], user["id"]),
        ).fetchone()
        return assigned is not None
    if role == "supervisor":
        owner = inspection.get("supervisor_id") or inspection.get("created_by")
        if owner == user["id"]:
            return True
        return bool(inspection.get("shared_with_team"))
    return role in {"safety_officer", "project_manager"}


def can_access_ground_check(conn, user: dict, check: dict, inspection: dict | None = None) -> bool:
    if not check:
        return False
    role = user["role"]
    if role == "admin":
        return True
    site_id = check.get("site_id") or (inspection.get("site_id") if inspection else None)
    if not site_id or not has_site_access(conn, user, site_id):
        return False
    if role == "worker":
        return check.get("assigned_to") == user["id"]
    if role == "supervisor":
        if check.get("assigned_by") == user["id"]:
            return True
        if inspection is None:
            inspection = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (check["inspection_id"],))
        return can_access_inspection(conn, user, inspection)
    return role in {"safety_officer", "project_manager"}


def can_access_hazard(conn, user: dict, hazard: dict) -> bool:
    if not hazard:
        return False
    role = user["role"]
    if role == "admin":
        return True
    site_id = hazard.get("site_id")
    if not site_id or not has_site_access(conn, user, site_id):
        return False
    if role == "worker":
        return hazard.get("reported_by") == user["id"] or hazard.get("assigned_to") == user["id"]
    if role == "supervisor":
        if hazard.get("reported_by") == user["id"]:
            return True
        if hazard.get("video_id"):
            video = query_one(conn, "SELECT * FROM videos WHERE id = ?", (hazard["video_id"],))
            if video and not can_access_video(conn, user, video):
                return False
        if hazard.get("inspection_id"):
            insp = query_one(conn, "SELECT * FROM inspections WHERE id = ?", (hazard["inspection_id"],))
            if insp and not can_access_inspection(conn, user, insp):
                return False
        return True
    return role in {"safety_officer", "project_manager"}


def can_edit_decisions(conn, user: dict, site_id: int) -> bool:
    if user["role"] == "admin":
        return True
    if user["role"] == "supervisor":
        return has_site_access(conn, user, site_id)
    if user["role"] == "project_manager":
        m = site_member_row(conn, user["id"], site_id)
        return bool(m and m.get("can_edit_decisions"))
    return False
