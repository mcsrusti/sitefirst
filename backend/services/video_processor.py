"""Background video analysis: YOLO detection, ByteTrack IDs, annotated copy.

The original upload is left untouched. Annotated video is written under processed/.
"""

from __future__ import annotations

import json
import logging
import subprocess
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from config import VEHICLE_CLASSES
from database import db, log_activity, query_one, utcnow
from services.geometry import repeated_groups
from services.media import probe_video
from services.object_detector import class_ids_for, detect_and_track, get_model, reset_tracker
from services.object_tracker import TrackRecorder

logger = logging.getLogger("sitefirst.processor")


class JobCancelled(Exception):
    """Raised when a supervisor cancels a running analysis job."""

BGR = {
    "person": (96, 170, 70),
    "car": (200, 120, 40),
    "truck": (170, 80, 30),
    "bus": (40, 110, 180),
    "motorcycle": (30, 140, 190),
    "bicycle": (40, 150, 160),
}


def _resolve_device(requested: str) -> str:
    if requested and requested not in {"auto", ""}:
        if requested.startswith("cuda"):
            import torch

            if not torch.cuda.is_available():
                raise RuntimeError(
                    "CUDA was requested but PyTorch cannot see a GPU. Switch Settings → device to CPU or auto."
                )
        return requested
    try:
        import torch

        return "cuda:0" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def _draw(frame, objects, trails, show_labels=True):
    for obj in objects:
        track_id = obj.get("track_id")
        color = BGR.get(obj["class_name"], (180, 180, 180))
        p1 = (int(obj["x1"]), int(obj["y1"]))
        p2 = (int(obj["x2"]), int(obj["y2"]))
        cv2.rectangle(frame, p1, p2, color, 2)
        if track_id is not None:
            cx = int((obj["x1"] + obj["x2"]) / 2)
            cy = int((obj["y1"] + obj["y2"]) / 2)
            trails[track_id].append((cx, cy))
            if len(trails[track_id]) > 40:
                trails[track_id] = trails[track_id][-40:]
            pts = trails[track_id]
            if len(pts) >= 2:
                cv2.polylines(frame, [np.array(pts, dtype=np.int32)], False, color, 2)
        if show_labels:
            conf = obj.get("confidence") or 0
            label = f"{obj['class_name']} {track_id if track_id is not None else '-'} {conf:.2f}"
            cv2.putText(frame, label, (p1[0], max(16, p1[1] - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2, cv2.LINE_AA)
    return frame


def _transcode(src: Path, dst: Path) -> None:
    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(src),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(dst),
    ]
    flags = 0
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        flags = subprocess.CREATE_NO_WINDOW
    completed = subprocess.run(cmd, capture_output=True, text=True, creationflags=flags)
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-500:] or "ffmpeg failed")


def _update(job_id: int, **fields) -> None:
    if not fields:
        return
    keys = ", ".join(f"{k} = ?" for k in fields)
    with db() as conn:
        conn.execute(f"UPDATE jobs SET {keys} WHERE id = ?", (*fields.values(), job_id))


def _cancelled(job_id: int) -> bool:
    from services.jobs import is_cancelled

    return is_cancelled(job_id)


def process_job(job_id: int) -> None:
    with db() as conn:
        job = query_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if not job:
            return
        video = query_one(conn, "SELECT * FROM videos WHERE id = ?", (job["video_id"],))
    if not video:
        _update(job_id, status="failed", error="Video record is missing.", message="Failed", finished_at=utcnow())
        return
    if _cancelled(job_id):
        _update(job_id, status="cancelled", message="Cancelled before start", finished_at=utcnow())
        return

    _update(
        job_id,
        status="running",
        started_at=utcnow(),
        message="Opening video",
        progress=0,
    )
    with db() as conn:
        conn.execute("UPDATE videos SET status = ? WHERE id = ?", ("processing", video["id"]))

    try:
        _run(job, video)
    except JobCancelled:
        _update(job_id, status="cancelled", message="Analysis cancelled", finished_at=utcnow())
        with db() as conn:
            conn.execute("UPDATE videos SET status = ? WHERE id = ?", ("uploaded", video["id"]))
            log_activity(
                conn,
                "analysis_cancelled",
                f"Cancelled analysis for {video['original_name']}.",
                site_id=video["site_id"],
                video_id=video["id"],
                payload={"job_id": job_id},
            )
    except Exception as exc:
        logger.exception("Job %s failed", job_id)
        _update(
            job_id,
            status="failed",
            error=str(exc),
            message="Analysis failed",
            finished_at=utcnow(),
        )
        with db() as conn:
            conn.execute("UPDATE videos SET status = ? WHERE id = ?", ("error", video["id"]))
            log_activity(
                conn,
                "analysis_failed",
                f"Analysis failed for {video['original_name']}: {exc}",
                site_id=video["site_id"],
                video_id=video["id"],
                payload={"job_id": job_id},
            )


