import os
import time
import uuid
import math
import logging
from PIL import Image
from typing import List, Dict, Any, Optional, Callable

from config import (
    CAPTURES_RAW_DIR, CAPTURES_ANNOTATED_DIR,
    CONFIDENCE_THRESHOLD, CONSECUTIVE_FRAMES_REQUIRED,
    MIN_SHARPNESS_SCORE, MIN_BBOX_AREA_RATIO, MAX_BBOX_EDGE_MARGIN,
    DEDUP_DISTANCE_METERS, DEDUP_TIME_SECONDS
)
import database
from gpio_controller import siren_controller
from camera_speaker import camera_speaker

logger = logging.getLogger("CaptureDecision")

def calculate_iou(boxA: List[int], boxB: List[int]) -> float:
    """Intersection over Union between two bounding boxes [x1, y1, x2, y2]."""
    xA = max(boxA[0], boxB[0])
    yA = max(boxA[1], boxB[1])
    xB = min(boxA[2], boxB[2])
    yB = min(boxA[3], boxB[3])

    interArea = max(0, xB - xA) * max(0, yB - yA)
    boxAArea = max(1, (boxA[2] - boxA[0]) * (boxA[3] - boxA[1]))
    boxBArea = max(1, (boxB[2] - boxB[0]) * (boxB[3] - boxB[1]))

    return interArea / float(boxAArea + boxBArea - interArea)

