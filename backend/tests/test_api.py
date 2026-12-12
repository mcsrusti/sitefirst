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


def test_map_scale_and_route_distance_blockage_api(client, tmp_path):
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
    Image.new("RGB", (400, 300), (40, 60, 80)).save(buf, format="PNG")
    buf.seek(0)
    client.post(f"/api/sites/{site_id}/map", data={"file": (buf, "aerial.png")}, content_type="multipart/form-data")
    scale = client.put(f"/api/sites/{site_id}/map/scale", json={"meters_per_pixel": 0.5})
    assert scale.status_code == 200
    assert scale.get_json()["map"]["meters_per_pixel"] == 0.5

    track_file = tmp_path / "tracking_scale.json"
    track_file.write_text(
        json.dumps({"video_id": vid, "job_id": 2, "width": 320, "height": 240, "tracks": [], "events": []}),
        encoding="utf-8",
    )
    with db() as conn:
        conn.execute(
            "INSERT INTO jobs (id, video_id, status, progress, tracking_path, created_at) VALUES (2, ?, 'completed', 100, ?, '2026-01-01T00:00:00+00:00')",
            (vid, str(track_file)),
        )
        conn.execute("UPDATE videos SET status = 'analysed', latest_job_id = 2 WHERE id = ?", (vid,))

    client.post(
        f"/api/sites/{site_id}/zones",
        json={"name": "Blocked West", "zone_type": "blocked_entrance", "polygon": [[0, 0], [40, 0], [40, 40], [0, 40]]},
    )
    r1 = client.post(
        f"/api/sites/{site_id}/routes",
        json={"name": "Route A", "points": [[10, 10], [210, 10]], "width": 20},
    ).get_json()["id"]
    r2 = client.post(
        f"/api/sites/{site_id}/routes",
        json={"name": "Route B", "points": [[100, 150], [300, 150]], "width": 20},
    ).get_json()["id"]

    comp = client.post("/api/routes/compare", json={"site_id": site_id, "video_id": vid, "route_ids": [r1, r2]})
    assert comp.status_code == 200, comp.get_json()
    res = comp.get_json()["results"]
    by_name = {r["route_name"]: r for r in res["routes"]}
    assert by_name["Route A"]["distance_m"] == 100.0
    assert by_name["Route A"]["blockage_count"] >= 1
    assert by_name["Route A"]["ai_recommendation"]["label"] == "Avoid"
    assert by_name["Route B"]["blockage_count"] == 0
    assert res["recommendation"]["recommended_route_name"] == "Route B"


