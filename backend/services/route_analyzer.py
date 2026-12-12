"""Compare walking routes and restricted zones with observed tracking trajectories.

All coordinates are transformed into the site map's pixel space before geometry
runs. If the aerial image has no homography, callers must refuse the comparison
instead of pretending video pixels are world coordinates.
"""

from __future__ import annotations

import heapq
import math
from typing import Callable

import numpy as np

from config import PERSON_CLASSES, PERSON_ZONE_TRIGGERS, VEHICLE_CLASSES, VEHICLE_ZONE_TRIGGERS
from services.geometry import (
    corridor_crossings,
    hausdorff,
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


def _route_near_polygon(points: list[tuple[float, float]], polygon: list, buffer_px: float) -> bool:
    if not points or len(polygon) < 3:
        return False
    if polyline_hits_polygon(points, polygon):
        return True
    poly_closed = [(float(p[0]), float(p[1])) for p in polygon] + [(float(polygon[0][0]), float(polygon[0][1]))]
    for pt in points:
        if point_to_polyline_distance(pt, poly_closed) <= buffer_px:
            return True
    for vx, vy in polygon:
        if point_to_polyline_distance((float(vx), float(vy)), points) <= buffer_px:
            return True
    return False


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


def _route_ai_recommendation(item: dict) -> dict:
    """Return a rule-based AI suggestion label and explanation for one route."""
    blocked = item["blockage_count"] > 0
    restricted = item["restricted_zones_intersected"] > 0
    high_crossings = item["observed_vehicle_crossings"] >= 3
    high_overlap = item["warning_area_overlap_seconds"] >= 10.0

    reasons = [f"Distance: {item['distance_display']}", f"Blockage: {item['blockage_status']}"]
    if item["observed_vehicle_crossings"]:
        reasons.append(f"{item['observed_vehicle_crossings']} vehicle crossing(s)")
    if item["warning_area_overlap_seconds"]:
        reasons.append(f"{item['warning_area_overlap_seconds']}s machinery/warning overlap")
    if item["restricted_zones_intersected"]:
        reasons.append(f"{item['restricted_zones_intersected']} restricted-zone intersection(s)")
    if item["unverified_portions"]:
        reasons.append(f"{item['unverified_portions']} unverified portion(s)")

    if blocked or restricted or high_crossings or high_overlap:
        return {
            "status": "avoid",
            "label": "Avoid",
            "reason": "; ".join(reasons) + ".",
        }
    if (
        item["unverified_portions"] > 0
        or item["observed_vehicle_crossings"] > 0
        or item["potential_pedestrian_conflicts"] > 0
        or item["warning_area_overlap_seconds"] > 0
    ):
        return {
            "status": "verify_before_approval",
            "label": "Verify before approval",
            "reason": "; ".join(reasons) + ".",
        }
    return {
        "status": "recommended",
        "label": "Preferred — verify on site",
        "reason": "; ".join(reasons) + ". No tracked conflicts or blockages observed.",
    }


def compare_routes(
    tracks: list[dict],
    routes: list[dict],
    zones: list[dict],
    transform: Transform,
    proximity_events: list[dict] | None = None,
    pins: list[dict] | None = None,
    meters_per_pixel: float | None = None,
    survey_changes: list[dict] | None = None,
) -> dict:
    mapped = transform_tracks(tracks, transform)
    vehicles = [t for t in mapped if t.get("class_name") in VEHICLE_CLASSES]
    people = [t for t in mapped if t.get("class_name") in PERSON_CLASSES]
    warning_zones = [z for z in zones if z["zone_type"] in {"warning", "machinery"}]
    restricted = [z for z in zones if z["zone_type"] == "restricted"]
    blocked_zones = [z for z in zones if z["zone_type"] == "blocked_entrance"]
    verify_zones = [z for z in zones if z["zone_type"] in {"excavation", "blocked_entrance", "restricted", "machinery"}]
    open_changes = [c for c in (survey_changes or []) if c.get("status") in {"open", "reopened_review"}]
    mpp = float(meters_per_pixel) if meters_per_pixel not in (None, "") and float(meters_per_pixel) > 0 else None

    # Precompute blocked entrance/exit pin labels so route endpoints can be flagged.
    blocked_pin_reasons: dict[str, list[str]] = {}
    for pin in pins or []:
        if pin.get("pin_type") not in {"entrance", "exit"} or pin.get("x") is None or pin.get("y") is None:
            continue
        px, py = float(pin["x"]), float(pin["y"])
        label = (pin.get("label") or "").strip()
        if not label:
            continue
        pin_reasons = []
        for bz in blocked_zones:
            poly = bz["polygon"]
            poly_closed = [(float(p[0]), float(p[1])) for p in poly] + [(float(poly[0][0]), float(poly[0][1]))]
            if point_in_polygon(px, py, poly) or point_to_polyline_distance((px, py), poly_closed) <= 30:
                pin_reasons.append(f"Access point '{label}' is inside/near blocked zone '{bz['name']}'")
        for chg in open_changes:
            if chg.get("change_type") in {"blocked_entrance", "new_obstruction"}:
                if math.hypot(float(chg["x"]) - px, float(chg["y"]) - py) <= 45:
                    pin_reasons.append(f"Access point '{label}' flagged by survey change: {chg['title']}")
        if pin_reasons:
            blocked_pin_reasons[label.lower()] = pin_reasons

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
        half = max(width / 2, 0.0)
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

        blockages = []
        seen_block_keys = set()
        for bz in blocked_zones:
            if _route_near_polygon(points, bz["polygon"], half):
                key = ("zone", bz["id"])
                if key not in seen_block_keys:
                    seen_block_keys.add(key)
                    cx = sum(float(p[0]) for p in bz["polygon"]) / len(bz["polygon"])
                    cy = sum(float(p[1]) for p in bz["polygon"]) / len(bz["polygon"])
                    blockages.append(
                        {
                            "kind": "blocked_zone",
                            "label": bz["name"],
                            "reason": f"Route intersects or passes blocked entrance zone '{bz['name']}'.",
                            "x": round(cx, 1),
                            "y": round(cy, 1),
                        }
                    )
        for endpoint_name in (route.get("entrance") or "", route.get("destination") or ""):
            key_name = endpoint_name.strip().lower()
            if key_name and key_name in blocked_pin_reasons:
                for reason_text in blocked_pin_reasons[key_name]:
                    key = ("pin", key_name, reason_text)
                    if key not in seen_block_keys:
                        seen_block_keys.add(key)
                        blockages.append(
                            {
                                "kind": "blocked_access_point",
                                "label": endpoint_name.strip(),
                                "reason": reason_text,
                            }
                        )
        for chg in open_changes:
            if chg.get("change_type") in {"blocked_entrance", "new_obstruction"}:
                cx, cy = float(chg["x"]), float(chg["y"])
                if chg.get("route_id") == route["id"] or point_to_polyline_distance((cx, cy), points) <= max(half, 24.0):
                    key = ("change", chg["id"])
                    if key not in seen_block_keys:
                        seen_block_keys.add(key)
                        blockages.append(
                            {
                                "kind": "survey_obstruction",
                                "label": chg["title"],
                                "reason": f"Open survey obstruction ({chg['change_type'].replace('_', ' ')}): {chg['title']}.",
                                "x": cx,
                                "y": cy,
                            }
                        )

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
        for chg in open_changes:
            if chg.get("change_type") not in {"blocked_entrance", "new_obstruction"}:
                cx, cy = float(chg["x"]), float(chg["y"])
                if chg.get("route_id") == route["id"] or point_to_polyline_distance((cx, cy), points) <= max(half, 24.0):
                    sections.append(
                        {
                            "reason": f"Survey change requires check: {chg['title']}.",
                            "requires_ground_verification": True,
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
        route_length_px = round(route_length, 1)
        distance_m = round(route_length * mpp, 1) if mpp else None
        distance_display = f"{distance_m:g} m" if distance_m is not None else f"{round(route_length)} px"
        blockage_count = len(blockages)
        blockage_status = f"Blocked ({blockage_count})" if blockage_count else "Clear"
        unverified_count = len(sections)

        item = {
            "route_id": route["id"],
            "route_name": route["name"],
            "entrance": route.get("entrance") or "",
            "destination": route.get("destination") or "",
            "width_px": width,
            "route_length_px": route_length_px,
            "distance_m": distance_m,
            "distance_display": distance_display,
            "blockage_count": blockage_count,
            "is_blocked": blockage_count > 0,
            "blockage_status": blockage_status,
            "blockages": blockages,
            "observed_vehicle_crossings": len(crossings),
            "vehicle_tracks_crossed": len(tracks_crossed),
            "potential_pedestrian_conflicts": len(pedestrian),
            "warning_area_overlap_seconds": round(warning_seconds, 2),
            "restricted_zones_intersected": len(zone_hits),
            "restricted_zones": zone_hits,
            "unverified_portions": unverified_count,
            "sections_requiring_verification": sections,
            "crossings": crossings,
            "pedestrian_conflicts": pedestrian,
            "units": {
                "distance": "metres" if distance_m is not None else "map_pixels",
                "meters_per_pixel": mpp,
                "time": "seconds_from_video_timestamps",
                "note": (
                    "Crossing counts and overlap times come from stored tracking data and the "
                    "drawn route. Pixel distances are converted to metres when a metres-per-pixel scale is set."
                ),
            },
        }
        item["ai_recommendation"] = _route_ai_recommendation(item)
        results.append(item)

    def _score_key(item: dict):
        return (
            item["blockage_count"],
            item["restricted_zones_intersected"],
            item["observed_vehicle_crossings"],
            item["potential_pedestrian_conflicts"],
            item["warning_area_overlap_seconds"],
            item["unverified_portions"],
            item["route_length_px"],
        )

    ranked = sorted(results, key=_score_key)
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx

    recommendation = None
    if ranked:
        best = ranked[0]
        reasons = [
            f"Distance: {best['distance_display']}",
            f"Blockage: {best['blockage_status']}",
            f"{best['observed_vehicle_crossings']} observed vehicle crossing(s)",
            f"{best['potential_pedestrian_conflicts']} potential pedestrian conflict(s)",
            f"{best['warning_area_overlap_seconds']}s machinery/warning overlap",
            f"{best['restricted_zones_intersected']} restricted zone intersection(s)",
            f"{best['unverified_portions']} unverified portion(s)",
        ]
        if len(ranked) > 1:
            others = ranked[1:]
            worst = others[-1]
            diff_block = worst["blockage_count"] - best["blockage_count"]
            diff_cross = worst["observed_vehicle_crossings"] - best["observed_vehicle_crossings"]
            diff_rest = worst["restricted_zones_intersected"] - best["restricted_zones_intersected"]
            if diff_block > 0:
                reasons.append(f"Avoids {diff_block} blockage(s) present on {worst['route_name']}")
            elif diff_rest > 0:
                reasons.append(f"Avoids {diff_rest} restricted zone intersection(s) compared with {worst['route_name']}")
            elif diff_cross > 0:
                reasons.append(f"{diff_cross} fewer vehicle crossing(s) than {worst['route_name']}")
            elif worst["warning_area_overlap_seconds"] > best["warning_area_overlap_seconds"]:
                delta = round(worst["warning_area_overlap_seconds"] - best["warning_area_overlap_seconds"], 2)
                reasons.append(f"{delta}s less machinery/warning overlap than {worst['route_name']}")
            elif _score_key(best)[:6] == _score_key(ranked[1])[:6]:
                reasons.append(f"Tied on safety metrics with {ranked[1]['route_name']}; shorter distance ({best['distance_display']})")

        path_txt = f" ({best['entrance'] or '?'} -> {best['destination'] or '?'})" if (best["entrance"] or best["destination"]) else ""
        if best["blockage_count"]:
            status_note = "Warning: blockage detected on this route; clear obstruction or select an alternate access point before entry."
        elif best["sections_requiring_verification"]:
            status_note = "Verify before approval: this route still has unverified portions requiring ground check."
        else:
            status_note = "Lowest observed conflict exposure and clear path among compared routes."
        recommendation = {
            "recommended_route_id": best["route_id"],
            "recommended_route_name": best["route_name"],
            "recommended_action": best["ai_recommendation"]["label"],
            "entrance": best["entrance"],
            "destination": best["destination"],
            "distance_display": best["distance_display"],
            "distance_m": best["distance_m"],
            "route_length_px": best["route_length_px"],
            "blockage_count": best["blockage_count"],
            "blockage_status": best["blockage_status"],
            "summary": f"AI Suggestion: {best['route_name']}{path_txt} ({best['distance_display']} · {best['blockage_status']}). {status_note}",
            "reasons": reasons,
            "requires_verification": bool(best["sections_requiring_verification"] or best["blockage_count"]),
            "note": "Suggestion is based on stored video tracking, map zones, and geometry. Supervisor verification is still required before site entry.",
        }

    return {
        "coordinate_system": "site_map_pixels",
        "routes": results,
        "recommendation": recommendation,
        "vehicle_track_count": len(vehicles),
        "person_track_count": len(people),
    }


def _polyline_distance(points: list[tuple[float, float]]) -> float:
    return sum(
        math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
        for i in range(len(points) - 1)
    )


def _evaluate_route_verdict(
    item: dict,
    route_type: str,
    pts: list[tuple[float, float]],
    vehicles: list[dict],
    people: list[dict],
    ped_only_zones: list[dict],
    machinery_zones: list[dict],
) -> dict:
    """Assess whether a drawn/candidate route is correct or needs changes."""
    reasons = []
    if item["blockage_count"] > 0:
        reasons.append(f"Blocked ({item['blockage_count']}): {'; '.join(b['reason'] for b in item['blockages'][:2])}")
    if item["restricted_zones_intersected"] > 0:
        reasons.append(f"Intersects {item['restricted_zones_intersected']} restricted zone(s)")

    if route_type == "truck":
        ped_hits = [z["name"] for z in ped_only_zones if polyline_hits_polygon(pts, z["polygon"])]
        if ped_hits:
            reasons.append(f"Crosses pedestrian-only zone(s): {', '.join(ped_hits)}")
        near_people = sum(
            1
            for p in people
            if any(point_to_polyline_distance((pt["cx"], pt["cy"]), pts) <= max(item["width_px"] / 2, 24.0) for pt in (p.get("points") or []))
        )
        if near_people:
            reasons.append(f"Passes close to {near_people} detected person/people")
        if item["blockage_count"] > 0 or item["restricted_zones_intersected"] > 0 or ped_hits:
            return {
                "verdict": "incorrect",
                "label": "Incorrect Route — Avoid",
                "reason": "; ".join(reasons) + ".",
            }
        if near_people > 0 or item["unverified_portions"] > 0:
            if not reasons:
                reasons.append(f"{item['unverified_portions']} unverified portion(s)")
            return {
                "verdict": "verify",
                "label": "Verify Before Approval",
                "reason": "; ".join(reasons) + f" (Distance: {item['distance_display']}).",
            }
        return {
            "verdict": "correct",
            "label": "Correct Route — Safe to Approve",
            "reason": f"Clear truck corridor ({item['distance_display']}), 0 blockages, 0 restricted zones, 0 pedestrian conflicts.",
        }

    # Pedestrian / people route verdict
    mach_hits = [z["name"] for z in machinery_zones if polyline_hits_polygon(pts, z["polygon"])]
    if mach_hits:
        reasons.append(f"Enters machinery zone(s): {', '.join(mach_hits)}")
    if item["observed_vehicle_crossings"] > 0:
        reasons.append(f"{item['observed_vehicle_crossings']} vehicle crossing(s)")
    near_vehicles = sum(
        1
        for v in vehicles
        if any(point_to_polyline_distance((pt["cx"], pt["cy"]), pts) <= max(item["width_px"] / 2, 24.0) for pt in (v.get("points") or []))
    )
    if near_vehicles and item["observed_vehicle_crossings"] == 0:
        reasons.append(f"Passes near {near_vehicles} standing/tracked vehicle(s)")

    if item["blockage_count"] > 0 or item["restricted_zones_intersected"] > 0 or item["observed_vehicle_crossings"] >= 3 or mach_hits:
        return {
            "verdict": "incorrect",
            "label": "Incorrect Route — Avoid",
            "reason": "; ".join(reasons) + ".",
        }
    if item["observed_vehicle_crossings"] > 0 or item["potential_pedestrian_conflicts"] > 0 or near_vehicles > 0 or item["unverified_portions"] > 0:
        if not reasons:
            reasons.append(f"{item['unverified_portions']} unverified portion(s)")
        return {
            "verdict": "verify",
            "label": "Verify Before Approval",
            "reason": "; ".join(reasons) + f" (Distance: {item['distance_display']}).",
        }
    return {
        "verdict": "correct",
        "label": "Correct Route — Safe to Approve",
        "reason": f"Free walkway ({item['distance_display']}), 0 blockages, 0 vehicle crossings, clear of trucks.",
    }


def _run_astar_corridor(
    cols: int,
    rows: int,
    cw: float,
    ch: float,
    start_xy: tuple[float, float],
    end_xy: tuple[float, float],
    base_cost: list[list[float]],
    repel_cells: set[tuple[int, int]],
) -> tuple[list[list[float]], list[tuple[int, int]]]:
    def to_cell(x: float, y: float) -> tuple[int, int]:
        return (min(cols - 1, max(0, int(x / cw))), min(rows - 1, max(0, int(y / ch))))

    def to_point(c: int, r: int) -> list[float]:
        return [round((c + 0.5) * cw, 1), round((r + 0.5) * ch, 1)]

    sc = to_cell(*start_xy)
    ec = to_cell(*end_xy)
    pq: list[tuple[float, float, tuple[int, int]]] = [(0.0, 0.0, sc)]
    came_from: dict[tuple[int, int], tuple[int, int] | None] = {sc: None}
    best_g: dict[tuple[int, int], float] = {sc: 0.0}
    dirs = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]

    while pq:
        _, g_cur, cur = heapq.heappop(pq)
        if cur == ec:
            break
        if g_cur > best_g.get(cur, math.inf):
            continue
        cx_i, cy_i = cur
        for dx, dy in dirs:
            nx, ny = cx_i + dx, cy_i + dy
            if not (0 <= nx < cols and 0 <= ny < rows):
                continue
            step_len = math.hypot(dx, dy)
            cell_c = base_cost[ny][nx]
            if (nx, ny) == sc or (nx, ny) == ec:
                cell_c = min(cell_c, 1.0)
            elif (nx, ny) in repel_cells and cell_c < 900.0:
                cell_c += 18.0
            ng = g_cur + step_len * cell_c
            nxt = (nx, ny)
            if ng < best_g.get(nxt, math.inf):
                best_g[nxt] = ng
                h_est = math.hypot(ec[0] - nx, ec[1] - ny)
                heapq.heappush(pq, (ng + h_est, ng, nxt))
                came_from[nxt] = cur

    cell_path: list[tuple[int, int]] = []
    cur: tuple[int, int] | None = ec if ec in came_from else sc
    while cur is not None:
        cell_path.append(cur)
        cur = came_from.get(cur)
    cell_path.reverse()

    raw_pts: list[list[float]] = [[round(start_xy[0], 1), round(start_xy[1], 1)]]
    for c_i, r_i in cell_path[1:-1]:
        raw_pts.append(to_point(c_i, r_i))
    raw_pts.append([round(end_xy[0], 1), round(end_xy[1], 1)])

    simplified: list[list[float]] = [raw_pts[0]]
    for pt in raw_pts[1:-1]:
        prev = simplified[-1]
        if math.hypot(pt[0] - prev[0], pt[1] - prev[1]) >= max(cw, ch) * 0.7:
            simplified.append(pt)
    if len(simplified) == 1 or math.hypot(raw_pts[-1][0] - simplified[-1][0], raw_pts[-1][1] - simplified[-1][1]) > 4.0:
        simplified.append(raw_pts[-1])
    return simplified, cell_path


def _synthesize_multi_routes(
    route_type: str,
    map_width: float,
    map_height: float,
    zones: list[dict],
    pins: list[dict] | None,
    vehicles: list[dict],
    people: list[dict],
    open_changes: list[dict],
    mpp: float | None,
    max_routes: int = 4,
) -> list[dict]:
    """Generate multiple diverse clear candidate routes for trucks or pedestrians."""
    w = float(map_width or 0)
    h = float(map_height or 0)
    if w <= 10 or h <= 10:
        xs = [float(p["x"]) for p in (pins or []) if p.get("x") is not None]
        ys = [float(p["y"]) for p in (pins or []) if p.get("y") is not None]
        for z in zones:
            for px, py in z.get("polygon") or []:
                xs.append(float(px))
                ys.append(float(py))
        for t in vehicles + people:
            for pt in t.get("points") or []:
                xs.append(float(pt["cx"]))
                ys.append(float(pt["cy"]))
        if not xs or not ys:
            return []
        w = max(max(xs) * 1.15, 400.0)
        h = max(max(ys) * 1.15, 300.0)

    cols, rows = 24, 18
    cw = w / cols
    ch = h / rows

    if route_type == "truck":
        avoid_zones = [z for z in zones if z["zone_type"] in {"blocked_entrance", "restricted", "excavation", "pedestrian_only"}]
        caution_zones = [z for z in zones if z["zone_type"] in {"warning", "machinery"}]
    else:
        avoid_zones = [z for z in zones if z["zone_type"] in {"blocked_entrance", "restricted", "excavation", "machinery"}]
        caution_zones = [z for z in zones if z["zone_type"] in {"warning", "loading"}]

    def is_blocked_pt(x: float, y: float) -> bool:
        if any(point_in_polygon(x, y, z["polygon"]) for z in avoid_zones):
            return True
        for chg in open_changes:
            if chg.get("change_type") in {"blocked_entrance", "new_obstruction"}:
                if math.hypot(float(chg["x"]) - x, float(chg["y"]) - y) <= 45:
                    return True
        return False

    veh_pts = [(float(pt["cx"]), float(pt["cy"])) for v in vehicles for pt in (v.get("points") or [])]
    ped_pts = [(float(pt["cx"]), float(pt["cy"])) for p in people for pt in (p.get("points") or [])]

    base_cost = [[1.0 for _ in range(cols)] for _ in range(rows)]
    for r in range(rows):
        for c in range(cols):
            cx, cy = (c + 0.5) * cw, (r + 0.5) * ch
            if any(point_in_polygon(cx, cy, z["polygon"]) for z in avoid_zones):
                base_cost[r][c] = 1000.0
                continue
            for chg in open_changes:
                if chg.get("change_type") in {"blocked_entrance", "new_obstruction"}:
                    if math.hypot(float(chg["x"]) - cx, float(chg["y"]) - cy) <= max(cw, ch, 35.0):
                        base_cost[r][c] = 1000.0
                        break
            if base_cost[r][c] >= 1000.0:
                continue
            if any(point_in_polygon(cx, cy, z["polygon"]) for z in caution_zones):
                base_cost[r][c] += 8.0
            if route_type == "truck":
                if any(math.hypot(px - cx, py - cy) <= max(cw, ch) * 1.25 for px, py in ped_pts):
                    base_cost[r][c] += 45.0
                if any(math.hypot(vx - cx, vy - cy) <= max(cw, ch) * 1.1 for vx, vy in veh_pts):
                    base_cost[r][c] = max(0.55, base_cost[r][c] * 0.6)
            else:
                if any(math.hypot(vx - cx, vy - cy) <= max(cw, ch) * 1.4 for vx, vy in veh_pts):
                    base_cost[r][c] += 55.0
                if any(point_in_polygon(cx, cy, z["polygon"]) for z in zones if z["zone_type"] == "pedestrian_only"):
                    base_cost[r][c] = max(0.5, base_cost[r][c] * 0.5)

    entrance_pins = [p for p in (pins or []) if p.get("pin_type") == "entrance" and p.get("x") is not None and p.get("y") is not None]
    exit_pins = [p for p in (pins or []) if p.get("pin_type") in {"exit", "loading"} and p.get("x") is not None and p.get("y") is not None]

    starts: list[tuple[tuple[float, float], str]] = []
    if route_type == "truck":
        for veh in vehicles:
            pts = veh.get("points") or []
            if pts and not is_blocked_pt(pts[0]["cx"], pts[0]["cy"]):
                lbl = f"Standing {veh['class_name']} #{veh['track_id']}"
                starts.append(((float(pts[0]["cx"]), float(pts[0]["cy"])), lbl))
        for pin in entrance_pins:
            px, py = float(pin["x"]), float(pin["y"])
            if not is_blocked_pt(px, py):
                starts.append(((px, py), pin.get("label") or "Entrance"))
        if not starts:
            starts.append(((w * 0.14, h * 0.62), "Entry gate (left)"))
    else:
        for person in people[:3]:
            pts = person.get("points") or []
            if pts and not is_blocked_pt(pts[0]["cx"], pts[0]["cy"]):
                lbl = f"Person #{person['track_id']}"
                starts.append(((float(pts[0]["cx"]), float(pts[0]["cy"])), lbl))
        for pin in entrance_pins:
            px, py = float(pin["x"]), float(pin["y"])
            if not is_blocked_pt(px, py):
                starts.append(((px, py), pin.get("label") or "Pedestrian entry"))
        if not starts:
            starts.append(((w * 0.12, h * 0.34), "Walkway entry (upper-left)"))

    ends: list[tuple[tuple[float, float], str]] = []
    for pin in exit_pins:
        px, py = float(pin["x"]), float(pin["y"])
        if not is_blocked_pt(px, py):
            ends.append(((px, py), pin.get("label") or "Exit / Staging"))
    fallback_targets = (
        [
            ((w * 0.86, h * 0.38), "Main exit (right)"),
            ((w * 0.82, h * 0.78), "South staging bay"),
            ((w * 0.16, h * 0.78), "West staging gate"),
            ((w * 0.50, h * 0.18), "North service gate"),
        ]
        if route_type == "truck"
        else [
            ((w * 0.88, h * 0.28), "Safe walkway exit (upper-right)"),
            ((w * 0.86, h * 0.74), "Perimeter walkway (lower-right)"),
            ((w * 0.52, h * 0.16), "North safe zone"),
            ((w * 0.14, h * 0.82), "South safe edge"),
        ]
    )
    for pt, lbl in fallback_targets:
        if not is_blocked_pt(*pt):
            ends.append((pt, lbl))
    if not ends:
        ends.append(((w * 0.88, h * 0.45), "Destination"))

    candidates: list[dict] = []
    repel_cells: set[tuple[int, int]] = set()
    seen_sigs: list[list[tuple[float, float]]] = []

    pairs: list[tuple[tuple[tuple[float, float], str], tuple[tuple[float, float], str]]] = []
    for st in starts[:3]:
        for en in ends[:4]:
            if math.hypot(en[0][0] - st[0][0], en[0][1] - st[0][1]) >= min(w, h) * 0.18:
                pairs.append((st, en))
    if pairs:
        pairs.extend([pairs[0], pairs[0]])

    for (s_xy, s_lbl), (e_xy, e_lbl) in pairs:
        if len(candidates) >= max_routes:
            break
        pts, cell_path = _run_astar_corridor(cols, rows, cw, ch, s_xy, e_xy, base_cost, repel_cells)
        pts_tuple = [(p[0], p[1]) for p in pts]
        if len(pts_tuple) < 2:
            continue
        if any(hausdorff(pts_tuple, prev) < max(cw, ch) * 1.4 for prev in seen_sigs):
            for c_i, r_i in cell_path[1:-1]:
                repel_cells.add((c_i, r_i))
            continue
        seen_sigs.append(pts_tuple)
        for c_i, r_i in cell_path[1:-1]:
            repel_cells.add((c_i, r_i))

        length_px = round(_polyline_distance(pts_tuple), 1)
        dist_m = round(length_px * mpp, 1) if mpp else None
        dist_disp = f"{dist_m:g} m" if dist_m is not None else f"{round(length_px)} px"
        hits_avoid = any(polyline_hits_polygon(pts_tuple, z["polygon"]) for z in avoid_zones)
        blockage_status = "Blocked (fallback)" if hits_avoid else "Clear"
        role_title = "AI Truck Route" if route_type == "truck" else "AI People Route"
        route_num = len(candidates) + 1
        avoided_names = [z["name"] for z in avoid_zones[:3]]
        avoid_txt = f" avoiding {', '.join(avoided_names)}" if avoided_names else ""
        actor = "truck" if route_type == "truck" else "pedestrians"
        instructions = [
            f"Start {actor} from: {s_lbl} (x={round(pts[0][0])}, y={round(pts[0][1])}).",
            f"Move along {role_title} {route_num}{avoid_txt} ({len(pts)} waypoints).",
            f"Distance: {dist_disp} · Status: {blockage_status}.",
            f"Reach destination: {e_lbl} (x={round(pts[-1][0])}, y={round(pts[-1][1])}).",
        ]
        candidates.append(
            {
                "candidate_id": f"ai-{route_type}-{route_num}",
                "route_id": None,
                "route_name": f"{role_title} {route_num}",
                "route_type": route_type,
                "source": "ai_grid_pathfinder",
                "points": pts,
                "start": {"x": pts[0][0], "y": pts[0][1], "label": s_lbl},
                "end": {"x": pts[-1][0], "y": pts[-1][1], "label": e_lbl},
                "distance_m": dist_m,
                "route_length_px": length_px,
                "distance_display": dist_disp,
                "blockage_status": blockage_status,
                "instructions": instructions,
            }
        )
    return candidates


def build_ai_survey(
    tracks: list[dict],
    routes: list[dict],
    zones: list[dict],
    transform: Transform,
    proximity_events: list[dict] | None = None,
    pins: list[dict] | None = None,
    meters_per_pixel: float | None = None,
    survey_changes: list[dict] | None = None,
    map_width: float | None = None,
    map_height: float | None = None,
    image_detections: list[dict] | None = None,
) -> dict:
    """Produce AI path, standing-truck/people detection routes, and surveyor route re-comparison."""
    mapped = transform_tracks(tracks, transform)
    vehicles = [t for t in mapped if t.get("class_name") in VEHICLE_CLASSES]
    people = [t for t in mapped if t.get("class_name") in PERSON_CLASSES]

    detected_from_image = []
    if image_detections:
        for idx, det in enumerate(image_detections):
            cls_name = det.get("class_name")
            if cls_name not in VEHICLE_CLASSES and cls_name not in PERSON_CLASSES:
                continue
            synth_track = {
                "track_id": 900 + idx + 1,
                "class_name": cls_name,
                "first_timestamp": 0.0,
                "last_timestamp": 0.0,
                "from_survey_image": True,
                "points": [{"t": 0.0, "frame": 0, "cx": float(det["cx"]), "cy": float(det["cy"])}],
            }
            detected_from_image.append(synth_track)
            if cls_name in VEHICLE_CLASSES:
                vehicles.append(synth_track)
            if cls_name in PERSON_CLASSES:
                people.append(synth_track)

    combined_for_compare = list(tracks)
    if not tracks and detected_from_image:
        combined_for_compare = detected_from_image
        eval_transform = identity
    else:
        eval_transform = transform

    comparison = compare_routes(
        combined_for_compare,
        routes,
        zones,
        eval_transform,
        proximity_events=proximity_events,
        pins=pins,
        meters_per_pixel=meters_per_pixel,
        survey_changes=survey_changes,
    )

    ped_only_zones = [z for z in zones if z["zone_type"] == "pedestrian_only"]
    machinery_zones = [z for z in zones if z["zone_type"] == "machinery"]
    blocked_zones = [z for z in zones if z["zone_type"] == "blocked_entrance"]
    restricted_zones = [z for z in zones if z["zone_type"] == "restricted"]
    open_changes = [c for c in (survey_changes or []) if c.get("status") in {"open", "reopened_review"}]
    mpp = float(meters_per_pixel) if meters_per_pixel not in (None, "") and float(meters_per_pixel) > 0 else None

    route_by_id = {r["id"]: r for r in routes}
    for route_res in comparison["routes"]:
        raw = route_by_id.get(route_res["route_id"]) or {}
        pts = [(float(p[0]), float(p[1])) for p in raw.get("points") or []]
        rtype = raw.get("route_type") or "pedestrian"
        route_res["route_type"] = rtype
        route_res["source"] = raw.get("source") or "surveyor"
        route_res["approval_status"] = raw.get("approval_status") or "pending"
        route_res["approved_by"] = raw.get("approved_by") or ""
        route_res["approval_notes"] = raw.get("approval_notes") or ""
        route_res["approved_at"] = raw.get("approved_at")
        route_res["ai_verdict"] = _evaluate_route_verdict(
            route_res, rtype, pts, vehicles, people, ped_only_zones, machinery_zones
        )

    free_paths = [
        r for r in comparison["routes"]
        if r["blockage_count"] == 0 and r["restricted_zones_intersected"] == 0 and r["observed_vehicle_crossings"] == 0
    ]
    clear_paths = [r for r in comparison["routes"] if r["blockage_count"] == 0 and r["restricted_zones_intersected"] == 0]
    blocked_paths = [r for r in comparison["routes"] if r["blockage_count"] > 0 or r["restricted_zones_intersected"] > 0]

    ai_truck_routes = _synthesize_multi_routes(
        "truck", map_width or 0, map_height or 0, zones, pins, vehicles, people, open_changes, mpp, max_routes=5
    )
    ai_people_routes = _synthesize_multi_routes(
        "pedestrian", map_width or 0, map_height or 0, zones, pins, vehicles, people, open_changes, mpp, max_routes=4
    )

    truck_candidates = []
    avoid_for_trucks = []
    for route_raw, route_res in zip(routes, comparison["routes"]):
        pts = [(float(p[0]), float(p[1])) for p in route_raw.get("points") or []]
        hits_ped_only = [z["name"] for z in ped_only_zones if polyline_hits_polygon(pts, z["polygon"])]
        entry = {
            "route_id": route_res["route_id"],
            "route_name": route_res["route_name"],
            "entrance": route_res["entrance"],
            "destination": route_res["destination"],
            "distance_display": route_res["distance_display"],
            "blockage_status": route_res["blockage_status"],
            "pedestrian_conflicts": route_res["potential_pedestrian_conflicts"],
            "pedestrian_only_hits": hits_ped_only,
        }
        if route_res["blockage_count"] == 0 and route_res["restricted_zones_intersected"] == 0 and not hits_ped_only:
            truck_candidates.append((route_res["potential_pedestrian_conflicts"], route_res["route_length_px"], entry))
        else:
            reasons = []
            if route_res["blockage_count"]:
                reasons.append(route_res["blockage_status"])
            if route_res["restricted_zones_intersected"]:
                reasons.append(f"{route_res['restricted_zones_intersected']} restricted zone(s)")
            if hits_ped_only:
                reasons.append(f"pedestrian-only zone ({', '.join(hits_ped_only)})")
            avoid_for_trucks.append({**entry, "reason": "; ".join(reasons)})

    truck_candidates.sort(key=lambda item: (item[0], item[1]))
    recommended_truck = truck_candidates[0][2] if truck_candidates else None

    suggested_path = ai_truck_routes[0] if ai_truck_routes else None
    if recommended_truck:
        raw_route = route_by_id.get(recommended_truck["route_id"])
        pts = [[float(p[0]), float(p[1])] for p in (raw_route or {}).get("points") or []]
        if len(pts) >= 2:
            start_lbl = recommended_truck["entrance"] or _nearest_landmark(pts[0][0], pts[0][1], pins, zones) or f"({round(pts[0][0])}, {round(pts[0][1])})"
            end_lbl = recommended_truck["destination"] or _nearest_landmark(pts[-1][0], pts[-1][1], pins, zones) or f"({round(pts[-1][0])}, {round(pts[-1][1])})"
            suggested_path = {
                "route_id": recommended_truck["route_id"],
                "route_name": recommended_truck["route_name"],
                "route_type": "truck",
                "source": "evaluated_route",
                "points": pts,
                "start": {"x": pts[0][0], "y": pts[0][1], "label": start_lbl},
                "end": {"x": pts[-1][0], "y": pts[-1][1], "label": end_lbl},
                "distance_display": recommended_truck["distance_display"],
                "blockage_status": recommended_truck["blockage_status"],
                "instructions": [
                    f"Start truck from: {start_lbl} (x={round(pts[0][0])}, y={round(pts[0][1])}).",
                    f"Follow {recommended_truck['route_name']} ({recommended_truck['distance_display']}, {recommended_truck['blockage_status']}).",
                    f"Keep clear of {len(avoid_for_trucks)} blocked/restricted path(s); pedestrian conflicts: {recommended_truck['pedestrian_conflicts']}.",
                    f"Arrive / stage at: {end_lbl} (x={round(pts[-1][0])}, y={round(pts[-1][1])}).",
                ],
            }

    observed_vehicles = []
    for veh in vehicles[:12]:
        pts = veh.get("points") or []
        if not pts:
            continue
        start_pt = pts[0]
        end_pt = pts[-1]
        start_near = _nearest_landmark(start_pt["cx"], start_pt["cy"], pins, zones)
        end_near = _nearest_landmark(end_pt["cx"], end_pt["cy"], pins, zones)
        entered = [
            z["name"]
            for z in zones
            if any(point_in_polygon(p["cx"], p["cy"], z["polygon"]) for p in pts)
        ]
        observed_vehicles.append(
            {
                "track_id": veh["track_id"],
                "class_name": veh["class_name"],
                "from_survey_image": bool(veh.get("from_survey_image")),
                "start_label": start_near or f"({round(start_pt['cx'])}, {round(start_pt['cy'])})",
                "end_label": end_near or f"({round(end_pt['cx'])}, {round(end_pt['cy'])})",
                "first_timestamp": veh.get("first_timestamp"),
                "last_timestamp": veh.get("last_timestamp"),
                "zones_entered": entered,
            }
        )

    observed_people = [
        {
            "track_id": p["track_id"],
            "from_survey_image": bool(p.get("from_survey_image")),
            "x": round(p["points"][0]["cx"], 1),
            "y": round(p["points"][0]["cy"], 1),
            "label": _nearest_landmark(p["points"][0]["cx"], p["points"][0]["cy"], pins, zones)
            or f"({round(p['points'][0]['cx'])}, {round(p['points'][0]['cy'])})",
        }
        for p in people[:12]
        if p.get("points")
    ]

    if recommended_truck:
        truck_summary = (
            f"If a standing/tracked truck starts moving, start from {suggested_path['start']['label']} and follow {recommended_truck['route_name']} "
            f"to {suggested_path['end']['label']} ({recommended_truck['distance_display']}, {recommended_truck['blockage_status']})."
        )
    elif suggested_path:
        truck_summary = (
            f"AI automatically generated {len(ai_truck_routes)} truck route(s) and {len(ai_people_routes)} people walkway(s) "
            f"from detected standing vehicles/people and site geometry."
        )
    else:
        truck_summary = "Upload an aerial map or draw candidate routes to generate truck and people paths."

    free_summary = (
        f"Free paths: {', '.join(r['route_name'] + ' (' + r['distance_display'] + ')' for r in free_paths)}."
        if free_paths
        else (
            f"AI People Walkways: {len(ai_people_routes)} clear option(s) avoiding trucks and restricted zones."
            if ai_people_routes
            else "No routes are completely free of blockages or restricted zones."
        )
    )

    return {
        **comparison,
        "vehicle_track_count": len(vehicles),
        "person_track_count": len(people),
        "free_paths": free_paths,
        "clear_paths": clear_paths,
        "blocked_paths": blocked_paths,
        "ai_truck_routes": ai_truck_routes,
        "ai_people_routes": ai_people_routes,
        "observed_people": observed_people,
        "image_detections_count": len(detected_from_image),
        "truck_guidance": {
            "recommended_route": recommended_truck,
            "suggested_path": suggested_path,
            "avoid_routes": avoid_for_trucks,
            "observed_vehicles": observed_vehicles,
            "pedestrian_only_zones": [z["name"] for z in ped_only_zones],
            "blocked_zones": [z["name"] for z in blocked_zones],
            "restricted_zones": [z["name"] for z in restricted_zones],
            "summary": truck_summary,
            "free_summary": free_summary,
        },
    }
