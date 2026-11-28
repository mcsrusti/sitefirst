"""Planar geometry in a single image coordinate system (origin top-left, y down).

Distances are pixels unless the caller has a meters-per-pixel scale. Nothing here
invents GPS coordinates.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

Point = Sequence[float]
Polyline = Sequence[Point]


def _orient(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: Point, b: Point, c: Point, eps: float = 1e-6) -> bool:
    return (
        min(a[0], b[0]) - eps <= c[0] <= max(a[0], b[0]) + eps
        and min(a[1], b[1]) - eps <= c[1] <= max(a[1], b[1]) + eps
    )


def segments_intersect(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    o1 = _orient(p1, p2, q1)
    o2 = _orient(p1, p2, q2)
    o3 = _orient(q1, q2, p1)
    o4 = _orient(q1, q2, p2)
    if o1 * o2 < 0 and o3 * o4 < 0:
        return True
    if abs(o1) < 1e-9 and _on_segment(p1, p2, q1):
        return True
    if abs(o2) < 1e-9 and _on_segment(p1, p2, q2):
        return True
    if abs(o3) < 1e-9 and _on_segment(q1, q2, p1):
        return True
    if abs(o4) < 1e-9 and _on_segment(q1, q2, p2):
        return True
    return False


def segment_intersection_point(p1: Point, p2: Point, q1: Point, q2: Point) -> tuple[float, float] | None:
    if not segments_intersect(p1, p2, q1, q2):
        return None
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = q1
    x4, y4 = q2
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-12:
        return ((x1 + x2) / 2, (y1 + y2) / 2)
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    return (px, py)


def point_segment_distance(p: Point, a: Point, b: Point) -> float:
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    len2 = dx * dx + dy * dy
    if len2 <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def segments_distance(p1: Point, p2: Point, q1: Point, q2: Point) -> float:
    if segments_intersect(p1, p2, q1, q2):
        return 0.0
    return min(
        point_segment_distance(p1, q1, q2),
        point_segment_distance(p2, q1, q2),
        point_segment_distance(q1, p1, p2),
        point_segment_distance(q2, p1, p2),
    )


def point_in_polygon(x: float, y: float, polygon: Polyline) -> bool:
    if len(polygon) < 3:
        return False
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_int = (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1
            if x < x_int:
                inside = not inside
    return inside


def polyline_hits_polygon(line: Polyline, polygon: Polyline) -> bool:
    if len(line) == 0 or len(polygon) < 3:
        return False
    for x, y in line:
        if point_in_polygon(x, y, polygon):
            return True
    n = len(polygon)
    for i in range(len(line) - 1):
        for j in range(n):
            if segments_intersect(line[i], line[i + 1], polygon[j], polygon[(j + 1) % n]):
                return True
    return False


def point_to_polyline_distance(p: Point, line: Polyline) -> float:
    if len(line) == 0:
        return math.inf
    if len(line) == 1:
        return math.hypot(p[0] - line[0][0], p[1] - line[0][1])
    return min(point_segment_distance(p, line[i], line[i + 1]) for i in range(len(line) - 1))


def corridor_crossings(
    route: Polyline,
    trajectory: Sequence[dict],
    buffer_px: float,
) -> list[dict]:
    """Return crossings of a trajectory through a walking-route corridor.

    A crossing is an exact segment intersection or a pass closer than buffer_px
    (half the configured walking-route width). Coordinates stay in pixels.
    """
    if len(route) < 2 or len(trajectory) < 2:
        return []
    hits: list[dict] = []
    half = max(0.0, buffer_px)
    for i in range(len(trajectory) - 1):
        a = trajectory[i]
        b = trajectory[i + 1]
        p1 = (a["cx"], a["cy"])
        p2 = (b["cx"], b["cy"])
        best = None
        for j in range(len(route) - 1):
            q1 = route[j]
            q2 = route[j + 1]
            dist = segments_distance(p1, p2, q1, q2)
            if dist <= half:
                point = segment_intersection_point(p1, p2, q1, q2)
                if point is None:
                    point = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
                best = {
                    "x": point[0],
                    "y": point[1],
                    "distance_px": dist,
                    "timestamp": a.get("t"),
                    "frame": a.get("frame"),
                    "exact": dist <= 1e-6,
                    "segment_index": j,
                    "segment_p1": [float(q1[0]), float(q1[1])],
                    "segment_p2": [float(q2[0]), float(q2[1])],
                }
                break
        if best:
            hits.append(best)
    return _dedupe_hits(hits)


def _dedupe_hits(hits: list[dict], min_gap_sec: float = 0.4) -> list[dict]:
    if not hits:
        return []
    kept = [hits[0]]
    for hit in hits[1:]:
        prev = kept[-1]
        t0 = prev.get("timestamp")
        t1 = hit.get("timestamp")
        if t0 is None or t1 is None or abs(t1 - t0) >= min_gap_sec:
            kept.append(hit)
    return kept


def zone_intervals(points: Sequence[dict], polygon: Polyline) -> list[dict]:
    """Contiguous periods where a track is inside a polygon."""
    intervals = []
    current = None
    for p in points:
        inside = point_in_polygon(p["cx"], p["cy"], polygon)
        if inside and current is None:
            current = {
                "start": p.get("t"),
                "end": p.get("t"),
                "start_frame": p.get("frame"),
                "end_frame": p.get("frame"),
                "x": p["cx"],
                "y": p["cy"],
            }
        elif inside and current is not None:
            current["end"] = p.get("t")
            current["end_frame"] = p.get("frame")
        elif current is not None:
            intervals.append(current)
            current = None
    if current is not None:
        intervals.append(current)
    for item in intervals:
        start = item["start"] or 0
        end = item["end"] or start
        item["duration_sec"] = max(0.0, end - start)
    return intervals


def sample_polyline(line: Polyline, max_points: int = 24) -> list[tuple[float, float]]:
    if len(line) <= max_points:
        return [(float(p[0]), float(p[1])) for p in line]
    if len(line) < 2:
        return [(float(p[0]), float(p[1])) for p in line]
    step = (len(line) - 1) / (max_points - 1)
    sampled = []
    for i in range(max_points):
        idx = int(round(i * step))
        idx = min(idx, len(line) - 1)
        sampled.append((float(line[idx][0]), float(line[idx][1])))
    return sampled


def hausdorff(a: Polyline, b: Polyline) -> float:
    if not a or not b:
        return math.inf
    sa = sample_polyline(a, 20)
    sb = sample_polyline(b, 20)

    def directed(src, dst):
        return max(point_to_polyline_distance(p, dst) for p in src)

    return max(directed(sa, sb), directed(sb, sa))


def repeated_groups(tracks: Sequence[dict], vehicle_classes: Iterable[str], threshold_px: float = 90) -> list[list[int]]:
    vehicles = []
    for track in tracks:
        if track.get("class_name") not in set(vehicle_classes):
            continue
        pts = track.get("points") or []
        if len(pts) < 4:
            continue
        vehicles.append(track)
    used: set[int] = set()
    groups: list[list[int]] = []
    for i, a in enumerate(vehicles):
        if i in used:
            continue
        group = [a["track_id"]]
        la = [(p["cx"], p["cy"]) for p in a["points"]]
        for j in range(i + 1, len(vehicles)):
            if j in used:
                continue
            b = vehicles[j]
            lb = [(p["cx"], p["cy"]) for p in b["points"]]
            if hausdorff(la, lb) <= threshold_px:
                group.append(b["track_id"])
                used.add(j)
        if len(group) >= 2:
            used.add(i)
            groups.append(group)
    return groups