def test_photogrammetry_reconstruct_and_stages(client):
    site_id = client.get("/api/sites").get_json()["sites"][0]["id"]
    rng = np.random.default_rng(42)
    base = np.zeros((240, 360, 3), dtype=np.uint8)
    base[:, :] = (35, 45, 55)
    for _ in range(180):
        cx = int(rng.integers(20, 340))
        cy = int(rng.integers(20, 220))
        rad = int(rng.integers(4, 14))
        color = tuple(int(c) for c in rng.integers(60, 255, size=3))
        cv2.circle(base, (cx, cy), rad, color, -1)
        cv2.rectangle(base, (max(0, cx - rad), max(0, cy - rad)), (min(359, cx + rad), min(239, cy + rad)), (255, 255, 255), 1)

    # Create shifted/perspectively warped overlapping second view for genuine SIFT + EssentialMat triangulation
    src_pts = np.float32([[0, 0], [359, 0], [359, 239], [0, 239]])
    dst_pts = np.float32([[24, 6], [355, 14], [348, 234], [18, 228]])
    M = cv2.getPerspectiveTransform(src_pts, dst_pts)
    view2 = cv2.warpPerspective(base, M, (360, 240))

    _, buf1 = cv2.imencode(".jpg", base)
    _, buf2 = cv2.imencode(".jpg", view2)

    resp = client.post(
        f"/api/sites/{site_id}/reconstruct",
        data={
            "files": [
                (io.BytesIO(buf1.tobytes()), "view1.jpg"),
                (io.BytesIO(buf2.tobytes()), "view2.jpg"),
            ]
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_json()
    body = resp.get_json()
    recon = body["reconstruction"]
    assert recon["steps"]["sfm"]["sparse_point_count"] >= 6
    assert recon["steps"]["mvs"]["dense_point_count"] >= 20
    assert recon["steps"]["mesh"]["triangle_count"] >= 1
    assert recon["steps"]["texture"]["textured"] is True

    get_recon = client.get(f"/api/sites/{site_id}/reconstruction")
    assert get_recon.status_code == 200
    assert get_recon.get_json()["reconstruction"]["views_used"] == 2

    tex = client.get(f"/api/sites/{site_id}/reconstruction/texture")
    assert tex.status_code == 200
    assert tex.mimetype == "image/jpeg"

    obj = client.get(f"/api/sites/{site_id}/model")
    assert obj.status_code == 200
    assert b"SITEFIRST Photogrammetry" in obj.data


def test_ai_survey_truck_and_free_path_guidance(client, tmp_path):
    import json
    from PIL import Image
    from database import db

    site_id = client.post("/api/sites", json={"name": "Truck Yard"}).get_json()["id"]
    vid = client.post(
        "/api/videos",
        data={"site_id": site_id, "file": (io.BytesIO(_video_bytes()), "site_trucks.avi")},
        content_type="multipart/form-data",
    ).get_json()["id"]

    buf = io.BytesIO()
    Image.new("RGB", (400, 300), (40, 60, 80)).save(buf, format="PNG")
    buf.seek(0)
    client.post(f"/api/sites/{site_id}/map", data={"file": (buf, "aerial.png")}, content_type="multipart/form-data")
    client.put(f"/api/sites/{site_id}/map/scale", json={"meters_per_pixel": 0.5})

    track_file = tmp_path / "tracking_ai_survey.json"
    track_file.write_text(
        json.dumps(
            {
                "video_id": vid,
                "job_id": 99,
                "width": 400,
                "height": 300,
                "tracks": [
                    {
                        "track_id": 7,
                        "class_name": "truck",
                        "first_timestamp": 0.0,
                        "last_timestamp": 4.0,
                        "points": [
                            {"t": 0.0, "frame": 0, "cx": 50, "cy": 250},
                            {"t": 4.0, "frame": 40, "cx": 350, "cy": 250},
                        ],
                    }
                ],
                "events": [],
            }
        ),
        encoding="utf-8",
    )
    with db() as conn:
        conn.execute(
            "INSERT INTO jobs (id, video_id, status, progress, tracking_path, created_at) VALUES (99, ?, 'completed', 100, ?, '2026-01-01T00:00:00+00:00')",
            (vid, str(track_file)),
        )
        conn.execute("UPDATE videos SET status = 'analysed', latest_job_id = 99 WHERE id = ?", (vid,))

    client.post(
        f"/api/sites/{site_id}/zones",
        json={"name": "Walkway", "zone_type": "pedestrian_only", "polygon": [[0, 0], [100, 0], [100, 80], [0, 80]]},
    )
    client.post(
        f"/api/sites/{site_id}/routes",
        json={"name": "Ped Path", "entrance": "North Gate", "destination": "Office", "points": [[20, 40], [90, 40]], "width": 20},
    )
    client.post(
        f"/api/sites/{site_id}/routes",
        json={"name": "Haul Road", "entrance": "East Gate", "destination": "Bay 1", "points": [[120, 150], [320, 150]], "width": 20},
    )

    resp = client.get(f"/api/sites/{site_id}/ai-survey?video_id={vid}")
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()
    assert data["truck_guidance"]["recommended_route"]["route_name"] == "Haul Road"
    assert any(r["route_name"] == "Ped Path" for r in data["truck_guidance"]["avoid_routes"])
    assert len(data["truck_guidance"]["observed_vehicles"]) == 1
    assert data["truck_guidance"]["observed_vehicles"][0]["class_name"] == "truck"
    assert len(data["free_paths"]) >= 1
    assert data["truck_guidance"]["suggested_path"]["source"] == "evaluated_route"
    assert len(data["truck_guidance"]["suggested_path"]["points"]) >= 2
    assert len(data["truck_guidance"]["suggested_path"]["instructions"]) >= 3


def test_ai_survey_synthesizes_truck_route_without_drawn_routes(client):
    from PIL import Image

    site_id = client.post("/api/sites", json={"name": "Auto Path Yard"}).get_json()["id"]
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), (40, 60, 80)).save(buf, format="PNG")
    buf.seek(0)
    client.post(f"/api/sites/{site_id}/map", data={"file": (buf, "aerial.png")}, content_type="multipart/form-data")
    client.put(f"/api/sites/{site_id}/map/scale", json={"meters_per_pixel": 0.5})
    client.post(f"/api/sites/{site_id}/pins", json={"label": "South Gate", "pin_type": "entrance", "x": 40, "y": 240})
    client.post(f"/api/sites/{site_id}/pins", json={"label": "Loading Bay", "pin_type": "loading", "x": 350, "y": 80})
    client.post(
        f"/api/sites/{site_id}/zones",
        json={"name": "Central Pit", "zone_type": "restricted", "polygon": [[140, 80], [260, 80], [260, 220], [140, 220]]},
    )

    resp = client.get(f"/api/sites/{site_id}/ai-survey")
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    path = body["truck_guidance"]["suggested_path"]
    assert path is not None
    assert path["source"] == "ai_grid_pathfinder"
    assert path["start"]["label"] == "South Gate"
    assert path["end"]["label"] == "Loading Bay"
    assert len(path["points"]) >= 2
    assert path["distance_m"] is not None
    assert len(path["instructions"]) >= 3
    assert len(body["ai_truck_routes"]) >= 2
    assert len(body["ai_people_routes"]) >= 2

    # Save a surveyor-drawn route, verify automatic re-comparison verdict & human approval
    drawn = client.post(
        f"/api/sites/{site_id}/routes",
        json={
            "name": "Surveyor Clear Path",
            "route_type": "truck",
            "source": "surveyor",
            "entrance": "South Gate",
            "destination": "Loading Bay",
            "points": [[40, 240], [350, 240], [350, 80]],
            "width": 24,
        },
    )
    assert drawn.status_code == 201
    drawn_id = drawn.get_json()["id"]

    recomp = client.get(f"/api/sites/{site_id}/ai-survey").get_json()
    match = next(r for r in recomp["routes"] if r["route_id"] == drawn_id)
    assert match["route_type"] == "truck"
    assert match["source"] == "surveyor"
    assert match["ai_verdict"]["verdict"] == "correct"

    approved = client.post(
        f"/api/routes/{drawn_id}/approve",
        json={"approval_status": "approved", "approved_by": "Alex", "approval_notes": "Checked on site"},
    )
    assert approved.status_code == 200
    assert approved.get_json()["approval_status"] == "approved"
    assert approved.get_json()["approved_by"] == "Alex"