def _run(job: dict, video: dict) -> None:
    job_id = job["id"]
    source = Path(video["path"])
    if not source.exists():
        raise FileNotFoundError(f"Uploaded file is missing: {source}")

    meta = probe_video(source)
    fps = meta["fps"]
    width, height = meta["width"], meta["height"]
    frame_count = meta["frame_count"]
    stride = max(1, int(job["frame_stride"] or 1))
    confidence = float(job["confidence"] or 0.35)
    requested = [c.strip() for c in (job["class_filter"] or "").split(",") if c.strip()]
    device = _resolve_device(job["device"] or "auto")

    _update(
        job_id,
        frames_total=frame_count,
        message=f"Loading YOLO model on {device}",
        device=device,
    )
    model = get_model(job["model_path"])
    reset_tracker()
    class_ids, missing = class_ids_for(model, requested)
    if requested and not class_ids:
        raise RuntimeError(
            "None of the selected classes exist in this YOLO model: "
            + ", ".join(missing or requested)
            + ". The COCO model detects person, bicycle, car, motorcycle, bus and truck."
        )
    if missing:
        _update(job_id, message=f"Skipping unknown classes ({', '.join(missing)}). Running YOLO + ByteTrack.")

    out_dir = Path(job["tracking_path"]).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    avi_path = out_dir / "annotated.avi"
    mp4_path = out_dir / "annotated.mp4"
    even_w = width - (width % 2)
    even_h = height - (height % 2)
    out_fps = max(1.0, fps / stride)
    writer = cv2.VideoWriter(str(avi_path), cv2.VideoWriter_fourcc(*"MJPG"), out_fps, (even_w, even_h))
    if not writer.isOpened():
        writer = None

    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise RuntimeError("OpenCV could not read the uploaded video for analysis.")

    recorder = TrackRecorder()
    trails = defaultdict(list)
    preview = None
    preview_score = -1
    frame_idx = 0
    inferred = 0
    detection_rows = []

    try:
        while True:
            if _cancelled(job_id):
                raise JobCancelled()
            ok, frame = capture.read()
            if not ok:
                break
            timestamp = frame_idx / fps
            if frame_idx % stride == 0:
                objects = detect_and_track(
                    model,
                    frame,
                    conf=confidence,
                    class_ids=class_ids,
                    device=device,
                )
                inferred += 1
                recorder.add_frame(frame_idx, timestamp, objects)
                annotated = frame.copy()
                _draw(annotated, objects, trails)
                if writer is not None:
                    writer.write(annotated[:even_h, :even_w])
                if len(objects) > preview_score:
                    preview_score = len(objects)
                    preview = annotated
                for obj in objects:
                    detection_rows.append(
                        (
                            job_id,
                            video["id"],
                            frame_idx,
                            timestamp,
                            obj.get("track_id"),
                            obj.get("class_id"),
                            obj["class_name"],
                            obj.get("confidence"),
                            obj["x1"],
                            obj["y1"],
                            obj["x2"],
                            obj["y2"],
                        )
                    )
            frame_idx += 1
            if frame_idx % 10 == 0 or (frame_count and frame_idx == frame_count):
                progress = (frame_idx / frame_count * 100) if frame_count else 0
                _update(
                    job_id,
                    frames_done=frame_idx,
                    frames_inferred=inferred,
                    detection_count=len(recorder.detections),
                    track_count=len(recorder.tracks),
                    progress=progress,
                    message="Running YOLO + ByteTrack",
                )
                if detection_rows:
                    _flush_detections(detection_rows)
                    detection_rows.clear()
    finally:
        capture.release()
        if writer is not None:
            writer.release()
        reset_tracker()

    if frame_idx == 0:
        raise RuntimeError("The video did not contain any readable frames.")

    if detection_rows:
        _flush_detections(detection_rows)

    tracks = recorder.finish()
    repeated = repeated_groups(tracks, VEHICLE_CLASSES)
    summary = {}
    for track in tracks:
        summary[track["class_name"]] = summary.get(track["class_name"], 0) + 1

    preview_path = out_dir / "preview.jpg"
    if preview is not None:
        cv2.imwrite(str(preview_path), preview)
    elif writer is None:
        preview_path = None

    annotated_path = None
    message = "Saving tracking data"
    _update(job_id, message=message, progress=99, frames_done=frame_idx, frames_inferred=inferred)
    if avi_path.exists() and avi_path.stat().st_size > 0:
        try:
            _transcode(avi_path, mp4_path)
            annotated_path = str(mp4_path)
            avi_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning("H.264 transcode failed, keeping MJPG AVI: %s", exc)
            annotated_path = str(avi_path)
            message = "Tracking saved. Annotated video is MJPG because H.264 transcoding failed."

    tracking = {
        "video_id": video["id"],
        "job_id": job_id,
        "fps": fps,
        "width": width,
        "height": height,
        "frame_count": frame_idx,
        "frame_stride": stride,
        "coordinate_system": "video_pixels",
        "coordinate_note": (
            "Positions are pixels in the original video frame (origin top-left). "
            "They are not GPS coordinates. Calibrate the site map before treating them as site-plan locations."
        ),
        "model_path": job["model_path"],
        "device": device,
        "confidence": confidence,
        "summary": summary,
        "repeated_vehicle_paths": repeated,
        "tracks": tracks,
        "events": recorder.events,
    }
    tracking_path = Path(job["tracking_path"])
    tracking_path.write_text(json.dumps(tracking), encoding="utf-8")
    _store_tracks_and_events(video, job_id, tracks, recorder.events)

    final_message = "Analysis complete"
    if not tracks:
        final_message = (
            "Analysis complete. YOLO finished, and no objects passed the confidence threshold "
            "for the selected classes. Try a lower confidence or confirm the footage contains people or vehicles."
        )
    if message.startswith("Tracking saved"):
        final_message = final_message + " Annotated video kept as MJPG."

    _update(
        job_id,
        status="completed",
        progress=100,
        frames_done=frame_idx,
        frames_total=frame_count or frame_idx,
        frames_inferred=inferred,
        detection_count=len(recorder.detections),
        track_count=len(tracks),
        message=final_message,
        annotated_path=annotated_path,
        preview_path=str(preview_path) if preview_path and Path(preview_path).exists() else None,
        finished_at=utcnow(),
        error=None,
    )
    with db() as conn:
        conn.execute(
            "UPDATE videos SET status = ?, latest_job_id = ? WHERE id = ?",
            ("analysed", job_id, video["id"]),
        )
        log_activity(
            conn,
            "analysis_completed",
            f"Analysed {video['original_name']}: {len(tracks)} tracked objects.",
            site_id=video["site_id"],
            video_id=video["id"],
            payload={"job_id": job_id, "summary": summary},
        )


