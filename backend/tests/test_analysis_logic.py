from services.geometry import corridor_crossings, point_in_polygon, zone_intervals
from services.object_tracker import TrackRecorder
from services.route_analyzer import compare_routes, evaluate_zones, identity
from services.report_generator import build_inspection_pdf


def test_tracking_id_persists_across_frames():
    recorder = TrackRecorder()
    box = {"track_id": 7, "class_id": 2, "class_name": "car", "confidence": 0.8, "x1": 0, "y1": 0, "x2": 10, "y2": 10}
    recorder.add_frame(0, 0.0, [box])
    moved = {**box, "x1": 12, "y1": 0, "x2": 22, "y2": 10}
    recorder.add_frame(2, 0.2, [moved])
    tracks = recorder.finish()
    assert len(tracks) == 1
    assert tracks[0]["track_id"] == 7
    assert tracks[0]["point_count"] == 2
    assert tracks[0]["first_timestamp"] == 0.0
    assert tracks[0]["last_timestamp"] == 0.2
    types = [event["event_type"] for event in recorder.events]
    assert "track_entry" in types
    assert "track_exit" in types


def test_route_crossing_and_zone_entry_use_geometry():
    tracks = [
        {
            "track_id": 1,
            "class_name": "truck",
            "points": [
                {"t": 18.0, "frame": 0, "cx": 0, "cy": 10, "x1": 0, "y1": 0, "x2": 4, "y2": 4},
                {"t": 19.0, "frame": 10, "cx": 40, "cy": 10, "x1": 36, "y1": 6, "x2": 44, "y2": 14},
            ],
        },
        {
            "track_id": 4,
            "class_name": "person",
            "points": [
                {"t": 0.0, "frame": 0, "cx": 5, "cy": 5},
                {"t": 2.0, "frame": 20, "cx": 5, "cy": 5},
            ],
        },
    ]
    routes = [
        {"id": 1, "name": "Route A", "width": 4, "points": [[20, 0], [20, 30]]},
        {"id": 2, "name": "Route B", "width": 8, "points": [[0, 5], [15, 5]]},
        {"id": 3, "name": "Route C", "width": 8, "points": [[50, 50], [80, 50]]},
    ]
    zones = [{"id": 9, "name": "Pit", "zone_type": "restricted", "polygon": [[0, 0], [10, 0], [10, 10], [0, 10]]}]
    pins = [{"id": 1, "label": "Gate 2", "pin_type": "entrance", "x": 22, "y": 12}]
    compared = compare_routes(tracks, routes, zones, identity, [], pins=pins)
    route_a = compared["routes"][0]
    route_b = compared["routes"][1]
    assert route_a["observed_vehicle_crossings"] >= 1
    assert "Truck #1 crossed Route A near Gate 2 at 00:18" in route_a["crossings"][0]["explanation"]
    assert route_a["crossings"][0]["segment_p1"] == [20.0, 0.0]
    assert route_b["restricted_zones_intersected"] == 1
    assert compared["recommendation"]["recommended_route_name"] == "Route C"
    events = evaluate_zones(tracks, zones, identity)
    assert any(event["track_id"] == 4 and event["event_type"] == "zone_restricted" for event in events)
    assert point_in_polygon(5, 5, zones[0]["polygon"])
    hits = corridor_crossings([[20, 0], [20, 30]], tracks[0]["points"], 2)
    assert hits
    intervals = zone_intervals(tracks[1]["points"], zones[0]["polygon"])
    assert intervals[0]["duration_sec"] == 2.0


def test_pdf_contains_sitefirst_header():
    payload = build_inspection_pdf(
        {
            "inspection": {"name": "Gate check", "status": "draft", "work_area": "West", "job_description": "Look"},
            "site": {"name": "Yard", "location": "Dock"},
            "video": None,
            "summary": {"truck": 1},
            "tracks": [],
            "hazards": [],
            "comparison": None,
            "checks": [],
            "decision": None,
            "actions": [],
            "route_name": None,
            "preview_path": None,
            "generated_at": "2026-01-01T00:00:00+00:00",
        }
    )
    assert payload.startswith(b"%PDF")


def test_route_distance_blockage_and_ai_suggestion():
    tracks = [
        {
            "track_id": 10,
            "class_name": "truck",
            "points": [
                {"t": 1.0, "frame": 1, "cx": 50, "cy": 10},
                {"t": 5.0, "frame": 41, "cx": 50, "cy": 90},
            ],
        }
    ]
    routes = [
        {"id": 1, "name": "Route A", "entrance": "Gate 1", "destination": "Bay 1", "width": 20, "points": [[0, 50], [100, 50]]},
        {"id": 2, "name": "Route B", "entrance": "Gate 2", "destination": "Bay 1", "width": 20, "points": [[0, 120], [120, 120]]},
    ]
    zones = [
        {"id": 1, "name": "Blocked Gate 1", "zone_type": "blocked_entrance", "polygon": [[0, 40], [20, 40], [20, 60], [0, 60]]},
    ]
    compared = compare_routes(tracks, routes, zones, identity, [], meters_per_pixel=1.5)
    by_name = {r["route_name"]: r for r in compared["routes"]}
    assert by_name["Route A"]["distance_m"] == 150.0
    assert by_name["Route A"]["distance_display"] == "150 m"
    assert by_name["Route A"]["blockage_count"] >= 1
    assert by_name["Route A"]["is_blocked"] is True
    assert by_name["Route A"]["ai_recommendation"]["label"] == "Avoid"

    assert by_name["Route B"]["distance_m"] == 180.0
    assert by_name["Route B"]["blockage_count"] == 0
    assert by_name["Route B"]["blockage_status"] == "Clear"
    assert compared["recommendation"]["recommended_route_name"] == "Route B"
    assert compared["recommendation"]["distance_display"] == "180 m"
    assert compared["recommendation"]["blockage_status"] == "Clear"
