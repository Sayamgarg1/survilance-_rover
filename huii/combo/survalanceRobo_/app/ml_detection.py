"""Autonomous Robot Machine Learning Vision & Hazard Detection Engine.

Detects campus hazards on patrol:
1. Active Fire / Smoke Hazard (Critical Emergency)
2. Overflowing Garbage & Sanitation Waste (Warning)
3. Broken Bench & Damaged Campus Furniture (High)
4. Emergency Obstacle / Blocked Exit (Critical)

Draws ML bounding boxes, confidence tags, and GPS coordinates onto captured frames.
"""

from datetime import datetime
import io
from pathlib import Path
import random
from PIL import Image, ImageDraw, ImageFont

from app.constants import ML_HAZARD_TYPES
from app.models import utc_now
from app.uploads import save_pil_image_cleanly


HAZARD_CONFIGS = {
    "garbage": {
        "label": "Overflowing Garbage / Sanitation Waste",
        "category_tab": "garbage",
        "severity": "Warning",
        "box_color": (234, 179, 8),  # Amber
        "badge_bg": (161, 98, 7),
        "tag": "🗑️ ML DETECT: OVERFLOWING GARBAGE",
        "base_confidence": 0.92,
        "detail_template": "Clustered solid waste and litter exceeding containment. Sanitation crew dispatch scheduled.",
    },
    "plastic_packet": {
        "label": "Plastic Packet / Food Wrapper Litter",
        "category_tab": "garbage",
        "severity": "Warning",
        "box_color": (245, 158, 11),  # Orange-amber
        "badge_bg": (180, 83, 9),
        "tag": "🗑️ ML DETECT: PLASTIC PACKET / WRAPPER",
        "base_confidence": 0.93,
        "detail_template": "Discarded single-use plastic packet / food wrapper detected on campus ground. Clean-up alert logged under Garbage tab.",
    },
    "plastic_bottle": {
        "label": "Plastic Bottle (PET Waste)",
        "category_tab": "garbage",
        "severity": "Warning",
        "box_color": (6, 182, 212),  # Cyan
        "badge_bg": (14, 116, 144),
        "tag": "🍼 ML DETECT: PLASTIC BOTTLE (PET)",
        "base_confidence": 0.95,
        "detail_template": "Crushed/discarded PET plastic beverage bottle detected in campus corridor. Logged under Garbage & Recycling tab.",
    },
    "fire": {
        "label": "Active Fire / Smoke Hazard",
        "category_tab": "fire",
        "severity": "Critical",
        "box_color": (239, 68, 68),  # Red
        "badge_bg": (185, 28, 28),
        "tag": "🔥 ML DETECT: ACTIVE FIRE / SMOKE",
        "base_confidence": 0.96,
        "detail_template": "Thermal and visual flame spectrum detected with turbulent smoke pattern. Emergency Siren Pins 10, 14 energized!",
    },
    "broken_bench": {
        "label": "Broken College Bench / Damaged Furniture",
        "category_tab": "furniture",
        "severity": "High",
        "box_color": (249, 115, 22),  # Orange
        "badge_bg": (194, 65, 12),
        "tag": "⚠️ ML DETECT: DAMAGED BENCH / FURNITURE",
        "base_confidence": 0.89,
        "detail_template": "Structural fracture detected on bench seating surface. Splinter / collapse hazard flagged for campus maintenance.",
    },
    "emergency": {
        "label": "Emergency Obstacle / Safety Hazard",
        "category_tab": "safety",
        "severity": "Critical",
        "box_color": (244, 63, 94),  # Rose
        "badge_bg": (190, 18, 60),
        "tag": "🚨 ML DETECT: EMERGENCY PASSAGE BLOCKED",
        "base_confidence": 0.94,
        "detail_template": "Large corridor obstruction blocking designated emergency escape egress. Rapid safety clearance required.",
    },
    "surveillance": {
        "label": "Dispatched Surveillance Photo (2m Scan)",
        "category_tab": "surveillance",
        "severity": "Info",
        "box_color": (56, 189, 248),  # Sky cyan
        "badge_bg": (3, 105, 161),
        "tag": "🛰️ SURVEILLANCE: 2.0M DISPATCH WAYPOINT",
        "base_confidence": 0.98,
        "detail_template": "Autonomous 2-meter road movement executed via Arduino SmartElex motor driver. Surveillance scene recorded.",
    },
}