def _flush_detections(rows: list[tuple]) -> None:
    with db() as conn:
        conn.executemany(
            """
            INSERT INTO detections (
                job_id, video_id, frame, timestamp, track_id, class_id, class_name,
                confidence, x1, y1, x2, y2
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )


def _store_tracks_and_events(video: dict, job_id: int, tracks: list[dict], events: list[dict]) -> None:
    with db() as conn:
        for track in tracks:
            conn.execute(
                """
                INSERT INTO tracks (
                    job_id, video_id, track_id, class_name, class_id, avg_confidence,
                    first_frame, last_frame, first_timestamp, last_timestamp, point_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    video["id"],
                    track["track_id"],
                    track["class_name"],
                    track.get("class_id"),
                    track.get("avg_confidence"),
                    track.get("first_frame"),
                    track.get("last_frame"),
                    track.get("first_timestamp"),
                    track.get("last_timestamp"),
                    track.get("point_count"),
                ),
            )
        for event in events:
            details = json.dumps(event.get("details") or {})
            conn.execute(
                """
                INSERT INTO tracking_events (
                    job_id, video_id, track_id, event_type, class_name, frame, timestamp, x, y, details, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    video["id"],
                    event.get("track_id"),
                    event["event_type"],
                    event.get("class_name"),
                    event.get("frame"),
                    event.get("timestamp"),
                    event.get("x"),
                    event.get("y"),
                    details,
                    utcnow(),
                ),
            )
            if event["event_type"] == "potential_proximity":
                conn.execute(
                    """
                    INSERT INTO hazard_events (
                        site_id, video_id, job_id, track_id, other_track_id, event_type, class_name,
                        timestamp, end_timestamp, x, y, status, details, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
                    """,
                    (
                        video["site_id"],
                        video["id"],
                        job_id,
                        event.get("track_id"),
                        event.get("other_track_id"),
                        event["event_type"],
                        event.get("class_name"),
                        event.get("timestamp"),
                        event.get("end_timestamp"),
                        event.get("x"),
                        event.get("y"),
                        details,
                        utcnow(),
                    ),
                )
