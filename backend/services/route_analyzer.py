"""Compare walking routes and restricted zones with observed tracking trajectories.

All coordinates are transformed into the site map's pixel space before geometry
runs. If the aerial image has no homography, callers must refuse the comparison
instead of pretending video pixels are world coordinates.
"""

from __future__ import annotations

import math
from typing import Callable

import numpy as np

from config import PERSON_CLASSES, PERSON_ZONE_TRIGGERS, VEHICLE_CLASSES, VEHICLE_ZONE_TRIGGERS
from services.geometry import (
    corridor_crossings,
    point_in_polygon,
    point_to_polyline_distance,
    polyline_hits_polygon,
    zone_intervals,
)


def _format_mmss(seconds: float | None) -> str:
    if seconds is None:
        return "00:00"
    total = max(0, int(round(float(seconds))))
    return f"{total // 60:02d}:{total % 60:02d}"


def _nearest_landmark(x: float, y: float, pins: list[dict] | None, zones: list[dict] | None, max_dist: float = 200.0) -> str | None:
    best_name = None
    best_dist = max_dist
    for pin in pins or []:
        if pin.get("x") is None or pin.get("y") is None or not pin.get("label"):
            continue
        d = math.hypot(float(pin["x"]) - x, float(pin["y"]) - y)
        if d <= best_dist:
            best_dist = d
            best_name = pin["label"]
    if best_name:
        return best_name
    for zone in zones or []:
        poly = zone.get("polygon") or []
        if not poly or not zone.get("name"):
            continue
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        d = math.hypot(cx - x, cy - y)
        if d <= best_dist:
            best_dist = d
            best_name = zone["name"]
    return best_name

Transform = Callable[[float, float], tuple[float, float]]


def identity(x: float, y: float) -> tuple[float, float]:
    return float(x), float(y)


def homography_transform(matrix: list) -> Transform:
    import cv2

    h = np.array(matrix, dtype=np.float64)
    if h.shape != (3, 3):
        raise ValueError("Homography must be a 3x3 matrix.")

    def _apply(x: float, y: float) -> tuple[float, float]:
        pts = np.array([[[x, y]]], dtype=np.float64)
        out = cv2.perspectiveTransform(pts, h)
        return float(out[0, 0, 0]), float(out[0, 0, 1])

    return _apply


def compute_homography(pairs: list[dict]) -> list[list[float]]:
    import cv2

    if len(pairs) < 4:
        raise ValueError("At least four video-to-map point pairs are required.")
    src = np.array([[p["vx"], p["vy"]] for p in pairs], dtype=np.float64)
    dst = np.array([[p["mx"], p["my"]] for p in pairs], dtype=np.float64)
    matrix, _status = cv2.findHomography(src, dst, method=0)
    if matrix is None:
        raise ValueError("Could not compute a homography from the supplied points.")
    return matrix.tolist()


def transform_tracks(tracks: list[dict], transform: Transform) -> list[dict]:
    output = []
    for track in tracks:
        points = []
        for p in track.get("points") or []:
            x, y = transform(p["cx"], p["cy"])
            points.append({**p, "cx": x, "cy": y})
        output.append({**track, "points": points})
    return output


def evaluate_zones(tracks: list[dict], zones: list[dict], transform: Transform) -> list[dict]:
    mapped = transform_tracks(tracks, transform)
    events = []
    for track in mapped:
        triggers = PERSON_ZONE_TRIGGERS if track["class_name"] in PERSON_CLASSES else None
        if track["class_name"] in VEHICLE_CLASSES:
            triggers = VEHICLE_ZONE_TRIGGERS
        if not triggers:
            continue
        for zone in zones:
            if zone["zone_type"] not in triggers:
                continue
            polygon = zone["polygon"]
            for interval in zone_intervals(track["points"], polygon):
                events.append(
                    {
                        "event_type": f"zone_{zone['zone_type']}",
                        "track_id": track["track_id"],
                        "class_name": track["class_name"],
                        "timestamp": interval["start"],
                        "end_timestamp": interval["end"],
                        "x": interval["x"],
                        "y": interval["y"],
                        "zone_id": zone["id"],
                        "zone_name": zone["name"],
                        "zone_type": zone["zone_type"],
                        "duration_sec": round(interval["duration_sec"], 2),
                        "details": {
                            "requires_review": True,
                            "label": (
                                f"{track['class_name']} track {track['track_id']} entered "
                                f"{zone['zone_type'].replace('_', ' ')} zone '{zone['name']}'. "
                                "Confirm on site before treating this as a hazard."
                            ),
                        },
                    }
                )
    return events