def test_orthomosaic_stitch_and_odm_import(client):
    from PIL import Image

    site_id = client.post("/api/sites", json={"name": "Ortho ODM Yard"}).get_json()["id"]
    rng = np.random.default_rng(7)
    wide = np.zeros((240, 420, 3), dtype=np.uint8)
    wide[:, :] = (40, 55, 45)
    for _ in range(220):
        cx = int(rng.integers(10, 410))
        cy = int(rng.integers(10, 230))
        rad = int(rng.integers(4, 12))
        color = tuple(int(c) for c in rng.integers(70, 255, size=3))
        cv2.circle(wide, (cx, cy), rad, color, -1)
        cv2.rectangle(wide, (cx - 2, cy - 2), (cx + 2, cy + 2), (255, 255, 255), 1)

    crop1 = wide[:, :300]
    crop2 = wide[:, 110:]
    _, b1 = cv2.imencode(".jpg", crop1)
    _, b2 = cv2.imencode(".jpg", crop2)

    stitched = client.post(
        f"/api/sites/{site_id}/orthomosaic",
        data={
            "files": [
                (io.BytesIO(b1.tobytes()), "tile1.jpg"),
                (io.BytesIO(b2.tobytes()), "tile2.jpg"),
            ]
        },
        content_type="multipart/form-data",
    )
    assert stitched.status_code == 201, stitched.get_json()
    ortho = stitched.get_json()["orthomosaic"]
    assert ortho["width"] >= 300
    assert ortho["views_stitched"] == 2

    img_res = client.get(f"/api/sites/{site_id}/orthomosaic/image")
    assert img_res.status_code == 200
    assert img_res.mimetype == "image/jpeg"

    applied = client.post(f"/api/sites/{site_id}/orthomosaic/apply-to-map", json={})
    assert applied.status_code == 200
    assert applied.get_json()["map"]["image_url"] is not None

    # Test OpenDroneMap import (mesh + TIFF orthophoto)
    tiff_buf = io.BytesIO()
    Image.new("RGB", (320, 240), (90, 120, 80)).save(tiff_buf, format="TIFF")
    tiff_buf.seek(0)
    obj_bytes = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
    odm = client.post(
        f"/api/sites/{site_id}/odm-import",
        data={
            "mesh": (io.BytesIO(obj_bytes), "odm_textured_model.obj"),
            "orthophoto": (tiff_buf, "odm_orthophoto.tif"),
        },
        content_type="multipart/form-data",
    )
    assert odm.status_code == 201, odm.get_json()
    assert odm.get_json()["map"]["model_name"] == "odm_textured_model.obj"
    assert odm.get_json()["orthomosaic"]["method"] == "opendronemap_orthophoto"