def calculate_geo_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance in meters between two coordinates."""
    if not (lat1 and lon1 and lat2 and lon2):
        return 999.0
    R = 6371000  # Earth radius in meters
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

class TrackedCandidate:
    """Maintains state of a detected object across consecutive video frames."""
    def __init__(self, detection: Dict[str, Any], frame: Image.Image, sharpness: float, gps: Dict[str, Any]):
        self.class_name = detection.get("label", "Unknown")
        self.category = detection.get("category", "garbage_object")
        self.consecutive_frames = 1
        self.last_seen_time = time.time()
        self.has_been_saved = False

        # Best frame selection (Rule 3)
        self.best_detection = detection
        self.best_raw_frame = frame.copy()
        self.best_sharpness = sharpness
        self.best_score = detection.get("confidence", 0.0) * (sharpness / 100.0)
        self.gps_info = gps

    def update(self, detection: Dict[str, Any], frame: Image.Image, sharpness: float, gps: Dict[str, Any]):
        self.consecutive_frames += 1
        self.last_seen_time = time.time()
        self.gps_info = gps

        conf = detection.get("confidence", 0.0)
        curr_score = conf * (sharpness / 100.0)

        # Keep the sharpest and highest confidence frame (Rule 3)
        if curr_score > self.best_score:
            self.best_score = curr_score
            self.best_sharpness = sharpness
            self.best_detection = detection
            self.best_raw_frame = frame.copy()


class CaptureDecisionEngine:
    """
    Implements Roadmap Section 4 'When Does the Rover Capture an Image?'
    and Section 7 'How the Fire Siren Works'.
    Focuses on:
    - Fire Flame Detection (triggers Siren Pins 10, 14)
    - Garbage & College Furniture Detection
    """
    def __init__(self):
        self.active_tracks: List[TrackedCandidate] = []
        self.recent_captures: List[Dict[str, Any]] = []
        self.event_callbacks: List[Callable[[Dict[str, Any]], None]] = []

    def register_callback(self, cb: Callable[[Dict[str, Any]], None]):
        """Register callback for instant SSE push notifications."""
        self.event_callbacks.append(cb)

    def process_frame(
        self,
        raw_frame: Image.Image,
        detections: List[Dict[str, Any]],
        sharpness: float,
        gps_info: Dict[str, Any],
        annotate_func: Callable
    ):
        """Evaluate frame detections against the 6 Roadmap Capture Rules."""
        w, h = raw_frame.size
        now = time.time()

        # Age out old tracks not seen in > 1.5 seconds
        self.active_tracks = [t for t in self.active_tracks if now - t.last_seen_time < 1.5]

        matched_track_indices = set()

        for det in detections:
            conf = det.get("confidence", 0.0)
            bbox = det.get("bbox", [])

            # Rule 1: Confidence threshold check
            if conf < CONFIDENCE_THRESHOLD:
                continue

            matched = False
            for i, track in enumerate(self.active_tracks):
                if i in matched_track_indices:
                    continue
                if track.class_name == det.get("label"):
                    iou = calculate_iou(track.best_detection.get("bbox", []), bbox)
                    if iou > 0.25:
                        track.update(det, raw_frame, sharpness, gps_info)
                        matched_track_indices.add(i)
                        matched = True
                        break

            if not matched:
                new_track = TrackedCandidate(det, raw_frame, sharpness, gps_info)
                self.active_tracks.append(new_track)

        # Check all active tracks
        for track in self.active_tracks:
            # Rule 2: Seen in 3 consecutive frames
            if track.consecutive_frames >= CONSECUTIVE_FRAMES_REQUIRED and not track.has_been_saved:
                # Rule 4: Fully visible and big enough in frame
                best_box = track.best_detection.get("bbox", [])
                if len(best_box) == 4:
                    bx1, by1, bx2, by2 = best_box
                    bw = max(1, bx2 - bx1)
                    bh = max(1, by2 - by1)
                    box_area = bw * bh
                    area_ratio = box_area / float(w * h)

                    if area_ratio < MIN_BBOX_AREA_RATIO:
                        continue

                    edge_mx = int(w * MAX_BBOX_EDGE_MARGIN)
                    if (bx1 < edge_mx and bx2 < w * 0.5) or (bx2 > w - edge_mx and bx1 > w * 0.5):
                        continue

                # Rule 5: Spatial-temporal deduplication
                is_duplicate = False
                lat = track.gps_info.get("latitude")
                lon = track.gps_info.get("longitude")
                area_name = track.gps_info.get("area_name", "")

                for prev in self.recent_captures:
                    if prev["class_name"] == track.class_name:
                        time_diff = now - prev["time"]
                        if time_diff < DEDUP_TIME_SECONDS:
                            dist = calculate_geo_distance(lat, lon, prev["lat"], prev["lon"])
                            if dist < DEDUP_DISTANCE_METERS or (area_name and area_name == prev.get("area_name")):
                                is_duplicate = True
                                break

                if is_duplicate:
                    track.has_been_saved = True
                    continue

                # Save capture!
                self._save_capture(track, annotate_func)

    def _save_capture(self, track: TrackedCandidate, annotate_func: Callable):
        """Persist capture, activate siren on fire, save to SQLite and broadcast."""
        track.has_been_saved = True
        uid = str(uuid.uuid4())[:8]
        ts_str = time.strftime("%Y-%m-%d %H:%M:%S")
        safe_class = "".join([c if c.isalnum() else "_" for c in track.class_name]).lower()

        raw_filename = f"{uid}_{safe_class}_raw.jpg"
        annotated_filename = f"{uid}_{safe_class}_annotated.jpg"

        raw_filepath = os.path.join(CAPTURES_RAW_DIR, raw_filename)
        annotated_filepath = os.path.join(CAPTURES_ANNOTATED_DIR, annotated_filename)

        annotated_frame = annotate_func(
            track.best_raw_frame,
            [track.best_detection],
            track.gps_info,
            siren_status=siren_controller.status
        )

        track.best_raw_frame.save(raw_filepath, "JPEG", quality=90)
        annotated_frame.save(annotated_filepath, "JPEG", quality=90)

        lat = track.gps_info.get("latitude")
        lon = track.gps_info.get("longitude")
        area = track.gps_info.get("area_name", "College Campus")

        record = {
            "detection_uid": uid,
            "timestamp": ts_str,
            "class_name": track.class_name,
            "category": track.category,
            "confidence": track.best_detection.get("confidence", 0.0),
            "raw_image_path": f"/captures/raw/{raw_filename}",
            "annotated_image_path": f"/captures/annotated/{annotated_filename}",
            "latitude": lat,
            "longitude": lon,
            "area_name": area,
            "sharpness": track.best_sharpness,
            "bbox": track.best_detection.get("bbox", []),
            "metadata": {
                "model_source": track.best_detection.get("model_source", ""),
                "consecutive_frames": track.consecutive_frames,
                "rover_speed": track.gps_info.get("speed", 0.0)
            }
        }
        det_id = database.insert_detection(record)
        record["id"] = det_id

        self.recent_captures.append({
            "class_name": track.class_name,
            "time": time.time(),
            "lat": lat,
            "lon": lon,
            "area_name": area
        })
        self.recent_captures = [c for c in self.recent_captures if time.time() - c["time"] < 120]

        logger.info(f"📸 CAPTURE SAVED: {track.class_name} ({track.best_detection.get('confidence',0)*100:.1f}%) at {area} -> ID #{det_id}")

        # SIREN & CAMERA SPEAKER ACTIVATION ON FIRE DETECTION
        siren_activated = False
        speaker_activated = False
        if track.category == "fire" or "fire" in track.class_name.lower():
            # 1. Trigger physical siren on Raspberry Pi Pins 10 & 14!
            siren_controller.activate_siren(reason=f"Confirmed {track.class_name} at {area}")
            siren_activated = True

            # 2. Trigger Integrated Camera Speaker Voice Alert in continuous Loop!
            camera_speaker.start_fire_alert_loop(reason=f"Confirmed {track.class_name} at {area}")
            speaker_activated = True

            database.insert_alert(
                alert_type="fire",
                severity="critical",
                message=f"CRITICAL: {track.class_name} confirmed ({track.best_detection.get('confidence',0)*100:.1f}%) in {area}",
                location=area,
                siren_activated=True
            )

        # Broadcast SSE event
        event_payload = {
            "type": "new_capture",
            "detection": record,
            "siren_alert": siren_activated,
            "siren_status": siren_controller.get_status(),
            "speaker_alert": speaker_activated,
            "speaker_status": camera_speaker.get_status()
        }
        for cb in self.event_callbacks:
            try:
                cb(event_payload)
            except Exception as e:
                logger.debug(f"Error in event callback: {e}")

# Global singleton
capture_decision_engine = CaptureDecisionEngine()

# Connect capture decision engine with video streamer
from video_streamer import video_streamer
video_streamer.set_capture_processor(capture_decision_engine.process_frame)
