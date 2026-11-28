"""Video upload, streaming, analysis jobs and tracking results (RBAC & ownership-enforced)."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from flask import Response, jsonify, request, send_file
from werkzeug.utils import secure_filename

from config import ALLOWED_VIDEO_EXTENSIONS, MAX_UPLOAD_BYTES, processed_dir, uploads_dir
from database import db, log_activity, query_all, query_one, utcnow
from routes.util import api, error, latest_job, read_json, video_or_404, within
from services.auth import (
    can_access_video,
    get_current_user,
    has_site_access,
    log_audit,
    login_required,
    roles_required,
)
from services.jobs import cancel_job, enqueue
from services.media import extract_frame_jpeg, probe_video


def _authorized_video(video_id: int, *, write: bool = False):
    user = get_current_user()
    if not user:
        return None, error("Authentication required.", 401)
    video = video_or_404(video_id)
    if not video:
        return None, error("Video not found.", 404)
    with db() as conn:
        if write:
            if user["role"] not in {"admin", "supervisor"}:
                return None, error("Only supervisors or admins can modify drone videos.", 403)
            if user["role"] != "admin" and video.get("uploaded_by") != user["id"]:
                return None, error("You can only modify or analyse videos you uploaded.", 403)
            if not has_site_access(conn, user, video["site_id"]):
                return None, error("You do not have access to this site.", 403)
        elif not can_access_video(conn, user, video):
            return None, error("You do not have permission to access this video.", 403)
    return video, None


@api.get("/videos")
@login_required
def list_videos():
    user = get_current_user()
    if user["role"] == "worker":
        return error("Workers cannot access private drone video libraries.", 403)
    site_id = request.args.get("site_id", type=int)
    sql = """
        SELECT v.*, u.full_name AS uploader_name
        FROM videos v
        LEFT JOIN users u ON u.id = v.uploaded_by
        WHERE 1 = 1
    """
    params = []
    if site_id:
        sql += " AND v.site_id = ?"
        params.append(site_id)
    sql += " ORDER BY v.id DESC"
    with db() as conn:
        rows = query_all(conn, sql, params)
        allowed = [v for v in rows if can_access_video(conn, user, v)]
    return jsonify({"videos": allowed})


@api.post("/videos")
@roles_required("admin", "supervisor")
def upload_video():
    user = get_current_user()
    if request.content_length and request.content_length > MAX_UPLOAD_BYTES:
        return error("File exceeds the 2 GB upload limit.", 413)
    upload = request.files.get("file")
    site_id = request.form.get("site_id", type=int)
    source = (request.form.get("source") or "").strip()
    capture_date = (request.form.get("capture_date") or "").strip()
    shared = 1 if str(request.form.get("shared_with_team") or "0") in {"1", "true", "True"} else 0
    if upload is None or not upload.filename:
        return error("Choose a video file to upload.", 400)
    if not site_id:
        return error("Select a site before uploading footage.", 400)
    filename = secure_filename(upload.filename)
    extension = (Path(filename).suffix or Path(upload.filename).suffix).lower()
    if extension not in ALLOWED_VIDEO_EXTENSIONS:
        return error(
            "Unsupported format. Upload MP4, AVI, MOV, MKV, WebM, M4V, WMV or MPEG.",
            400,
        )
    with db() as conn:
        site = query_one(conn, "SELECT id, name FROM sites WHERE id = ?", (site_id,))
        if not site:
            return error("Site not found.", 404)
        if not has_site_access(conn, user, site_id):
            return error("You are not assigned to this site.", 403)

    stored = f"{uuid.uuid4().hex}{extension}"
    destination = uploads_dir() / "videos" / stored
    destination.parent.mkdir(parents=True, exist_ok=True)
    upload.save(destination)
    try:
        meta = probe_video(destination)
    except ValueError as exc:
        destination.unlink(missing_ok=True)
        return error(str(exc), 400)

    with db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO videos (
                site_id, original_name, stored_name, path, size_bytes, duration_sec,
                width, height, fps, source, capture_date, uploaded_by, shared_with_team, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'uploaded', ?)
            """,
            (
                site_id,
                upload.filename,
                stored,
                str(destination),
                destination.stat().st_size,
                meta["duration_sec"],
                meta["width"],
                meta["height"],
                meta["fps"],
                source,
                capture_date,
                user["id"],
                shared,
                utcnow(),
            ),
        )
        video = query_one(conn, "SELECT * FROM videos WHERE id = ?", (cursor.lastrowid,))
        log_audit(
            conn,
            user["id"],
            "video_uploaded",
            site_id=site_id,
            record_type="video",
            record_id=video["id"],
            details=upload.filename,
        )
        log_activity(
            conn,
            "video_uploaded",
            f"Uploaded {upload.filename}.",
            site_id=site_id,
            video_id=video["id"],
            payload={
                "duration_sec": meta["duration_sec"],
                "width": meta["width"],
                "height": meta["height"],
                "source": source,
                "capture_date": capture_date,
            },
        )
    return jsonify(video), 201


