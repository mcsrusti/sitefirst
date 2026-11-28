"""API tests that do not require YOLO weights."""

import io

import cv2
import numpy as np


def _video_bytes():
    path_buffer = io.BytesIO()
    # OpenCV writes to a real file more reliably than a memory buffer.
    import tempfile
    from pathlib import Path

    target = Path(tempfile.mkdtemp()) / "clip.avi"
    writer = cv2.VideoWriter(str(target), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    assert writer.isOpened()
    for i in range(8):
        frame = np.full((240, 320, 3), 30, dtype=np.uint8)
        cv2.rectangle(frame, (20 + i * 12, 60), (90 + i * 12, 140), (40, 180, 40), -1)
        writer.write(frame)
    writer.release()
    payload = target.read_bytes()
    return payload


def test_health_and_seeded_site(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    sites = client.get("/api/sites").get_json()["sites"]
    assert len(sites) >= 1
    dash = client.get("/api/dashboard").get_json()
    assert dash["stats"]["sites"] >= 1
    assert dash["stats"]["videos"] == 0


def test_rejects_invalid_video_type(client):
    site_id = client.get("/api/sites").get_json()["sites"][0]["id"]
    response = client.post(
        "/api/videos",
        data={"site_id": site_id, "file": (io.BytesIO(b"not a video"), "notes.txt")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert "Unsupported" in response.get_json()["error"]


def test_upload_list_and_delete_video(client):
    site_id = client.get("/api/sites").get_json()["sites"][0]["id"]
    response = client.post(
        "/api/videos",
        data={"site_id": site_id, "file": (io.BytesIO(_video_bytes()), "flyover.avi")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201, response.get_json()
    video = response.get_json()
    assert video["width"] == 320
    assert video["height"] == 240
    assert video["duration_sec"] > 0
    listed = client.get(f"/api/videos?site_id={site_id}").get_json()["videos"]
    assert any(item["id"] == video["id"] for item in listed)
    frame = client.get(f"/api/videos/{video['id']}/frame?t=0")
    assert frame.status_code == 200
    assert frame.mimetype == "image/jpeg"
    deleted = client.delete(f"/api/videos/{video['id']}")
    assert deleted.status_code == 200


def test_non_ascii_video_upload_preserves_extension(client):
    site_id = client.get("/api/sites").get_json()["sites"][0]["id"]
    response = client.post(
        "/api/videos",
        data={
            "site_id": site_id,
            "source": "DJI Mavic 3E",
            "capture_date": "2026-11-27",
            "file": (io.BytesIO(_video_bytes()), "无人机航拍.avi"),
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert body["stored_name"].endswith(".avi")
    assert body["source"] == "DJI Mavic 3E"
    assert body["capture_date"] == "2026-11-27"


def test_survey_compare_reopen_action_verify_and_handover(client):
    from PIL import Image

    site_id = client.get("/api/sites").get_json()["sites"][0]["id"]

    def img_bytes(color):
        buf = io.BytesIO()
        Image.new("RGB", (200, 150), color).save(buf, format="PNG")
        buf.seek(0)
        return buf

    # Upload video + two aerial surveys
    vid = client.post(
        "/api/videos",
        data={"site_id": site_id, "source": "Phantom 4 RTK", "capture_date": "2026-11-26", "file": (io.BytesIO(_video_bytes()), "survey.avi")},
        content_type="multipart/form-data",
    )
    assert vid.status_code == 201
    video_id = vid.get_json()["id"]

    s1 = client.post(
        f"/api/sites/{site_id}/map",
        data={"label": "Morning v1", "source_name": "UAV-1", "capture_date": "2026-11-26", "file": (img_bytes((30, 60, 90)), "s1.png")},
        content_type="multipart/form-data",
    )
    assert s1.status_code == 200
    s2 = client.post(
        f"/api/sites/{site_id}/map",
        data={"label": "Afternoon v2", "source_name": "UAV-1", "capture_date": "2026-11-27", "file": (img_bytes((90, 60, 30)), "s2.png")},
        content_type="multipart/form-data",
    )
    assert s2.status_code == 200

    surveys = client.get(f"/api/sites/{site_id}/surveys").get_json()["surveys"]
    assert len(surveys) >= 2
    newer_id, older_id = surveys[0]["id"], surveys[1]["id"]

    # Create route, inspection, and proceed decision (snapshots route, video, map version)
    route = client.post(
        f"/api/sites/{site_id}/routes",
        json={"name": "Route A", "entrance": "East Gate", "destination": "Bay 1", "points": [[10, 10], [100, 100]], "width": 20},
    ).get_json()
    insp = client.post(
        "/api/inspections",
        json={"site_id": site_id, "video_id": video_id, "name": "Shift 1", "work_area": "Bay 1", "entrance": "East Gate", "destination": "Zone C"},
    ).get_json()
    insp_id = insp["id"]

    dec = client.post(
        f"/api/inspections/{insp_id}/decision",
        json={
            "decision": "proceed",
            "route_id": route["id"],
            "entrance": "East Gate",
            "reason": "Clear path verified during morning review.",
            "supervisor_name": "Morgan",
            "acknowledged": True,
        },
    )
    assert dec.status_code == 201, dec.get_json()
    dec_json = dec.get_json()
    assert dec_json["video_id"] == video_id
    assert dec_json["survey_id"] == newer_id
    assert "v2" in dec_json["map_version_label"]

    # Pin a site change and confirm & reopen route review
    chg = client.post(
        f"/api/sites/{site_id}/survey-changes",
        json={
            "older_survey_id": older_id,
            "newer_survey_id": newer_id,
            "inspection_id": insp_id,
            "route_id": route["id"],
            "change_type": "new_obstruction",
            "title": "New concrete barrier on East Gate path",
            "x": 55,
            "y": 55,
            "confirm_reopen": True,
        },
    )
    assert chg.status_code == 200, chg.get_json()
    assert insp_id in chg.get_json()["reopened_inspections"]

    detail = client.get(f"/api/inspections/{insp_id}").get_json()
    assert detail["status"] == "needs_ground_verification"
    assert len(detail["decisions"]) == 1  # Earlier decision preserved
    assert len(detail["checks"]) >= 1

    # Assign corrective action and require evidence + verifier before closing
    act = client.post(
        f"/api/inspections/{insp_id}/actions",
        json={"action_type": "clear_entrance", "description": "Remove barrier at East Gate", "assignee": "Sam", "route_id": route["id"]},
    )
    assert act.status_code == 201
    act_id = act.get_json()["id"]

    bad_close = client.put(f"/api/actions/{act_id}", json={"status": "done", "verifier_name": "Taylor"})
    assert bad_close.status_code == 400

    good_close = client.put(
        f"/api/actions/{act_id}",
        data={"status": "done", "verifier_name": "Taylor", "verification_notes": "Cleared and photographed", "evidence": (img_bytes((10, 120, 40)), "after.png")},
        content_type="multipart/form-data",
    )
    assert good_close.status_code == 200, good_close.get_json()
    assert good_close.get_json()["status"] == "done"
    assert good_close.get_json()["verifier_name"] == "Taylor"
    assert client.get(f"/api/actions/{act_id}/evidence").status_code == 200

    # Handover JSON, Handover PDF, Full JSON export, and Timeline check
    handover = client.get(f"/api/reports/inspections/{insp_id}/handover")
    assert handover.status_code == 200
    h_json = handover.get_json()
    assert h_json["selected_route"] == "Route A"
    assert len(h_json["pending_ground_checks"]) >= 1
    assert len(h_json["evidence_references"]) >= 2

    h_pdf = client.get(f"/api/reports/inspections/{insp_id}/handover.pdf")
    assert h_pdf.status_code == 200
    assert h_pdf.data.startswith(b"%PDF")

    export_json = client.get(f"/api/reports/inspections/{insp_id}/export.json")
    assert export_json.status_code == 200
    assert export_json.get_json()["inspection"]["id"] == insp_id

    timeline = client.get(f"/api/timeline?site_id={site_id}").get_json()["events"]
    types = {e["event_type"] for e in timeline}
    assert {"inspection_reopened", "action_assigned", "action_closed", "supervisor_decision"} <= types

    # Alternate entrances & blocked entrance check
    client.post(f"/api/sites/{site_id}/pins", json={"label": "Gate 1", "pin_type": "entrance", "x": 15, "y": 15})
    client.post(f"/api/sites/{site_id}/pins", json={"label": "Gate 2", "pin_type": "entrance", "x": 160, "y": 120})
    client.post(
        f"/api/sites/{site_id}/zones",
        json={"name": "Blocked Gate 1", "zone_type": "blocked_entrance", "polygon": [[0, 0], [30, 0], [30, 30], [0, 30]]},
    )
    aps = client.get(f"/api/sites/{site_id}/access-points").get_json()["access_points"]
    by_label = {ap["label"]: ap for ap in aps}
    assert by_label["Gate 1"]["blocked"] is True
    assert by_label["Gate 2"]["blocked"] is False


def test_compare_and_evaluate_work_on_uncalibrated_aerial_map(client, tmp_path):
    import json
    from PIL import Image
    from database import db

    site_id = client.get("/api/sites").get_json()["sites"][0]["id"]
    vid = client.post(
        "/api/videos",
        data={"site_id": site_id, "file": (io.BytesIO(_video_bytes()), "clip.avi")},
        content_type="multipart/form-data",
    ).get_json()["id"]

    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (40, 60, 80)).save(buf, format="PNG")
    buf.seek(0)
    up_map = client.post(f"/api/sites/{site_id}/map", data={"file": (buf, "aerial.png")}, content_type="multipart/form-data")
    assert up_map.status_code == 200

    track_file = tmp_path / "tracking.json"
    track_file.write_text(
        json.dumps({
            "video_id": vid,
            "job_id": 1,
            "width": 320,
            "height": 240,
            "tracks": [
                {
                    "track_id": 1,
                    "class_name": "car",
                    "points": [
                        {"t": 0.0, "frame": 0, "cx": 10, "cy": 120},
                        {"t": 2.0, "frame": 20, "cx": 300, "cy": 120},
                    ],
                }
            ],
            "events": [],
        }),
        encoding="utf-8",
    )
    with db() as conn:
        conn.execute(
            "INSERT INTO jobs (id, video_id, status, progress, tracking_path, created_at) VALUES (1, ?, 'completed', 100, ?, '2026-01-01T00:00:00+00:00')",
            (vid, str(track_file)),
        )
        conn.execute("UPDATE videos SET status = 'analysed', latest_job_id = 1 WHERE id = ?", (vid,))

    route_id = client.post(
        f"/api/sites/{site_id}/routes",
        json={"name": "Route A", "points": [[320, 50], [320, 400]], "width": 20},
    ).get_json()["id"]

    comp = client.post("/api/routes/compare", json={"site_id": site_id, "video_id": vid, "route_ids": [route_id]})
    assert comp.status_code == 200, comp.get_json()
    res = comp.get_json()["results"]
    assert res["coordinate_mode"] == "uncalibrated_scaled_pixels"
    assert res["routes"][0]["observed_vehicle_crossings"] >= 1
    assert "calibration_note" in res

    ev = client.post(f"/api/sites/{site_id}/evaluate", json={"video_id": vid})
    assert ev.status_code == 200, ev.get_json()
    assert ev.get_json()["coordinate_system"] == "uncalibrated_scaled_pixels"


def test_zone_route_and_pdf(client):
    site_id = client.get("/api/sites").get_json()["sites"][0]["id"]
    zone = client.post(
        f"/api/sites/{site_id}/zones",
        json={"name": "Pit", "zone_type": "restricted", "polygon": [[0, 0], [10, 0], [10, 10]]},
    )
    assert zone.status_code == 201
    route = client.post(
        f"/api/sites/{site_id}/routes",
        json={
            "name": "Route A",
            "entrance": "North Gate",
            "destination": "Bay 2",
            "points": [{"x": 0, "y": 0}, {"x": 50, "y": 10}],
            "width": 12,
        },
    )
    assert route.status_code == 201
    assert route.get_json()["points"][0] == [0.0, 0.0]
    assert route.get_json()["entrance"] == "North Gate"
    assert route.get_json()["destination"] == "Bay 2"
    inspection = client.post(
        "/api/inspections",
        json={
            "name": "Morning & West Entry <Check>",
            "site_id": site_id,
            "supervisor_name": "Alex",
            "job_description": "Walk the west edge & inspect <loading> bay",
        },
    )
    assert inspection.status_code == 201
    inspection_id = inspection.get_json()["id"]
    pdf = client.get(f"/api/reports/inspections/{inspection_id}/pdf")
    assert pdf.status_code == 200
    assert pdf.mimetype == "application/pdf"
    assert pdf.data.startswith(b"%PDF")
    decision = client.post(
        f"/api/inspections/{inspection_id}/decision",
        json={
            "decision": "hold",
            "reason": "Open review items & barriers need a walk-down before entry.",
            "supervisor_name": "Alex",
            "acknowledged": True,
            "follow_ups": ["Recheck the west gate & barriers"],
        },
    )
    assert decision.status_code == 201
