#!/usr/bin/env python3
"""
Seed realistic initial detections for the Rover Detection System.
Generates raw & annotated images and populates SQLite database.
"""

import os
import time
import uuid
import database
from PIL import Image, ImageDraw
from config import CAPTURES_RAW_DIR, CAPTURES_ANNOTATED_DIR
from detection_engine import detection_engine

DEMO_SAMPLES = [
    {
        "class_name": "Plastic Bottle (PET)",
        "category": "garbage_object",
        "confidence": 0.95,
        "lat": 32.086200,
        "lon": 76.353800,
        "area_name": "Academic Wing Pathway",
        "scenario": "bottle",
        "sharpness": 68.5
    },
    {
        "class_name": "Plastic Packet / Wrapper",
        "category": "garbage_object",
        "confidence": 0.93,
        "lat": 32.086550,
        "lon": 76.354250,
        "area_name": "Central Library Walkway",
        "scenario": "packet",
        "sharpness": 64.0
    },
    {
        "class_name": "Indian College Bench",
        "category": "garbage_object",
        "confidence": 0.89,
        "lat": 32.086850,
        "lon": 76.354600,
        "area_name": "Science & Computer Labs Block",
        "scenario": "bench",
        "sharpness": 62.4
    },
    {
        "class_name": "Fire Flame",
        "category": "fire",
        "confidence": 0.96,
        "lat": 32.086350,
        "lon": 76.354900,
        "area_name": "Canteen Quadrangle",
        "scenario": "fire",
        "sharpness": 58.2
    },
    {
        "class_name": "Overflowing Garbage Litter",
        "category": "garbage_object",
        "confidence": 0.91,
        "lat": 32.085800,
        "lon": 76.354300,
        "area_name": "Mechanical Workshop Lane",
        "scenario": "garbage",
        "sharpness": 71.0
    }
]

def generate_sample_image(scenario: str) -> Image.Image:
    w, h = 640, 480
    img = Image.new("RGB", (w, h), color=(140, 175, 215))
    draw = ImageDraw.Draw(img)

    # Campus background
    horizon_y = int(h * 0.42)
    draw.rectangle([(0, horizon_y), (w, h)], fill=(95, 105, 110))
    draw.polygon([(0, horizon_y), (int(w * 0.2), horizon_y), (0, h)], fill=(45, 95, 45))
    draw.polygon([(int(w * 0.8), horizon_y), (w, horizon_y), (w, h)], fill=(45, 95, 45))
    draw.rectangle([(int(w * 0.15), horizon_y - 80), (int(w * 0.85), horizon_y)], fill=(185, 175, 160))

    if scenario == "fire":
        fx, fy = int(w * 0.5), int(h * 0.6)
        draw.ellipse([(fx - 40, fy - 40), (fx + 40, fy + 40)], fill=(255, 60, 0))
        draw.ellipse([(fx - 25, fy - 30), (fx + 25, fy + 30)], fill=(255, 160, 0))
        draw.ellipse([(fx - 12, fy - 20), (fx + 12, fy + 20)], fill=(255, 240, 30))
    elif scenario == "smoke":
        fx, fy = int(w * 0.5), int(h * 0.5)
        for s in range(4):
            draw.ellipse([(fx - 35 - s * 5, fy - s * 25 - 20), (fx + 35 + s * 5, fy - s * 25 + 20)], fill=(190, 190, 195))
    elif scenario == "bench":
        bx, by = int(w * 0.45), int(h * 0.55)
        draw.rectangle([(bx, by), (bx + 120, by + 25)], fill=(150, 85, 40))
        draw.polygon([(bx - 10, by + 30), (bx + 110, by + 30), (bx + 130, by + 48), (bx + 10, by + 48)], fill=(130, 75, 30))
        draw.rectangle([(bx, by + 25), (bx + 14, by + 75)], fill=(175, 175, 170))
        draw.rectangle([(bx + 95, by + 25), (bx + 109, by + 75)], fill=(175, 175, 170))
    elif scenario == "bottle":
        bx, by = int(w * 0.45), int(h * 0.65)
        draw.rectangle([(bx, by), (bx + 70, by + 26)], fill=(30, 144, 255), outline=(200, 240, 255), width=2)
        draw.rectangle([(bx + 70, by + 5), (bx + 85, by + 21)], fill=(0, 100, 200))
        draw.rectangle([(bx + 85, by + 6), (bx + 94, by + 20)], fill=(220, 20, 60))
    elif scenario == "packet":
        px, py = int(w * 0.45), int(h * 0.65)
        draw.polygon([(px, py), (px + 65, py - 5), (px + 75, py + 40), (px + 10, py + 45)], fill=(245, 158, 11), outline=(255, 200, 50), width=2)
    elif scenario == "garbage":
        gx, gy = int(w * 0.45), int(h * 0.65)
        draw.rectangle([(gx, gy), (gx + 40, gy + 18)], fill=(60, 140, 220))
        draw.polygon([(gx - 20, gy + 10), (gx + 5, gy + 5), (gx - 5, gy + 25)], fill=(220, 40, 40))
    elif scenario == "crack":
        cx, cy = int(w * 0.35), int(h * 0.35)
        pts = [(cx, cy), (cx + 12, cy + 24), (cx + 8, cy + 42), (cx + 22, cy + 65), (cx + 16, cy + 90), (cx + 30, cy + 115)]
        draw.line(pts, fill=(35, 25, 20), width=4)

    return img

def main():
    print("Seeding demo detections...")
    database.init_db()

    for item in DEMO_SAMPLES:
        uid = str(uuid.uuid4())[:8]
        raw_img = generate_sample_image(item["scenario"])
        dets = detection_engine.detect(raw_img)
        
        gps_meta = {
            "latitude": item["lat"],
            "longitude": item["lon"],
            "area_name": item["area_name"],
            "speed": 1.2
        }
        
        annotated_img = detection_engine.annotate_frame(raw_img, dets, gps_meta, siren_status="STANDBY")

        raw_filename = f"{uid}_{item['category']}_raw.jpg"
        ann_filename = f"{uid}_{item['category']}_annotated.jpg"

        raw_path = os.path.join(CAPTURES_RAW_DIR, raw_filename)
        ann_path = os.path.join(CAPTURES_ANNOTATED_DIR, ann_filename)

        raw_img.save(raw_path, "JPEG", quality=90)
        annotated_img.save(ann_path, "JPEG", quality=90)

        record = {
            "detection_uid": uid,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "class_name": item["class_name"],
            "category": item["category"],
            "confidence": item["confidence"],
            "raw_image_path": f"/captures/raw/{raw_filename}",
            "annotated_image_path": f"/captures/annotated/{ann_filename}",
            "latitude": item["lat"],
            "longitude": item["lon"],
            "area_name": item["area_name"],
            "sharpness": item["sharpness"],
            "bbox": dets[0]["bbox"] if dets else [100, 100, 200, 200],
            "metadata": {
                "model_source": "YOLO Roadmap Engine",
                "consecutive_frames": 4,
                "rover_speed": 1.2
            }
        }
        det_id = database.insert_detection(record)

        if item["category"] == "fire_smoke":
            database.insert_alert(
                alert_type="fire" if "fire" in item["class_name"].lower() else "smoke",
                severity="critical",
                message=f"CRITICAL: {item['class_name']} detected on Rover camera",
                location=item["area_name"],
                siren_activated=True
            )

        print(f"  Added demo capture: {item['class_name']} (#{det_id})")

    print("Demo data seeded successfully!")

if __name__ == "__main__":
    main()
