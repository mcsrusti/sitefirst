"""User notification endpoints."""

from __future__ import annotations

from flask import jsonify

from database import db, query_all, query_one
from routes.util import api, error
from services.auth import get_current_user, login_required


@api.get("/notifications")
@login_required
def list_notifications():
    user = get_current_user()
    with db() as conn:
        items = query_all(
            conn,
            """
            SELECT n.*, s.name AS site_name
            FROM notifications n
            LEFT JOIN sites s ON s.id = n.site_id
            WHERE n.user_id = ?
            ORDER BY n.id DESC LIMIT 100
            """,
            (user["id"],),
        )
        unread = conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
            (user["id"],),
        ).fetchone()[0]
    return jsonify({"notifications": items, "unread_count": unread})


@api.post("/notifications/<int:notification_id>/read")
@login_required
def mark_notification_read(notification_id: int):
    user = get_current_user()
    with db() as conn:
        item = query_one(conn, "SELECT * FROM notifications WHERE id = ?", (notification_id,))
        if not item or item["user_id"] != user["id"]:
            return error("Notification not found.", 404)
        conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notification_id,))
    return jsonify({"read": notification_id})


@api.post("/notifications/read-all")
@login_required
def mark_all_notifications_read():
    user = get_current_user()
    with db() as conn:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user["id"],))
    return jsonify({"ok": True})