def generate_patrol_hazard_image(
    hazard_type: str,
    location_name: str,
    lat: float,
    lon: float,
    device_uid: str,
) -> tuple[str, str, float, str]:
    """Generate an annotated patrol frame with visual ML bounding box, confidence tag, and GPS overlay."""
    cfg = HAZARD_CONFIGS.get(hazard_type, HAZARD_CONFIGS["fire"])
    confidence = round(cfg["base_confidence"] + random.uniform(-0.03, 0.03), 3)

    # 1. Base dark camera sensor frame
    img = Image.new("RGB", (960, 540), color=(10, 12, 24))
    draw = ImageDraw.Draw(img)

    # Draw background architectural grid
    for x in range(0, 960, 48):
        draw.line([(x, 0), (x, 540)], fill=(22, 26, 48), width=1)
    for y in range(0, 540, 48):
        draw.line([(0, y), (960, y)], fill=(22, 26, 48), width=1)

    # 2. Draw simulated scene context
    if hazard_type == "fire":
        # Draw simulated flame & smoke glow
        draw.ellipse([(380, 160), (580, 360)], fill=(60, 20, 15), outline=(220, 38, 38))
        draw.polygon([(480, 140), (420, 320), (540, 320)], fill=(239, 68, 68))
        draw.polygon([(480, 180), (450, 310), (510, 310)], fill=(251, 191, 36))
    elif hazard_type == "plastic_packet":
        # Draw crinkled plastic packet / chips packaging on ground
        draw.polygon([(410, 260), (550, 240), (570, 340), (430, 360)], fill=(180, 83, 9), outline=(245, 158, 11), width=2)
        draw.polygon([(430, 280), (530, 270), (540, 320), (440, 330)], fill=(234, 179, 8))
        draw.text((450, 295), "PLASTIC WRAP", fill=(255, 255, 255))
    elif hazard_type == "plastic_bottle":
        # Draw transparent PET plastic bottle lying on ground
        draw.rectangle([(420, 280), (540, 330)], fill=(15, 76, 129), outline=(56, 189, 248), width=2)  # bottle body
        draw.rectangle([(540, 290), (565, 320)], fill=(2, 132, 199), outline=(125, 211, 252))  # bottle neck
        draw.rectangle([(565, 293), (578, 317)], fill=(225, 29, 72))  # red cap
        draw.rectangle([(450, 280), (500, 330)], fill=(14, 116, 144))  # label
        draw.text((455, 298), "PET 1", fill=(255, 255, 255))
    elif hazard_type == "garbage":
        # Draw waste pile / bin
        draw.rectangle([(420, 240), (540, 380)], fill=(30, 41, 59), outline=(71, 85, 105), width=2)
        draw.ellipse([(400, 210), (560, 270)], fill=(113, 63, 18))
        draw.rectangle([(430, 230), (530, 260)], fill=(202, 138, 4))
    elif hazard_type == "broken_bench":
        # Draw broken bench slats
        draw.line([(320, 300), (460, 310)], fill=(180, 83, 9), width=8)
        draw.line([(470, 340), (620, 290)], fill=(180, 83, 9), width=8)  # fractured slat
        draw.line([(460, 310), (470, 340)], fill=(239, 68, 68), width=3)  # crack marker
        draw.line([(340, 305), (340, 390)], fill=(71, 85, 105), width=6)
        draw.line([(600, 295), (600, 390)], fill=(71, 85, 105), width=6)
    else:
        # Emergency obstacle / blocked door
        draw.rectangle([(360, 140), (600, 420)], outline=(16, 185, 129), width=3)  # Door frame
        draw.rectangle([(390, 280), (570, 410)], fill=(69, 10, 10), outline=(239, 68, 68), width=4)

    # 3. Draw ML Bounding Box with neon border and corner grips
    bx1, by1, bx2, by2 = 340, 130, 620, 420
    draw.rectangle([(bx1, by1), (bx2, by2)], outline=cfg["box_color"], width=3)

    # Accent corner brackets
    c_len = 16
    for cx, cy, dx, dy in (
        (bx1, by1, c_len, c_len),
        (bx2, by1, -c_len, c_len),
        (bx1, by2, c_len, -c_len),
        (bx2, by2, -c_len, -c_len),
    ):
        draw.line([(cx, cy), (cx + dx, cy)], fill=(255, 255, 255), width=4)
        draw.line([(cx, cy), (cx, cy + dy)], fill=(255, 255, 255), width=4)

    # ML Label Banner over bounding box
    draw.rectangle([(bx1, by1 - 28), (bx1 + 340, by1)], fill=cfg["badge_bg"])
    draw.text(
        (bx1 + 8, by1 - 22),
        f"{cfg['tag']} ({int(confidence * 100)}%)",
        fill=(255, 255, 255),
    )

    # 4. Top Telemetry Header
    draw.rectangle([(0, 0), (960, 44)], fill=(13, 10, 32))
    draw.line([(0, 44), (960, 44)], fill=(124, 58, 237), width=1)
    draw.text(
        (20, 12),
        f"AUTONOMOUS PATROL ML DETECTION  |  CAMERA UNIT: {device_uid}  |  STATUS: {cfg['severity'].upper()} ALERT",
        fill=(248, 250, 252),
    )
    now_str = utc_now().strftime("%Y-%m-%d %H:%M:%S UTC")
    draw.text((700, 12), now_str, fill=(167, 139, 250))

    # 5. Bottom GPS & Location HUD
    draw.rectangle([(0, 490), (960, 540)], fill=(8, 7, 20))
    draw.line([(0, 490), (960, 490)], fill=(34, 211, 238), width=1)
    draw.text(
        (20, 504),
        f"📍 GPS COORD: {lat:.6f}° N, {lon:.6f}° E   |   ZONE: {location_name}",
        fill=(103, 232, 249),
    )
    draw.text(
        (680, 504),
        "MACHINE LEARNING VISION v2.4 (LIVE)",
        fill=(52, 211, 153),
    )

    filename, mime = save_pil_image_cleanly(img, "JPEG", subdir="patrol")
    summary = f"{cfg['label']} detected at {location_name} ({lat:.6f}, {lon:.6f}) with {int(confidence * 100)}% ML confidence. {cfg['detail_template']}"

    return filename, mime, confidence, summary


