"""Single-worker queue so YOLO analysis does not block HTTP requests."""

from __future__ import annotations

import logging
import os
import threading

from config import processed_dir
from database import db, get_settings, log_activity, query_one, utcnow

logger = logging.getLogger("sitefirst.jobs")

_queue: list[int] = []
_lock = threading.Lock()
_cancelled: set[int] = set()
_started = False
_wake = threading.Event()


def is_cancelled(job_id: int) -> bool:
    with _lock:
        return job_id in _cancelled


def cancel_job(job_id: int) -> None:
    with _lock:
        _cancelled.add(job_id)
    _wake.set()


def start_worker() -> None:
    global _started
    if os.environ.get("SITEFIRST_WORKER", "1") == "0":
        return
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, name="sitefirst-analysis", daemon=True).start()


def enqueue(video_id: int, options: dict) -> dict:
    return _insert_job(video_id, options)


def _insert_job(video_id: int, options: dict) -> dict:
    with db() as conn:
        video = query_one(conn, "SELECT * FROM videos WHERE id = ?", (video_id,))
        if not video:
            raise LookupError("Video not found.")
        active = query_one(
            conn,
            "SELECT * FROM jobs WHERE video_id = ? AND status IN ('queued', 'running') ORDER BY id DESC LIMIT 1",
            (video_id,),
        )
        if active:
            return dict(active)
        settings = get_settings(conn)
        confidence = options.get("confidence")
        if confidence is None:
            confidence = settings.get("confidence") or 0.35
        stride = options.get("frame_stride")
        if stride is None:
            stride = settings.get("frame_stride") or 2
        device = options.get("device") or settings.get("device") or "auto"
        classes = options.get("classes")
        if classes is None:
            classes = settings.get("classes") or ""
        if isinstance(classes, list):
            classes = ",".join(classes)
        model_path = options.get("model_path") or settings.get("model_path") or "yolov8n.pt"
        stride = max(1, min(int(stride), 30))
        confidence = min(0.95, max(0.05, float(confidence)))
        now = utcnow()
        cursor = conn.execute(
            """
            INSERT INTO jobs (
                video_id, status, progress, message, confidence, class_filter, frame_stride,
                device, model_path, created_at
            ) VALUES (?, 'queued', 0, 'Queued', ?, ?, ?, ?, ?, ?)
            """,
            (video_id, confidence, classes, stride, device, model_path, now),
        )
        job_id = cursor.lastrowid
        out_dir = processed_dir() / str(video_id) / str(job_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        tracking_path = str(out_dir / "tracking.json")
        conn.execute("UPDATE jobs SET tracking_path = ? WHERE id = ?", (tracking_path, job_id))
        conn.execute("UPDATE videos SET status = ? WHERE id = ?", ("queued", video_id))
        log_activity(
            conn,
            "analysis_queued",
            f"Queued analysis for {video['original_name']}.",
            site_id=video["site_id"],
            video_id=video_id,
            payload={"job_id": job_id, "confidence": confidence, "frame_stride": stride, "device": device},
        )
        job = query_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
    with _lock:
        _queue.append(job_id)
    _wake.set()
    start_worker()
    return dict(job)


def _loop() -> None:
    from services.video_processor import process_job

    while True:
        job_id = None
        with _lock:
            if _queue:
                job_id = _queue.pop(0)
        if job_id is None:
            _wake.wait(timeout=0.5)
            _wake.clear()
            continue
        try:
            process_job(job_id)
        except Exception:
            logger.exception("Unhandled analysis error for job %s", job_id)
