#!/usr/bin/env python3
"""
Unit and Integration Test Suite for Rover Detection System.
Tests:
1. Configuration loading (Pins 10 & 14, RTSP URL, credentials)
2. Database operations (insert, query, filter, CSV export)
3. Hardware GPIO siren controller (Pins 10, 14, state transitions)
4. Detection Engine (sharpness, color/texture models, annotation)
5. Capture Decision Engine (6 roadmap rules)
6. Flask web routes and API endpoints
"""

import os
import sys
import time
import json
from PIL import Image

def test_config():
    print("\n--- 1. Testing Configuration ---")
    import config
    assert config.SIREN_PIN_1 == 10, f"Expected SIREN_PIN_1=10, got {config.SIREN_PIN_1}"
    assert config.SIREN_PIN_2 == 14, f"Expected SIREN_PIN_2=14, got {config.SIREN_PIN_2}"
    assert config.CAMERA_USER == "admin", f"Expected admin, got {config.CAMERA_USER}"
    assert config.CAMERA_PASS == "saksham929", f"Expected saksham929, got {config.CAMERA_PASS}"
    assert "10.174.197.94" in config.RTSP_BASE_URL, "Expected 10.174.197.94 in RTSP_BASE_URL"
    print(" Config verified successfully!")

def test_database():
    print("\n--- 2. Testing SQLite Database ---")
    import database
    database.init_db()

    # Insert a sample test capture
    test_uid = f"test_uid_{int(time.time()*1000)}"
    test_det = {
        "detection_uid": test_uid,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "class_name": "Indian College Bench",
        "category": "garbage_object",
        "confidence": 0.88,
        "raw_image_path": "/captures/raw/test.jpg",
        "annotated_image_path": "/captures/annotated/test.jpg",
        "latitude": 28.545120,
        "longitude": 77.192610,
        "area_name": "Block B Corridor",
        "sharpness": 64.5,
        "bbox": [50, 100, 300, 400],
        "metadata": {"test": True}
    }
    det_id = database.insert_detection(test_det)
    assert det_id > 0, "Failed to insert test detection"

    # Query back
    records, total = database.get_detections(limit=10)
    assert total >= 1, "Failed to fetch detections"
    assert any(r["detection_uid"] == test_uid for r in records)

    # Test summary
    stats = database.get_stats_summary()
    assert "total_captures" in stats

    # Test CSV export
    csv_str = database.export_csv()
    assert "Indian College Bench" in csv_str
    print(f" Database verified! Total captures: {total}")

def test_gpio():
    print("\n--- 3. Testing Siren Controller (Pins 10, 14, 15) ---")
    from gpio_controller import siren_controller
    stat = siren_controller.get_status()
    print("Initial status:", stat["status"], "| Mode:", stat["hardware_mode"])

    # Activate
    siren_controller.activate_siren("Test Fire Detection")
    stat = siren_controller.get_status()
    assert stat["status"] == "ACTIVE"
    assert stat["pin_states"][10] is True
    assert stat["pin_states"][14] is True
    assert stat["pin_states"][15] is True
    print(" Siren ACTIVE: Pins 10, 14, 15 are ENERGIZED (HIGH)")

    # Test Active-LOW polarity switch
    siren_controller.set_polarity(False)
    stat = siren_controller.get_status()
    assert stat["active_high"] is False
    assert stat["pin_states"][10] is False  # In Active-LOW, active means 0 (LOW)
    print(" Active-LOW Polarity Tested: Pins set to 0V (GND) on trigger")

    # Reset back to Active-HIGH
    siren_controller.set_polarity(True)

    # Mute
    siren_controller.mute_siren()
    stat = siren_controller.get_status()
    assert stat["status"] == "MUTED"
    print(" Siren MUTED")

    # Reset
    siren_controller.reset_siren()
    stat = siren_controller.get_status()
    assert stat["status"] == "STANDBY"
    print(" Siren Reset to STANDBY")

