"""Runs real Ultralytics YOLO + ByteTrack when weights can be loaded."""

import io
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import pytest

BUS_URL = "https://ultralytics.com/images/bus.jpg"


def _bus_frame(tmp_path: Path):
    image_path = tmp_path / "bus.jpg"
    try:
        urllib.request.urlretrieve(BUS_URL, image_path)
    except Exception as exc:
        pytest.skip(f"Could not download the Ultralytics bus sample: {exc}")
    frame = cv2.imread(str(image_path))
    if frame is None:
        pytest.skip("Downloaded sample was not a readable image.")
    return cv2.resize(frame, (640, 360))


def test_yolo_bytetrack_on_synthetic_clip(tmp_path):
    pytest.importorskip("ultralytics")
    pytest.importorskip("torch")
    from services.object_detector import detect_and_track, get_model, reset_tracker

    model = get_model("yolov8n.pt")
    reset_tracker()
    source = np.zeros((360, 640, 3), dtype=np.uint8)
    # A blank frame is still a real forward pass. It must return a list, never invented boxes.
    objects = detect_and_track(model, source, conf=0.25, class_ids=[0, 2, 7], device="cpu")
    assert isinstance(objects, list)
    for obj in objects:
        assert {"track_id", "class_name", "x1", "y1", "x2", "y2"} <= set(obj)
        assert obj["x2"] >= obj["x1"]

    video = Path(tmp_path) / "motion.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 8, (640, 360))
    for i in range(6):
        frame = source.copy()
        cv2.rectangle(frame, (40 + i * 30, 80), (160 + i * 30, 200), (30, 30, 180), -1)
        writer.write(frame)
    writer.release()
    capture = cv2.VideoCapture(str(video))
    ok, frame = capture.read()
    capture.release()
    assert ok
    reset_tracker()
    second = detect_and_track(model, frame, conf=0.25, class_ids=None, device="cpu")
    assert isinstance(second, list)


def test_real_detection_and_annotated_video(client, tmp_path):
    """Detect a real bus photo panned across a short clip, then write an annotated file."""
    pytest.importorskip("ultralytics")
    frame = _bus_frame(tmp_path)
    video_path = tmp_path / "bus-pan.avi"
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"MJPG"), 5, (640, 360))
    assert writer.isOpened()
    for shift in (0, 20, 40, 60):
        canvas = np.zeros_like(frame)
        canvas[:, shift:] = frame[:, : frame.shape[1] - shift]
        writer.write(canvas)
    writer.release()

    site_id = client.get("/api/sites").get_json()["sites"][0]["id"]
    uploaded = client.post(
        "/api/videos",
        data={"site_id": site_id, "file": (io.BytesIO(video_path.read_bytes()), "bus-pan.avi")},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201, uploaded.get_json()
    video_id = uploaded.get_json()["id"]
    queued = client.post(
        f"/api/videos/{video_id}/analyze",
        json={"confidence": 0.25, "frame_stride": 1, "device": "cpu", "classes": ["bus", "person", "car"]},
    )
    assert queued.status_code == 202, queued.get_json()
    job_id = queued.get_json()["id"]

    from services.video_processor import process_job

    process_job(job_id)
    job = client.get(f"/api/jobs/{job_id}").get_json()
    assert job["status"] == "completed", job.get("error") or job
    assert job["detection_count"] > 0
    assert job["track_count"] > 0
    tracking = client.get(f"/api/videos/{video_id}/tracking").get_json()
    classes = {track["class_name"] for track in tracking["tracks"]}
    assert classes & {"person", "bus", "car", "truck", "motorcycle"}
    ids = [track["track_id"] for track in tracking["tracks"]]
    assert len(ids) == len(set(ids))
    assert tracking["tracks"][0]["points"][0]["t"] >= 0
    annotated = client.get(f"/api/videos/{video_id}/annotated")
    assert annotated.status_code == 200
    assert len(annotated.data) > 1000