def _warning_overlap_seconds(track_points: list[dict], route: list, width: float, warning_zones: list[dict]) -> float:
    if not warning_zones or len(track_points) < 2:
        return 0.0
    total = 0.0
    half = max(width / 2, 0)
    for i in range(len(track_points) - 1):
        a = track_points[i]
        b = track_points[i + 1]
        dt = max(0.0, (b.get("t") or 0) - (a.get("t") or 0))
        if dt <= 0:
            continue
        if point_to_polyline_distance((a["cx"], a["cy"]), route) > half:
            continue
        inside = any(point_in_polygon(a["cx"], a["cy"], zone["polygon"]) for zone in warning_zones)
        if inside:
            total += dt
    return total


def compare_routes(
    tracks: list[dict],
    routes: list[dict],
    zones: list[dict],
    transform: Transform,
    proximity_events: list[dict] | None = None,
    pins: list[dict] | None = None,
) -> dict:
    mapped = transform_tracks(tracks, transform)
    vehicles = [t for t in mapped if t.get("class_name") in VEHICLE_CLASSES]
    people = [t for t in mapped if t.get("class_name") in PERSON_CLASSES]
    warning_zones = [z for z in zones if z["zone_type"] in {"warning", "machinery"}]
    restricted = [z for z in zones if z["zone_type"] == "restricted"]
    verify_zones = [z for z in zones if z["zone_type"] in {"excavation", "blocked_entrance", "restricted", "machinery"}]
    results = []

    transformed_proximity = []
    for event in proximity_events or []:
        if event.get("x") is None or event.get("y") is None:
            continue
        x, y = transform(event["x"], event["y"])
        transformed_proximity.append({**event, "x": x, "y": y})

    for route in routes:
        points = [(float(p[0]), float(p[1])) for p in route.get("points") or []]
        width = float(route.get("width") or 24)
        crossings = []
        tracks_crossed = set()
        for vehicle in vehicles:
            hits = corridor_crossings(points, vehicle["points"], width / 2)
            if hits:
                tracks_crossed.add(vehicle["track_id"])
            for hit in hits:
                near = _nearest_landmark(hit["x"], hit["y"], pins, zones)
                near_txt = f" near {near}" if near else ""
                cls_label = str(vehicle["class_name"]).replace("_", " ").capitalize()
                stamp = _format_mmss(hit.get("timestamp"))
                explanation = f"{cls_label} #{vehicle['track_id']} crossed {route['name']}{near_txt} at {stamp}."
                crossings.append(
                    {
                        **hit,
                        "track_id": vehicle["track_id"],
                        "class_name": vehicle["class_name"],
                        "route_id": route["id"],
                        "route_name": route["name"],
                        "near": near,
                        "explanation": explanation,
                    }
                )
        pedestrian = []
        for event in transformed_proximity:
            if point_to_polyline_distance((event["x"], event["y"]), points) <= width / 2:
                near = _nearest_landmark(event["x"], event["y"], pins, zones)
                near_txt = f" near {near}" if near else ""
                stamp = _format_mmss(event.get("timestamp"))
                pedestrian.append(
                    {
                        "track_id": event.get("track_id"),
                        "other_track_id": event.get("other_track_id"),
                        "timestamp": event.get("timestamp"),
                        "x": event["x"],
                        "y": event["y"],
                        "route_id": route["id"],
                        "near": near,
                        "explanation": f"Pedestrian #{event.get('track_id')} and vehicle #{event.get('other_track_id')} came into proximity along {route['name']}{near_txt} at {stamp}.",
                    }
                )
        warning_seconds = 0.0
        for vehicle in vehicles:
            warning_seconds += _warning_overlap_seconds(vehicle["points"], points, width, warning_zones)
        zone_hits = []
        for zone in restricted:
            if polyline_hits_polygon(points, zone["polygon"]):
                zone_hits.append({"id": zone["id"], "name": zone["name"], "zone_type": zone["zone_type"]})
        sections = []
        for zone in verify_zones:
            if polyline_hits_polygon(points, zone["polygon"]):
                sections.append(
                    {
                        "reason": f"Route intersects {zone['zone_type'].replace('_', ' ')} zone '{zone['name']}'.",
                        "zone_id": zone["id"],
                        "requires_ground_verification": zone["zone_type"] in {"excavation", "blocked_entrance"},
                    }
                )
        if crossings:
            sections.append(
                {
                    "reason": "Observed vehicle trajectories cross this walking route. Review the video timestamps.",
                    "requires_ground_verification": True,
                }
            )
        route_length = sum(
            math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
            for i in range(len(points) - 1)
        )
        results.append(
            {
                "route_id": route["id"],
                "route_name": route["name"],
                "entrance": route.get("entrance") or "",
                "destination": route.get("destination") or "",
                "width_px": width,
                "route_length_px": round(route_length, 1),
                "observed_vehicle_crossings": len(crossings),
                "vehicle_tracks_crossed": len(tracks_crossed),
                "potential_pedestrian_conflicts": len(pedestrian),
                "warning_area_overlap_seconds": round(warning_seconds, 2),
                "restricted_zones_intersected": len(zone_hits),
                "restricted_zones": zone_hits,
                "sections_requiring_verification": sections,
                "crossings": crossings,
                "pedestrian_conflicts": pedestrian,
                "units": {
                    "distance": "map_pixels",
                    "time": "seconds_from_video_timestamps",
                    "note": (
                        "Crossing counts and overlap times come from stored tracking data and the "
                        "drawn route. Pixel distances are not metres unless a metres-per-pixel scale is set."
                    ),
                },
            }
        )

    def _score_key(item: dict):
        return (
            item["restricted_zones_intersected"],
            item["observed_vehicle_crossings"],
            item["potential_pedestrian_conflicts"],
            item["warning_area_overlap_seconds"],
            len(item["sections_requiring_verification"]),
            item["route_length_px"],
        )

    ranked = sorted(results, key=_score_key)
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx

    recommendation = None
    if ranked:
        best = ranked[0]
        reasons = [
            f"{best['observed_vehicle_crossings']} observed vehicle crossing(s)",
            f"{best['potential_pedestrian_conflicts']} potential pedestrian conflict(s)",
            f"{best['warning_area_overlap_seconds']}s warning-area overlap",
            f"{best['restricted_zones_intersected']} restricted zone intersection(s)",
        ]
        if len(ranked) > 1:
            others = ranked[1:]
            worst = others[-1]
            diff_cross = worst["observed_vehicle_crossings"] - best["observed_vehicle_crossings"]
            diff_rest = worst["restricted_zones_intersected"] - best["restricted_zones_intersected"]
            if diff_rest > 0:
                reasons.append(f"Avoids {diff_rest} restricted zone intersection(s) compared with {worst['route_name']}")
            elif diff_cross > 0:
                reasons.append(f"{diff_cross} fewer vehicle crossing(s) than {worst['route_name']}")
            elif worst["warning_area_overlap_seconds"] > best["warning_area_overlap_seconds"]:
                delta = round(worst["warning_area_overlap_seconds"] - best["warning_area_overlap_seconds"], 2)
                reasons.append(f"{delta}s less warning-area overlap than {worst['route_name']}")
            elif _score_key(best)[:5] == _score_key(ranked[1])[:5]:
                reasons.append(f"Tied on safety metrics with {ranked[1]['route_name']}; shorter path ({best['route_length_px']} px)")

        path_txt = f" ({best['entrance'] or '?'} -> {best['destination'] or '?'})" if (best["entrance"] or best["destination"]) else ""
        if best["sections_requiring_verification"]:
            status_note = "Note: this route still has sections requiring ground verification before entry."
        else:
            status_note = "Lowest observed conflict exposure among compared routes."
        recommendation = {
            "recommended_route_id": best["route_id"],
            "recommended_route_name": best["route_name"],
            "entrance": best["entrance"],
            "destination": best["destination"],
            "summary": f"Suggested best route to move: {best['route_name']}{path_txt}. {status_note}",
            "reasons": reasons,
            "requires_verification": bool(best["sections_requiring_verification"]),
            "note": "Suggestion is based on stored video tracking and map geometry. Supervisor verification is still required before site entry.",
        }

    return {
        "coordinate_system": "site_map_pixels",
        "routes": results,
        "recommendation": recommendation,
        "vehicle_track_count": len(vehicles),
        "person_track_count": len(people),
    }