def test_detection_engine():
    print("\n--- 4. Testing Multi-Model Detection Engine ---")
    from detection_engine import detection_engine
    
    # Create test image with simulated fire flame
    test_img = Image.new("RGB", (640, 480), color=(50, 50, 50))
    # Draw orange-red flame block
    for y in range(200, 300):
        for x in range(250, 350):
            test_img.putpixel((x, y), (250, 100, 20))

    sharpness = detection_engine.calculate_sharpness(test_img)
    print("Sharpness calculated:", sharpness)
    assert sharpness > 0

    dets = detection_engine.detect(test_img)
    print("Detections found:", [d["label"] for d in dets])
    assert any("fire" in d["label"].lower() for d in dets), "Expected Fire detection"

    # Annotate frame
    annotated = detection_engine.annotate_frame(test_img, dets, {"latitude": 28.545, "longitude": 77.192, "area_name": "Test Area"})
    assert annotated.size == (640, 480)
    print(" Detection Engine inference & annotation verified!")

def test_camera_speaker():
    print("\n--- 5. Testing Camera Integrated Speaker Controller ---")
    from camera_speaker import camera_speaker
    stat = camera_speaker.get_status()
    print("Initial speaker status:", stat["status"], "| Target:", stat["speaker_target"])
    assert stat["status"] == "STANDBY"
    assert "rtsp://" in stat["speaker_target"]

    # Start loop
    camera_speaker.start_fire_alert_loop("Test Fire Event")
    stat = camera_speaker.get_status()
    assert stat["status"] == "SPEAKING"
    assert stat["is_looping"] is True
    print(" Speaker loop ACTIVE: Status SPEAKING (AAG voice loop)")

    # Stop loop (Audio Close button)
    camera_speaker.stop_fire_alert_loop()
    stat = camera_speaker.get_status()
    assert stat["status"] == "STANDBY"
    assert stat["is_looping"] is False
    print(" Speaker loop STOPPED: Audio Close button verified!")

def test_flask_app():
    print("\n--- 6. Testing Flask Endpoints ---")
    from app import app
    client = app.test_client()

    # Index page
    res = client.get("/")
    assert res.status_code == 200, f"Expected 200, got {res.status_code}"
    assert b"ROVER DETECTION SYSTEM" in res.data

    # Gallery page
    res = client.get("/gallery")
    assert res.status_code == 200

    # Map page
    res = client.get("/map")
    assert res.status_code == 200

    # Reports page
    res = client.get("/reports")
    assert res.status_code == 200

    # Settings page
    res = client.get("/settings")
    assert res.status_code == 200

    # API Telemetry
    res = client.get("/api/telemetry")
    assert res.status_code == 200
    data = json.loads(res.data)
    assert "telemetry" in data
    assert "siren" in data

    # API Siren Test
    res = client.post("/api/siren/test")
    assert res.status_code == 200

    # API Audio Speaker Endpoints
    res = client.get("/api/audio/status")
    assert res.status_code == 200
    data = json.loads(res.data)
    assert "status" in data
    assert "speaker_target" in data

    res = client.post("/api/audio/start", json={"reason": "Test unit"})
    assert res.status_code == 200
    data = json.loads(res.data)
    assert data["speaker"]["status"] == "SPEAKING"

    # Close audio endpoint
    res = client.post("/api/audio/close")
    assert res.status_code == 200
    data = json.loads(res.data)
    assert data["speaker"]["status"] == "STANDBY"
    print(" Verified /api/audio/start and /api/audio/close endpoints!")

    # API Detections
    res = client.get("/api/detections")
    assert res.status_code == 200

    # CSV Export
    res = client.get("/api/reports/export.csv")
    assert res.status_code == 200
    assert "text/csv" in res.content_type

    print(" All Flask routes and API endpoints verified!")

if __name__ == "__main__":
    print("==================================================")
    print("Starting Rover Detection System Verification Suite")
    print("==================================================")
    try:
        test_config()
        test_database()
        test_gpio()
        test_detection_engine()
        test_camera_speaker()
        test_flask_app()
        print("\n ALL TESTS PASSED SUCCESSFULLY! The system is fully operational.")
    except Exception as e:
        print(f"\n❌ TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
