"""Accumulate ByteTrack identities across frames and derive review events.

ByteTrack itself assigns the IDs. This recorder keeps those IDs stable in the
stored result and never invents boxes.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from config import PERSON_CLASSES, VEHICLE_CLASSES

PROXIMITY_GAP_PX = 20


def boxes_are_close(a: dict, b: dict, gap: float = PROXIMITY_GAP_PX) -> bool:
    ax1, ay1, ax2, ay2 = a["x1"] - gap, a["y1"] - gap, a["x2"] + gap, a["y2"] + gap
    return not (ax2 < b["x1"] or b["x2"] < ax1 or ay2 < b["y1"] or b["y2"] < ay1)


class TrackRecorder:
    def __init__(self):
        self.tracks: dict[int, dict] = {}
        self.events: list[dict] = []
        self.detections: list[dict] = []
        self._proximity: dict[tuple[int, int], dict] = {}
        self._class_votes: dict[int, Counter] = defaultdict(Counter)
        self._conf_sum: dict[int, float] = defaultdict(float)

    def add_frame(self, frame_idx: int, timestamp: float, objects: list[dict]) -> None:
        seen_pairs: set[tuple[int, int]] = set()
        persons = []
        vehicles = []
        for obj in objects:
            track_id = obj.get("track_id")
            det = {
                "frame": frame_idx,
                "timestamp": timestamp,
                "track_id": track_id,
                "class_id": obj.get("class_id"),
                "class_name": obj["class_name"],
                "confidence": obj.get("confidence"),
                "x1": obj["x1"],
                "y1": obj["y1"],
                "x2": obj["x2"],
                "y2": obj["y2"],
            }
            self.detections.append(det)
            if track_id is None:
                continue
            point = {
                "frame": frame_idx,
                "t": round(float(timestamp), 3),
                "x1": round(float(obj["x1"]), 1),
                "y1": round(float(obj["y1"]), 1),
                "x2": round(float(obj["x2"]), 1),
                "y2": round(float(obj["y2"]), 1),
                "cx": round(float((obj["x1"] + obj["x2"]) / 2), 1),
                "cy": round(float((obj["y1"] + obj["y2"]) / 2), 1),
                "conf": round(float(obj.get("confidence") or 0), 3),
            }
            track = self.tracks.get(track_id)
            if track is None:
                self.tracks[track_id] = {
                    "track_id": int(track_id),
                    "class_name": obj["class_name"],
                    "class_id": obj.get("class_id"),
                    "first_frame": frame_idx,
                    "last_frame": frame_idx,
                    "first_timestamp": point["t"],
                    "last_timestamp": point["t"],
                    "points": [point],
                }
                self.events.append(
                    {
                        "event_type": "track_entry",
                        "track_id": int(track_id),
                        "class_name": obj["class_name"],
                        "frame": frame_idx,
                        "timestamp": point["t"],
                        "x": point["cx"],
                        "y": point["cy"],
                        "details": {"source": "first_observation"},
                    }
                )
            else:
                track["last_frame"] = frame_idx
                track["last_timestamp"] = point["t"]
                track["points"].append(point)
            self._class_votes[track_id][obj["class_name"]] += 1
            self._conf_sum[track_id] += float(obj.get("confidence") or 0)
            if obj["class_name"] in PERSON_CLASSES:
                persons.append(obj | {"track_id": track_id, "cx": point["cx"], "cy": point["cy"]})
            elif obj["class_name"] in VEHICLE_CLASSES:
                vehicles.append(obj | {"track_id": track_id, "cx": point["cx"], "cy": point["cy"]})

        for person in persons:
            for vehicle in vehicles:
                if not boxes_are_close(person, vehicle):
                    continue
                key = (int(person["track_id"]), int(vehicle["track_id"]))
                seen_pairs.add(key)
                cx = (person["cx"] + vehicle["cx"]) / 2
                cy = (person["cy"] + vehicle["cy"]) / 2
                active = self._proximity.get(key)
                if active is None:
                    self._proximity[key] = {
                        "start": timestamp,
                        "end": timestamp,
                        "frame": frame_idx,
                        "x": cx,
                        "y": cy,
                        "person_track_id": key[0],
                        "vehicle_track_id": key[1],
                        "vehicle_class": vehicle["class_name"],
                    }
                else:
                    active["end"] = timestamp

        finished = [key for key in self._proximity if key not in seen_pairs]
        for key in finished:
            self._close_proximity(key)

    def _close_proximity(self, key: tuple[int, int]) -> None:
        active = self._proximity.pop(key, None)
        if not active:
            return
        self.events.append(
            {
                "event_type": "potential_proximity",
                "track_id": active["person_track_id"],
                "other_track_id": active["vehicle_track_id"],
                "class_name": "person",
                "frame": active["frame"],
                "timestamp": round(float(active["start"]), 3),
                "end_timestamp": round(float(active["end"]), 3),
                "x": round(float(active["x"]), 1),
                "y": round(float(active["y"]), 1),
                "details": {
                    "requires_review": True,
                    "vehicle_class": active["vehicle_class"],
                    "label": (
                        "Potential pedestrian-vehicle proximity observed in the video. "
                        "This is not an automatic danger finding and needs supervisor review."
                    ),
                },
            }
        )

    def finish(self) -> list[dict]:
        for key in list(self._proximity):
            self._close_proximity(key)
        finished = []
        for track_id, track in self.tracks.items():
            votes = self._class_votes[track_id]
            if votes:
                track["class_name"] = votes.most_common(1)[0][0]
            count = len(track["points"])
            track["point_count"] = count
            track["avg_confidence"] = round(self._conf_sum[track_id] / count, 3) if count else 0
            last = track["points"][-1]
            self.events.append(
                {
                    "event_type": "track_exit",
                    "track_id": track_id,
                    "class_name": track["class_name"],
                    "frame": track["last_frame"],
                    "timestamp": track["last_timestamp"],
                    "x": last["cx"],
                    "y": last["cy"],
                    "details": {"source": "last_observation"},
                }
            )
            finished.append(track)
        finished.sort(key=lambda t: t["track_id"])
        return finished