@api.put("/videos/<int:video_id>")
@roles_required("admin", "supervisor")
def update_video(video_id: int):
    video, problem = _authorized_video(video_id, write=True)
    if problem:
        return problem
    payload = request.get_json(silent=True) or {}
    with db() as conn:
        source = (payload.get("source") if "source" in payload else video.get("source") or "").strip()
        capture_date = (payload.get("capture_date") if "capture_date" in payload else video.get("capture_date") or "").strip()
        shared = (
            (1 if payload["shared_with_team"] else 0)
            if "shared_with_team" in payload
            else (video.get("shared_with_team") or 0)
        )
        conn.execute(
            "UPDATE videos SET source = ?, capture_date = ?, shared_with_team = ? WHERE id = ?",
            (source, capture_date, shared, video_id),
        )
        updated = query_one(conn, "SELECT * FROM videos WHERE id = ?", (video_id,))
        log_activity(
            conn,
            "video_metadata_updated",
            f"Updated footage metadata for {video['original_name']}.",
            site_id=video["site_id"],
            video_id=video_id,
            payload={"source": source, "capture_date": capture_date, "shared_with_team": shared},
        )
    return jsonify(updated)


@api.get("/videos/<int:video_id>")
@login_required
def get_video(video_id: int):
    video, problem = _authorized_video(video_id)
    if problem:
        return problem
    with db() as conn:
        jobs = query_all(conn, "SELECT * FROM jobs WHERE video_id = ? ORDER BY id DESC", (video_id,))
    video["jobs"] = jobs
    return jsonify(video)


@api.delete("/videos/<int:video_id>")
@roles_required("admin", "supervisor")
def delete_video(video_id: int):
    user = get_current_user()
    video, problem = _authorized_video(video_id, write=True)
    if problem:
        return problem
    try:
        path = within(uploads_dir(), Path(video["path"]))
        path.unlink(missing_ok=True)
    except ValueError:
        return error("Stored video path is invalid.", 500)
    folder = processed_dir() / str(video_id)
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    with db() as conn:
        log_audit(conn, user["id"], "video_deleted", site_id=video["site_id"], record_type="video", record_id=video_id)
        log_activity(
            conn,
            "video_deleted",
            f"Deleted {video['original_name']}.",
            site_id=video["site_id"],
            video_id=video_id,
        )
        conn.execute("DELETE FROM videos WHERE id = ?", (video_id,))
    return jsonify({"deleted": video_id})


@api.get("/videos/<int:video_id>/file")
@login_required
def stream_video(video_id: int):
    video, problem = _authorized_video(video_id)
    if problem:
        return problem
    path = within(uploads_dir(), Path(video["path"]))
    if not path.exists():
        return error("Video file is missing from disk.", 404)
    return send_file(path, conditional=True, download_name=video["original_name"])


@api.get("/videos/<int:video_id>/frame")
@login_required
def video_frame(video_id: int):
    video, problem = _authorized_video(video_id)
    if problem:
        return problem
    timestamp = request.args.get("t", default=0, type=float)
    try:
        payload = extract_frame_jpeg(Path(video["path"]), timestamp)
    except ValueError as exc:
        return error(str(exc), 400)
    return Response(payload, mimetype="image/jpeg")


