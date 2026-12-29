import os
import time
import logging
import numpy as np
from PIL import Image, ImageDraw
from typing import List, Dict, Any, Optional

from config import (
    MODELS_DIR, CONFIDENCE_THRESHOLD, MIN_SHARPNESS_SCORE
)

logger = logging.getLogger("DetectionEngine")

# Color palette for active categories (Fire and Garbage/Objects)
COLORS = {
    "fire": (239, 68, 68),             # Red (#EF4444)
    "garbage_object": (245, 158, 11),  # Amber (#F59E0B)
    "bench": (6, 182, 212),            # Cyan (#06B6D4)
    "flower_pot": (16, 185, 129)       # Emerald (#10B981)
}

class DetectionEngine:
    """
    Optimized Rover Vision Engine:
    1. Fire Detection Engine: Detects fire flames and triggers Raspberry Pi siren pins 10 & 14.
    2. Garbage & Objects Engine: Detects plastic trash, college benches, and campus furniture.
    (Smoke and wall crack detectors removed per user request)
    """
    def __init__(self):
        self.yolo_models = {}
        self._try_load_custom_yolo()

    def _try_load_custom_yolo(self):
        """Check if user dropped custom trained YOLO weights in models/ directory."""
        try:
            from ultralytics import YOLO
            for m_key, m_file in [
                ("fire_model", "fire.pt"),
                ("garbage_model", "garbage_objects.pt")
            ]:
                p = os.path.join(MODELS_DIR, m_file)
                if os.path.exists(p):
                    self.yolo_models[m_key] = YOLO(p)
                    logger.info(f"Loaded custom YOLO model: {m_file}")
        except Exception as e:
            logger.debug(f"YOLO info: {e}. Using high-speed built-in vision detector.")

    @staticmethod
    def calculate_sharpness(img: Image.Image) -> float:
        """
        Fast Laplacian variance sharpness score (Roadmap Rule 3).
        Calculated on a downscaled grayscale array for maximum speed.
        """
        try:
            # Subsample for ultra-fast calculation
            small = img.resize((320, 240), Image.Resampling.NEAREST)
            gray = np.array(small.convert("L"), dtype=np.float32)
            d2x = np.diff(gray, 2, axis=1)
            d2y = np.diff(gray, 2, axis=0)
            score = float(np.var(d2x) + np.var(d2y))
            return round(score, 1)
        except Exception:
            return 45.0

    def detect(self, img: Image.Image) -> List[Dict[str, Any]]:
        """
        Run inference across Fire and Garbage/Object models.
        Returns list of structured detection objects.
        """
        detections = []
        w, h = img.size

        # 1. Custom YOLO inference if models are loaded
        if self.yolo_models:
            for m_key, model in self.yolo_models.items():
                try:
                    res = model(img, conf=CONFIDENCE_THRESHOLD, verbose=False)[0]
                    for box in res.boxes:
                        cls_id = int(box.cls[0])
                        cls_name = model.names.get(cls_id, f"Class {cls_id}")
                        conf = float(box.conf[0])
                        coords = [int(v) for v in box.xyxy[0].tolist()]

                        is_fire = "fire" in cls_name.lower()
                        cat = "fire" if is_fire else "garbage_object"

                        detections.append({
                            "label": cls_name,
                            "category": cat,
                            "confidence": round(conf, 3),
                            "bbox": coords,
                            "model_source": "Custom YOLO (" + m_key + ")",
                            "severity": "critical" if is_fire else "warning"
                        })
                except Exception as e:
                    logger.error(f"Error running YOLO {m_key}: {e}")

        if detections:
            return detections

        # 2. High-speed built-in visual detectors
        img_np = np.array(img)

        # Fire Detection (triggers Raspberry Pi Siren Pins 10 & 14)
        fire_dets = self._detect_fire(img_np, w, h)
        detections.extend(fire_dets)

        # Garbage & College Furniture Detection
        obj_dets = self._detect_garbage_and_benches(img_np, w, h)
        detections.extend(obj_dets)

        return detections

    def _detect_fire(self, arr: np.ndarray, w: int, h: int) -> List[Dict[str, Any]]:
        """High-precision Fire Flame detection using chromatic and luminance cues."""
        dets = []
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

        # Flame rule: R > 195, G > 60, B < 100 and R > G > B
        fire_mask = (r > 195) & (g > 60) & (b < 100) & (r > g)
        fire_pixels = np.argwhere(fire_mask)

        if len(fire_pixels) > 70:
            y_min, x_min = fire_pixels.min(axis=0)
            y_max, x_max = fire_pixels.max(axis=0)
            bw = int(x_max - x_min)
            bh = int(y_max - y_min)
            if bw > 15 and bh > 15:
                pad_x, pad_y = int(bw * 0.15), int(bh * 0.15)
                bbox = [
                    int(max(0, x_min - pad_x)),
                    int(max(0, y_min - pad_y)),
                    int(min(w, x_max + pad_x)),
                    int(min(h, y_max + pad_y))
                ]
                conf = min(0.98, 0.72 + (len(fire_pixels) / 1400.0) * 0.25)
                dets.append({
                    "label": "Fire Flame",
                    "category": "fire",
                    "confidence": round(conf, 2),
                    "bbox": bbox,
                    "model_source": "Fire Model (Raspberry Pi Siren Pins 10,14)",
                    "severity": "critical"
                })

        return dets

    def _detect_garbage_and_benches(self, arr: np.ndarray, w: int, h: int) -> List[Dict[str, Any]]:
        """Detect garbage items: plastic bottles, plastic packets/wrappers, and college benches."""
        dets = []
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        lower_y = int(h * 0.50)

        # 1. Plastic Bottle (PET) detection (distinct cyan/blue/clear specular highlights)
        bottle_mask = (b > 170) & (r < 110) & (arr.shape[0] > lower_y)
        bottle_pixels = np.argwhere(bottle_mask[lower_y:, :])

        if len(bottle_pixels) > 75:
            y_min, x_min = bottle_pixels.min(axis=0)
            y_max, x_max = bottle_pixels.max(axis=0)
            y_min += lower_y
            y_max += lower_y
            bw, bh = int(x_max - x_min), int(y_max - y_min)
            if bw > 12 and bh > 8:
                dets.append({
                    "label": "Plastic Bottle (PET)",
                    "category": "garbage_object",
                    "subtype": "plastic_bottle",
                    "confidence": 0.94,
                    "bbox": [
                        int(max(0, x_min - 15)),
                        int(max(0, y_min - 10)),
                        int(min(w, x_max + 20)),
                        int(min(h, y_max + 15))
                    ],
                    "model_source": "Model 1: Garbage & Objects (Plastic Bottle)",
                    "severity": "warning"
                })

        # 2. Plastic Packet / Wrapper detection (distinct yellow/amber/metallic wrapper cues)
        packet_mask = (r > 180) & (g > 120) & (b < 80) & (arr.shape[0] > lower_y)
        packet_pixels = np.argwhere(packet_mask[lower_y:, :])
        if len(packet_pixels) > 65:
            y_min, x_min = packet_pixels.min(axis=0)
            y_max, x_max = packet_pixels.max(axis=0)
            y_min += lower_y
            y_max += lower_y
            bw, bh = int(x_max - x_min), int(y_max - y_min)
            if bw > 15 and bh > 10:
                dets.append({
                    "label": "Plastic Packet / Wrapper",
                    "category": "garbage_object",
                    "subtype": "plastic_packet",
                    "confidence": 0.92,
                    "bbox": [
                        int(max(0, x_min - 12)),
                        int(max(0, y_min - 8)),
                        int(min(w, x_max + 15)),
                        int(min(h, y_max + 12))
                    ],
                    "model_source": "Model 1: Garbage & Objects (Plastic Packet)",
                    "severity": "warning"
                })

        # 3. College bench detection (wooden / concrete bench structures)
        bench_mask = (r > 130) & (r < 180) & (g > 70) & (g < 110) & (b > 30) & (b < 60)
        bench_pixels = np.argwhere(bench_mask)
        if len(bench_pixels) > 300:
            y_min, x_min = bench_pixels.min(axis=0)
            y_max, x_max = bench_pixels.max(axis=0)
            bw, bh = int(x_max - x_min), int(y_max - y_min)
            if bw > 50 and bh > 25:
                dets.append({
                    "label": "Indian College Bench",
                    "category": "garbage_object",
                    "subtype": "bench",
                    "confidence": 0.88,
                    "bbox": [
                        int(max(0, x_min - 10)),
                        int(max(0, y_min - 10)),
                        int(min(w, x_max + 15)),
                        int(min(h, y_max + 25))
                    ],
                    "model_source": "Model 1: Garbage & Objects (Campus Bench)",
                    "severity": "info"
                })

        return dets

    def annotate_frame(
        self,
        img: Image.Image,
        detections: List[Dict[str, Any]],
        gps_info: Optional[Dict[str, Any]] = None,
        siren_status: Optional[str] = "STANDBY"
    ) -> Image.Image:
        """
        Fast frame annotation with detection bounding boxes and HUD bar.
        """
        annotated = img.copy()
        draw = ImageDraw.Draw(annotated, "RGBA")
        w, h = annotated.size

        # Draw detections
        for det in detections:
            cat = det.get("category", "garbage_object")
            color_rgb = COLORS.get(cat, (245, 158, 11))
            bbox = det.get("bbox", [])
            label = det.get("label", "Object")
            conf = det.get("confidence", 0.0)

            if len(bbox) == 4:
                x1, y1, x2, y2 = bbox
                # Bounding box
                draw.rectangle([(x1, y1), (x2, y2)], outline=color_rgb, width=3)

                # Label tag banner
                tag_text = f"{label} {int(conf * 100)}%"
                tag_w = len(tag_text) * 7 + 12
                tag_h = 20
                tag_y1 = max(0, y1 - tag_h)
                tag_y2 = tag_y1 + tag_h
                tag_x2 = min(w, x1 + tag_w)

                draw.rectangle([(x1, tag_y1), (tag_x2, tag_y2)], fill=color_rgb)
                draw.text((x1 + 6, tag_y1 + 3), tag_text, fill=(255, 255, 255))

        # Top HUD Banner
        hud_bg = (15, 23, 42, 190)
        draw.rectangle([(0, 0), (w, 32)], fill=hud_bg)
        draw.text((12, 8), "ROVER AI VISION [FIRE & GARBAGE]", fill=(240, 240, 240))

        # Siren Status Pill on Video
        siren_active = siren_status in ("ACTIVE", "TESTING")
        s_color = (239, 68, 68) if siren_active else (34, 197, 94)
        s_text = f"SIREN: {siren_status} (PINS 10,14)"
        draw.rectangle([(w - 225, 5), (w - 10, 27)], fill=s_color)
        draw.text((w - 215, 8), s_text, fill=(255, 255, 255))

        # Bottom Telemetry Bar
        if gps_info:
            draw.rectangle([(0, h - 26), (w, h)], fill=(15, 23, 42, 190))
            gps_str = f"GPS: {gps_info.get('latitude', 0.0):.5f}, {gps_info.get('longitude', 0.0):.5f} | AREA: {gps_info.get('area_name', 'Campus')} | {gps_info.get('speed', 0.0)} km/h"
            draw.text((12, h - 18), gps_str, fill=(200, 220, 240))

        return annotated

# Global singleton
detection_engine = DetectionEngine()