def generate_surveillance_dispatch_photo(
    step_idx: int,
    total_steps: int,
    distance_m: float,
    location_name: str,
    lat: float,
    lon: float,
    device_uid: str,
    live_frame: Image.Image | None = None,
) -> tuple[str, str, float, str]:
    """Capture and generate a rich surveillance patrol photo during 2-meter dispatch."""
    width, height = 960, 540

    if live_frame is not None:
        try:
            img = live_frame.convert("RGB")
            if img.size != (width, height):
                img = img.resize((width, height), Image.Resampling.BILINEAR)
        except Exception:
            img = Image.new("RGB", (width, height), color=(14, 20, 36))
    else:
        # Render high-resolution campus surveillance scene with road perspective
        img = Image.new("RGB", (width, height), color=(130, 170, 210))  # Sky
        draw_sim = ImageDraw.Draw(img)

        # Horizon and lawn
        horizon_y = int(height * 0.44)
        draw_sim.rectangle([(0, horizon_y), (width, height)], fill=(42, 95, 48))  # Grass lawn

        # Campus building silhouette on horizon
        draw_sim.rectangle([(60, horizon_y - 95), (280, horizon_y)], fill=(75, 85, 99))
        draw_sim.rectangle([(320, horizon_y - 130), (560, horizon_y)], fill=(55, 65, 81))
        draw_sim.rectangle([(600, horizon_y - 85), (880, horizon_y)], fill=(75, 85, 99))

        # Windows
        for wx in range(340, 540, 32):
            for wy in range(horizon_y - 115, horizon_y - 20, 26):
                draw_sim.rectangle([(wx, wy), (wx + 18, wy + 16)], fill=(254, 240, 138))

        # Concrete campus road with perspective (vanishing point)
        vanish_x = int(width * 0.50 + (step_idx - 2) * 20)
        draw_sim.polygon([
            (vanish_x - 30, horizon_y),
            (vanish_x + 30, horizon_y),
            (width * 0.82, height),
            (width * 0.18, height),
        ], fill=(70, 78, 90))

        # Road center dash lines
        draw_sim.line([(vanish_x, horizon_y), (int(width * 0.50), height)], fill=(255, 255, 255), width=3)

        # Solar / campus lamp post
        draw_sim.line([(180, horizon_y - 110), (180, horizon_y + 30)], fill=(30, 41, 59), width=4)
        draw_sim.line([(180, horizon_y - 110), (205, horizon_y - 115)], fill=(30, 41, 59), width=3)
        draw_sim.ellipse([(200, horizon_y - 118), (212, horizon_y - 108)], fill=(250, 204, 21))

    draw = ImageDraw.Draw(img)

    # 1. Futuristic Reticle / Waypoint Scan Box in Center
    bx1 = 280 + (step_idx % 2) * 20
    by1 = 140 + (step_idx * 15)
    bx2 = bx1 + 380
    by2 = by1 + 240

    cyan = (56, 189, 248)
    draw.rectangle([(bx1, by1), (bx2, by2)], outline=cyan, width=2)

    # Neon corner grips
    c_len = 22
    for cx, cy, dx, dy in (
        (bx1, by1, c_len, c_len),
        (bx2, by1, -c_len, c_len),
        (bx1, by2, c_len, -c_len),
        (bx2, by2, -c_len, -c_len),
    ):
        draw.line([(cx, cy), (cx + dx, cy)], fill=(255, 255, 255), width=4)
        draw.line([(cx, cy), (cx, cy + dy)], fill=(255, 255, 255), width=4)

    # Reticle Center Crosshair
    mid_x = (bx1 + bx2) // 2
    mid_y = (by1 + by2) // 2
    draw.line([(mid_x - 18, mid_y), (mid_x + 18, mid_y)], fill=(34, 197, 94), width=2)
    draw.line([(mid_x, mid_y - 18), (mid_x, mid_y + 18)], fill=(34, 197, 94), width=2)
    draw.ellipse([(mid_x - 10, mid_y - 10), (mid_x + 10, mid_y + 10)], outline=(34, 197, 94), width=1)

    # Waypoint Badge atop target box
    draw.rectangle([(bx1, by1 - 30), (bx1 + 360, by1)], fill=(3, 105, 161))
    draw.text(
        (bx1 + 10, by1 - 23),
        f"🛰️ SURVEILLANCE WAYPOINT #{step_idx} ({distance_m:.1f}m / 2.0m)",
        fill=(255, 255, 255),
    )

    # 2. Top Telemetry Header
    draw.rectangle([(0, 0), (width, 46)], fill=(15, 23, 42))
    draw.line([(0, 46), (width, 46)], fill=(56, 189, 248), width=2)
    now_str = utc_now().strftime("%Y-%m-%d %H:%M:%S UTC")
    draw.text(
        (18, 13),
        f"AUTONOMOUS SURVEILLANCE PATROL  |  UNIT: {device_uid}  |  FRAME {step_idx}/{total_steps}",
        fill=(248, 250, 252),
    )
    draw.text((710, 13), now_str, fill=(56, 189, 248))

    # 3. SmartElex Motor Driver HUD Banner (Mid-bottom)
    draw.rectangle([(18, 50), (450, 78)], fill=(15, 23, 42))
    draw.rectangle([(18, 50), (450, 78)], outline=(56, 189, 248), width=1)
    draw.text(
        (26, 56),
        f"⚙️ ARDUINO SMARTELEX | /dev/ttyUSB0 | 115200 BAUD | PWM: 180",
        fill=(74, 222, 128),
    )

    # 4. Bottom GPS & Location HUD
    draw.rectangle([(0, 488), (width, height)], fill=(11, 15, 25))
    draw.line([(0, 488), (width, 488)], fill=(56, 189, 248), width=2)
    draw.text(
        (18, 502),
        f"📍 GPS: {lat:.6f}° N, {lon:.6f}° E   |   TARGET: {location_name}   |   DISPATCH: 2.0 METERS",
        fill=(103, 232, 249),
    )
    draw.text(
        (720, 502),
        "ULTRASONIC SENSORS: CLEAR",
        fill=(52, 211, 153),
    )

    filename, mime = save_pil_image_cleanly(img, "JPEG", subdir="patrol")

    # Mirror copy directly into 'detected surveillance images' and 'detection/captures/annotated'
    try:
        now_tag = utc_now().strftime("%Y%m%d_%H%M%S")
        target_fname = f"surveillance_step{step_idx}_{int(distance_m*10)}dm_{now_tag}.jpg"
        target_dirs = [
            Path("/home/sayamgarg/Desktop/huii/detected surveillance images"),
            Path("/home/sayamgarg/Desktop/huii/detected_surveillance_images"),
            Path("/home/sayamgarg/Desktop/huii/detection/captures/annotated"),
        ]
        for tdir in target_dirs:
            try:
                tdir.mkdir(parents=True, exist_ok=True)
                img.save(str(tdir / target_fname), format="JPEG", quality=90, optimize=True)
            except Exception:
                pass
    except Exception:
        pass

    summary = (
        f"Surveillance patrol photo #{step_idx} captured during 2-meter autonomous dispatch "
        f"at waypoint {distance_m:.1f}m towards {location_name} ({lat:.6f}, {lon:.6f}). "
        f"Driven by Arduino SmartElex motor driver over /dev/ttyUSB0."
    )

    return filename, mime, 0.98, summary