@api.post("/videos/<int:video_id>/analyze")
@roles_required("admin", "supervisor")
def analyze_video(video_id: int):
    video, problem = _authorized_video(video_id, write=True)
    if problem:
        return problem
    options = request.get_json(silent=True) or {}
    try:
        job = enqueue(video_id, options)
    except LookupError as exc:
        return error(str(exc), 404)
    except (TypeError, ValueError) as exc:
        return error(f"Invalid analysis settings: {exc}", 400)
    status = 200 if job["status"] == "running" else 202
    return jsonify(job), status


@api.get("/videos/<int:video_id>/jobs")
@login_required
def video_jobs(video_id: int):
    video, problem = _authorized_video(video_id)
    if problem:
        return problem
    with db() as conn:
        jobs = query_all(conn, "SELECT * FROM jobs WHERE video_id = ? ORDER BY id DESC", (video_id,))
    return jsonify({"jobs": jobs})


@api.get("/jobs/<int:job_id>")
@login_required
def get_job(job_id: int):
    with db() as conn:
        job = query_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not job:
        return error("Job not found.", 404)
    _video, problem = _authorized_video(job["video_id"])
    if problem:
        return problem
    job["frames_remaining"] = max(0, (job.get("frames_total") or 0) - (job.get("frames_done") or 0))
    return jsonify(job)


@api.post("/jobs/<int:job_id>/cancel")
@roles_required("admin", "supervisor")
def cancel(job_id: int):
    with db() as conn:
        job = query_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if not job:
            return error("Job not found.", 404)
    _video, problem = _authorized_video(job["video_id"], write=True)
    if problem:
        return problem
    with db() as conn:
        if job["status"] in {"completed", "failed", "cancelled"}:
            return jsonify(job)
        conn.execute(
            "UPDATE jobs SET status = ?, message = ? WHERE id = ? AND status = 'queued'",
            ("cancelled", "Cancelled while queued", job_id),
        )
    cancel_job(job_id)
    with db() as conn:
        job = query_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
    return jsonify(job)


@api.get("/videos/<int:video_id>/tracking")
@login_required
def tracking(video_id: int):
    video, problem = _authorized_video(video_id)
    if problem:
        return problem
    job_id = request.args.get("job_id", type=int)
    with db() as conn:
        if job_id:
            job = query_one(conn, "SELECT * FROM jobs WHERE id = ? AND video_id = ?", (job_id, video_id))
        else:
            job = latest_job(video)
    if not job:
        return error("This video has not been analysed yet.", 404)
    data = read_json(job.get("tracking_path"))
    if data is None:
        return error("Tracking results are not available for this job.", 404)
    if request.args.get("download") == "1":
        return Response(
            json.dumps(data, indent=2),
            mimetype="application/json",
            headers={"Content-Disposition": f'attachment; filename="sitefirst-tracking-{video_id}.json"'},
        )
    return jsonify(data)


@api.get("/videos/<int:video_id>/annotated")
@login_required
def annotated(video_id: int):
    video, problem = _authorized_video(video_id)
    if problem:
        return problem
    job_id = request.args.get("job_id", type=int) or video.get("latest_job_id")
    with db() as conn:
        job = query_one(conn, "SELECT * FROM jobs WHERE id = ? AND video_id = ?", (job_id, video_id))
    if not job or not job.get("annotated_path"):
        return error("Annotated video is not ready.", 404)
    path = within(processed_dir(), Path(job["annotated_path"]))
    if not path.exists():
        return error("Annotated file is missing from disk.", 404)
    download = request.args.get("download") == "1"
    return send_file(
        path,
        conditional=True,
        as_attachment=download,
        download_name=f"sitefirst-annotated-{video_id}.mp4",
    )


@api.get("/jobs/<int:job_id>/preview")
@login_required
def job_preview(job_id: int):
    with db() as conn:
        job = query_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not job or not job.get("preview_path"):
        return error("No evidence frame is available for this job.", 404)
    _video, problem = _authorized_video(job["video_id"])
    if problem:
        return problem
    path = within(processed_dir(), Path(job["preview_path"]))
    if not path.exists():
        return error("Evidence frame is missing from disk.", 404)
    return send_file(path, mimetype="image/jpeg", conditional=True)
