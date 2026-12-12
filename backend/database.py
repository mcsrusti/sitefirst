"""SQLite access. Each call opens its own connection so background threads stay safe."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterable

from config import DEFAULT_CLASS_FILTER, db_path, ensure_dirs

SCHEMA_PATH = __import__("pathlib").Path(__file__).resolve().parent / "schema.sql"


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect() -> sqlite3.Connection:
    ensure_dirs()
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    with db() as conn:
        conn.executescript(schema)
        _migrate(conn)
        _seed(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Apply additive column migrations for existing local SQLite databases."""
    def cols(table: str) -> set[str]:
        return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}

    route_cols = cols("routes")
    if "entrance" not in route_cols:
        conn.execute("ALTER TABLE routes ADD COLUMN entrance TEXT NOT NULL DEFAULT ''")
    if "destination" not in route_cols:
        conn.execute("ALTER TABLE routes ADD COLUMN destination TEXT NOT NULL DEFAULT ''")
    if "route_type" not in route_cols:
        conn.execute("ALTER TABLE routes ADD COLUMN route_type TEXT NOT NULL DEFAULT 'pedestrian'")
    if "source" not in route_cols:
        conn.execute("ALTER TABLE routes ADD COLUMN source TEXT NOT NULL DEFAULT 'surveyor'")
    if "approval_status" not in route_cols:
        conn.execute("ALTER TABLE routes ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'pending'")
    if "approved_by" not in route_cols:
        conn.execute("ALTER TABLE routes ADD COLUMN approved_by TEXT NOT NULL DEFAULT ''")
    if "approval_notes" not in route_cols:
        conn.execute("ALTER TABLE routes ADD COLUMN approval_notes TEXT NOT NULL DEFAULT ''")
    if "approved_at" not in route_cols:
        conn.execute("ALTER TABLE routes ADD COLUMN approved_at TEXT")

    video_cols = cols("videos")
    if "source" not in video_cols:
        conn.execute("ALTER TABLE videos ADD COLUMN source TEXT NOT NULL DEFAULT ''")
    if "capture_date" not in video_cols:
        conn.execute("ALTER TABLE videos ADD COLUMN capture_date TEXT NOT NULL DEFAULT ''")

    map_cols = cols("site_maps")
    if "current_survey_id" not in map_cols:
        conn.execute("ALTER TABLE site_maps ADD COLUMN current_survey_id INTEGER")
    if "version_num" not in map_cols:
        conn.execute("ALTER TABLE site_maps ADD COLUMN version_num INTEGER NOT NULL DEFAULT 1")

    dec_cols = cols("decisions")
    if "video_id" not in dec_cols:
        conn.execute("ALTER TABLE decisions ADD COLUMN video_id INTEGER")
    if "survey_id" not in dec_cols:
        conn.execute("ALTER TABLE decisions ADD COLUMN survey_id INTEGER")
    if "map_version_label" not in dec_cols:
        conn.execute("ALTER TABLE decisions ADD COLUMN map_version_label TEXT NOT NULL DEFAULT ''")

    act_cols = cols("corrective_actions")
    if "route_id" not in act_cols:
        conn.execute("ALTER TABLE corrective_actions ADD COLUMN route_id INTEGER")
    if "action_type" not in act_cols:
        conn.execute("ALTER TABLE corrective_actions ADD COLUMN action_type TEXT NOT NULL DEFAULT 'other'")
    if "evidence_path" not in act_cols:
        conn.execute("ALTER TABLE corrective_actions ADD COLUMN evidence_path TEXT")
    if "verifier_name" not in act_cols:
        conn.execute("ALTER TABLE corrective_actions ADD COLUMN verifier_name TEXT NOT NULL DEFAULT ''")
    if "verification_notes" not in act_cols:
        conn.execute("ALTER TABLE corrective_actions ADD COLUMN verification_notes TEXT NOT NULL DEFAULT ''")
    if "verified_at" not in act_cols:
        conn.execute("ALTER TABLE corrective_actions ADD COLUMN verified_at TEXT")

    # Backfill initial survey record for any pre-existing site map without a survey entry
    maps = conn.execute("SELECT * FROM site_maps WHERE image_path IS NOT NULL AND current_survey_id IS NULL").fetchall()
    for m in maps:
        existing = conn.execute("SELECT id FROM site_surveys WHERE site_id = ? ORDER BY id DESC LIMIT 1", (m["site_id"],)).fetchone()
        if existing:
            conn.execute("UPDATE site_maps SET current_survey_id = ? WHERE id = ?", (existing["id"], m["id"]))
        else:
            cur = conn.execute(
                """
                INSERT INTO site_surveys (
                    site_id, version_num, label, source_type, image_path, width, height,
                    video_id, coordinate_mode, created_at
                ) VALUES (?, 1, 'Survey v1', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    m["site_id"],
                    "video_frame" if m["source_video_id"] else "aerial_image",
                    m["image_path"],
                    m["width"],
                    m["height"],
                    m["source_video_id"],
                    m["coordinate_mode"] or "aerial_pixels",
                    m["updated_at"] or utcnow(),
                ),
            )
            conn.execute("UPDATE site_maps SET current_survey_id = ?, version_num = 1 WHERE id = ?", (cur.lastrowid, m["id"]))


def _seed(conn: sqlite3.Connection) -> None:
    now = utcnow()
    user = conn.execute("SELECT id FROM users LIMIT 1").fetchone()
    if user is None:
        conn.execute(
            "INSERT INTO users (name, email, role, created_at) VALUES (?, ?, ?, ?)",
            ("Site Supervisor", "supervisor@sitefirst.local", "supervisor", now),
        )
    site = conn.execute("SELECT id FROM sites LIMIT 1").fetchone()
    if site is None:
        conn.execute(
            "INSERT INTO sites (name, location, description, created_at) VALUES (?, ?, ?, ?)",
            (
                "Primary Site",
                "",
                "Created automatically on first launch so footage can be uploaded immediately. Rename it from My Sites.",
                now,
            ),
        )
    defaults = {
        "model_path": "yolov8n.pt",
        "confidence": "0.35",
        "frame_stride": "2",
        "device": "auto",
        "classes": ",".join(DEFAULT_CLASS_FILTER),
        "trail_seconds": "2",
    }
    for key, value in defaults.items():
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            (key, value),
        )


def row_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return dict(row)


def rows(cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


def get_settings(conn: sqlite3.Connection | None = None) -> dict[str, str]:
    def _read(c):
        return {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM settings")}

    if conn is not None:
        return _read(conn)
    with db() as c:
        return _read(c)


def log_activity(
    conn: sqlite3.Connection,
    event_type: str,
    message: str,
    *,
    site_id: int | None = None,
    video_id: int | None = None,
    inspection_id: int | None = None,
    payload: dict | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO activity_logs (site_id, video_id, inspection_id, event_type, message, payload, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            site_id,
            video_id,
            inspection_id,
            event_type,
            message,
            json.dumps(payload or {}),
            utcnow(),
        ),
    )


def query_one(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> dict | None:
    return row_dict(conn.execute(sql, tuple(params)).fetchone())


def query_all(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    return rows(conn.execute(sql, tuple(params)))
