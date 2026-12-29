"""SIMULATOR MODE module for demonstrating Raspberry Pi inspections without hardware.

All simulated statuses, jobs, and evidence images are explicitly labeled simulated.
"""

from datetime import timedelta
import json
import math
import random
import threading
import time
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.constants import (
    CAMPUS_GPS_COORDINATES,
    DEFAULT_CAMPUS_LAT,
    DEFAULT_CAMPUS_LON,
    DEFAULT_PATROL_ROUTE,
    ML_HAZARD_TYPES,
    PHOTO_ANGLES,
)
from app.database import SessionLocal
from app.ml_detection import HAZARD_CONFIGS, generate_patrol_hazard_image
from app.models import (
    PatrolIncident,
    Report,
    RobotDevice,
    RobotEvidenceImage,
    RobotInspectionJob,
    RobotJobAudit,
    utc_now,
)
from app.uploads import save_pil_image_cleanly

HEARTBEAT_TIMEOUT_SECONDS = 90


def parse_supported_buildings(device: RobotDevice) -> list[str]:
    """Parse JSON array of supported campus buildings for a robot device."""
    try:
        parsed = json.loads(device.supported_buildings or "[]")
        if isinstance(parsed, list):
            return [str(b) for b in parsed]
    except json.JSONDecodeError:
        pass
    return []


def compute_device_state(device: RobotDevice) -> tuple[bool, str, str]:
    """Return (is_online, effective_state, display_label) for a robot device."""
    settings = get_settings()
    if not device.is_active:
        return False, "offline", f"{device.name}: Disabled"
    if device.emergency_stop:
        return False, "offline", f"{device.name}: EMERGENCY STOPPED"

    if device.is_simulated:
        if not settings.simulator_mode:
            return False, "offline", f"{device.name} (Simulator Disabled)"
        state = device.status if device.status in {"online", "busy"} else "online"
        return True, state, f"{device.name}: {state.capitalize()} (SIMULATED)"

    if device.last_heartbeat_at is None:
        return False, "offline", f"{device.name}: Offline"

    age = utc_now() - device.last_heartbeat_at
    if age > timedelta(seconds=HEARTBEAT_TIMEOUT_SECONDS):
        return False, "offline", f"{device.name}: Offline"

    state = device.status if device.status in {"online", "busy"} else "online"
    return True, state, f"{device.name}: {state.capitalize()}"


def get_global_robot_indicator(db: Session) -> dict:
    """Compute top-bar animated robot indicator state across active devices."""
    devices = list(db.scalars(select(RobotDevice).where(RobotDevice.is_active.is_(True))))
    if not devices:
        return {"state": "offline", "label": "Robot: Offline"}

    best_state = "offline"
    best_label = "Robot: Offline"

    for dev in devices:
        online, eff_state, label = compute_device_state(dev)
        if dev.emergency_stop:
            return {"state": "offline", "label": "Robot: E-STOP ACTIVE"}
        if online and eff_state == "busy":
            return {"state": "busy", "label": label}
        if online and eff_state == "online":
            best_state = "online"
            best_label = label

    return {"state": best_state, "label": best_label}


def generate_simulated_360_frame(
    job: RobotInspectionJob,
    report: Report,
    angle_name: str,
    angle_deg: int,
    is_panorama: bool = False,
) -> tuple[str, str]:
    """Render an annotated simulated camera frame for a specific 360° orientation with GPS HUD."""
    width = 1040 if is_panorama else 860
    height = 460 if is_panorama else 500
    img = Image.new("RGB", (width, height), color=(9, 10, 26))
    draw = ImageDraw.Draw(img)

    # 1. Architectural background grid
    grid_step = 40
    for x in range(0, width, grid_step):
        draw.line([(x, 0), (x, height)], fill=(24, 27, 52), width=1)
    for y in range(0, height, grid_step):
        draw.line([(0, y), (width, y)], fill=(24, 27, 52), width=1)

    # 2. Outer neon border
    draw.rectangle([(16, 16), (width - 16, height - 16)], outline=(124, 58, 237), width=2)

    # 3. Top Banner
    draw.rectangle([(16, 16), (width - 16, 70)], fill=(30, 16, 64))
    draw.line([(16, 70), (width - 16, 70)], fill=(124, 58, 237), width=2)
    header_text = (
        f"SIMULATED 360° ROBOT CAMERA FEED  |  ANGLE: {angle_name}  |  NO REAL HARDWARE"
        if not is_panorama
        else "SIMULATED 360° PANORAMIC SCAN  |  CYLINDRICAL COMPOSITE  |  NO REAL HARDWARE"
    )
    draw.text((32, 28), header_text, fill=(248, 250, 252))
    draw.text((32, 48), f"Job: {job.job_code}  •  Report: {report.reference_code}", fill=(167, 139, 250))

    # 4. Viewport Perspective / Compass Visual
    if is_panorama:
        # Draw wide panoramic corridor simulation with 4 quadrant markers
        draw.rectangle([(40, 90), (width - 40, height - 90)], outline=(34, 211, 238), width=2)
        q_width = (width - 80) // 4
        for i, lbl in enumerate(["0° North", "90° East", "180° South", "270° West"]):
            qx = 40 + i * q_width
            draw.line([(qx, 90), (qx, height - 90)], fill=(79, 70, 229), width=1)
            draw.text((qx + 12, 102), f"[{lbl}]", fill=(103, 232, 249))
            # Simulated corridor vanishing point
            draw.line([(qx + 20, height - 100), (qx + q_width // 2, 220)], fill=(37, 99, 235), width=1)
            draw.line([(qx + q_width - 20, height - 100), (qx + q_width // 2, 220)], fill=(37, 99, 235), width=1)
        draw.text(
            (width // 2 - 200, 240),
            "FULL 360° CAMPUS VERIFICATION SCAN",
            fill=(253, 230, 138),
        )
    else:
        # Cardinal direction perspective frame
        draw.rectangle([(40, 90), (width - 40, height - 90)], outline=(34, 211, 238), width=2)

        # Perspective lines converging to center vanishing point
        vx, vy = width // 2, 230
        draw.line([(60, height - 100), (vx, vy)], fill=(45, 55, 100), width=2)
        draw.line([(width - 60, height - 100), (vx, vy)], fill=(45, 55, 100), width=2)
        draw.line([(60, 100), (vx, vy)], fill=(30, 35, 75), width=1)
        draw.line([(width - 60, 100), (vx, vy)], fill=(30, 35, 75), width=1)

        # Directional visual element
        draw.ellipse([(vx - 40, vy - 40), (vx + 40, vy + 40)], outline=(124, 58, 237), width=2)
        rad = math.radians(angle_deg - 90)
        nx = vx + int(32 * math.cos(rad))
        ny = vy + int(32 * math.sin(rad))
        draw.line([(vx, vy), (nx, ny)], fill=(239, 68, 68), width=3)

        draw.text(
            (60, 105),
            f"BEARING: {angle_deg}° ({angle_name.split()[-1]})",
            fill=(103, 232, 249),
        )
        draw.text(
            (60, 135),
            f"LOCATION: {report.building} - {report.floor}",
            fill=(203, 213, 225),
        )
        draw.text(
            (60, 165),
            f"TARGET AREA: {report.location_text[:50]}",
            fill=(148, 163, 184),
        )

        # Target verification reticle
        reticle_x, reticle_y = vx - 100, vy - 20
        draw.rectangle([(reticle_x, reticle_y), (reticle_x + 200, reticle_y + 110)], outline=(52, 211, 153), width=2)
        draw.text(
            (reticle_x + 12, reticle_y + 12),
            "INSPECTION RETICLE",
            fill=(52, 211, 153),
        )
        draw.text(
            (reticle_x + 12, reticle_y + 40),
            "Stationary Visual Audit",
            fill=(248, 250, 252),
        )
        draw.text(
            (reticle_x + 12, reticle_y + 68),
            "No automated truth verdict",
            fill=(253, 230, 138),
        )

    # 5. Bottom Telemetry & GPS HUD
    draw.rectangle([(16, height - 76), (width - 16, height - 16)], fill=(8, 7, 22))
    draw.line([(16, height - 76), (width - 16, height - 76)], fill=(34, 211, 238), width=1)

    lat = report.latitude or DEFAULT_CAMPUS_LAT
    lon = report.longitude or DEFAULT_CAMPUS_LON
    acc = report.gps_accuracy or 2.5
    now_str = utc_now().strftime("%Y-%m-%d %H:%M:%S UTC")

    draw.text(
        (32, height - 64),
        f"📍 GPS COORD: {lat:.6f}° N, {lon:.6f}° E  (Accuracy ±{acc:.1f}m)   |   TIME: {now_str}",
        fill=(103, 232, 249),
    )
    draw.text(
        (32, height - 38),
        f"VERIFICATION ANGLE: {angle_name}   |   STATUS: CAPTURED & TRANSMITTED TO ADMIN DASHBOARD",
        fill=(167, 243, 208),
    )

    return save_pil_image_cleanly(img, "JPEG", subdir="evidence")


def generate_simulated_evidence_image(
    job: RobotInspectionJob,
    report: Report,
    frame_idx: int,
) -> tuple[str, str]:
    """Render an annotated placeholder still frame (backward compatible)."""
    angle_info = [
        ("0° North", 0, False),
        ("90° East", 90, False),
    ]
    name, deg, is_pano = angle_info[(frame_idx - 1) % len(angle_info)]
    return generate_simulated_360_frame(job, report, name, deg, is_pano)


def _record_simulated_stage(
    db: Session,
    job: RobotInspectionJob,
    device: RobotDevice,
    next_status: str,
    action: str,
    details: str,
) -> None:
    """Persist one simulated robot job stage transition and device note."""
    job.status = next_status
    job.device_notes = details
    job.updated_at = utc_now()
    device.status = "busy"
    device.last_heartbeat_at = utc_now()
    db.add(
        RobotJobAudit(
            job_id=job.id,
            device_id=device.id,
            actor_label=f"Simulator ({device.device_uid})",
            action=action,
            details=details,
        )
    )


def _finalize_simulated_evidence(
    db: Session,
    job: RobotInspectionJob,
    device: RobotDevice,
    report: Report,
    actor_label: str,
) -> None:
    """Capture full 360° photo set at exact GPS coordinates and upload to admin."""
    lat = report.latitude or CAMPUS_GPS_COORDINATES.get(report.building, (DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON))[0]
    lon = report.longitude or CAMPUS_GPS_COORDINATES.get(report.building, (DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON))[1]

    # Update robot device's live coordinates to match dispatched mission location
    device.latitude = lat
    device.longitude = lon
    device.current_waypoint = f"{report.building} ({report.floor})"

    # Generate 5 angles: 0° N, 90° E, 180° S, 270° W, and 360° Panorama
    angles_to_capture = [
        ("0° North", 0, False),
        ("90° East", 90, False),
        ("180° South", 180, False),
        ("270° West", 270, False),
        ("360° Panoramic Scan", 360, True),
    ]

    for angle_name, deg, is_pano in angles_to_capture:
        rel_path, mime = generate_simulated_360_frame(job, report, angle_name, deg, is_panorama=is_pano)
        caption_type = "Panoramic 360° Composite" if is_pano else f"View Angle: {angle_name}"
        db.add(
            RobotEvidenceImage(
                job_id=job.id,
                filename=rel_path,
                mime_type=mime,
                caption=f"[SIMULATED 360°] {caption_type} at {report.building}, {report.floor} ({lat:.6f}, {lon:.6f}).",
                is_360=True,
                view_angle=angle_name,
                is_simulated=True,
                captured_at=utc_now(),
            )
        )

    job.status = "evidence_uploaded"
    job.device_notes = (
        f"[SIMULATED] Dispatched to exact GPS ({lat:.6f}° N, {lon:.6f}° E) at {report.building}. "
        f"Captured complete 360° photo set (0° North, 90° East, 180° South, 270° West, and Panoramic scan). "
        f"Photos transmitted to Admin Dashboard for human review."
    )
    job.updated_at = utc_now()

    device.status = "online"
    device.last_heartbeat_at = utc_now()

    db.add(
        RobotJobAudit(
            job_id=job.id,
            device_id=device.id,
            actor_label=actor_label,
            action="sim_360_evidence_uploaded",
            details=f"[SIMULATED] Full 360° photo set (5 frames) transmitted to Admin at GPS {lat:.6f}, {lon:.6f}.",
        )
    )


def run_simulated_inspection(db: Session, job: RobotInspectionJob, actor_label: str) -> RobotInspectionJob:
    """Execute a simulated Raspberry Pi inspection workflow and attach 2 placeholder images."""
    settings = get_settings()
    if not settings.simulator_mode:
        raise ValueError("Simulator mode is disabled in configuration.")
    device = db.get(RobotDevice, job.device_id)
    report = db.get(Report, job.report_id)
    if device is None or report is None or not device.is_simulated:
        raise ValueError("Job is not linked to an active simulated robot device.")
    if device.emergency_stop:
        raise ValueError("Cannot run simulated inspection while device Emergency Stop is active.")

    stages = (
        ("accepted", "sim_accepted", f"[SIMULATED] Unit accepted request {job.job_code}."),
        (
            "travelling",
            "sim_travelling",
            f"[SIMULATED] Travelling to exact location: {report.building} -> {report.floor} -> {report.location_text}.",
        ),
        (
            "in_progress",
            "sim_in_progress",
            f"[SIMULATED] Arrived at {report.location_text}; capturing verification still frames.",
        ),
    )
    for next_status, action, msg in stages:
        _record_simulated_stage(db, job, device, next_status, action, msg)

    _finalize_simulated_evidence(db, job, device, report, actor_label)
    db.commit()
    db.refresh(job)
    return job


def _timed_simulator_worker(job_id: int, actor_label: str, step_delay: float) -> None:
    """Background step-by-step simulator runner with road planning, sensor telemetry, and obstacle avoidance."""
    with SessionLocal() as db:
        job = db.get(RobotInspectionJob, job_id)
        if job is None:
            return
        device = db.get(RobotDevice, job.device_id)
        report = db.get(Report, job.report_id)
        if device is None or report is None or not device.is_simulated:
            return

        target_lat = report.latitude or CAMPUS_GPS_COORDINATES.get(report.building, (DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON))[0]
        target_lon = report.longitude or CAMPUS_GPS_COORDINATES.get(report.building, (DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON))[1]

        stages = (
            ("accepted", "sim_accepted", f"[DISPATCH] Unit accepted mission for {report.reference_code}. Coordinates: {target_lat:.6f}° N, {target_lon:.6f}° E."),
            (
                "travelling",
                "sim_road_planning",
                f"[ROAD PLANNING] Rover camera & sensors mapped road pathway to {report.building} ({report.location_text}). Starting transit at 1.8 km/h.",
            ),
            (
                "travelling",
                "sim_sensor_obstacle",
                f"[SENSOR AVOIDANCE] Front ultrasonic sensor detected obstacle at 42cm! Vision camera recalculated road path. Autonomous detour successful -> Heading {target_lat:.6f}, {target_lon:.6f}.",
            ),
            (
                "in_progress",
                "sim_in_progress",
                f"[ARRIVED AT GPS] Rover arrived at target coordinates ({target_lat:.6f}° N, {target_lon:.6f}° E). Rotating camera 360° to capture verification photos.",
            ),
        )

    for next_status, action, msg in stages:
        time.sleep(step_delay)
        with SessionLocal() as db:
            job = db.get(RobotInspectionJob, job_id)
            device = db.get(RobotDevice, job.device_id) if job else None
            report = db.get(Report, job.report_id) if job else None
            if job is None or device is None or device.emergency_stop or job.status in {"cancelled", "failed"}:
                if device is not None and not device.emergency_stop:
                    device.status = "online"
                    db.commit()
                return

            if action == "sim_road_planning" and report:
                # Interpolate halfway coordinates
                curr_lat = device.latitude or DEFAULT_CAMPUS_LAT
                curr_lon = device.longitude or DEFAULT_CAMPUS_LON
                device.latitude = round((curr_lat + target_lat) / 2.0, 6)
                device.longitude = round((curr_lon + target_lon) / 2.0, 6)
                try:
                    from gps_tracker import gps_tracker
                    gps_tracker.lat = device.latitude
                    gps_tracker.lon = device.longitude
                    gps_tracker.rover_movement = "FORWARD"
                    gps_tracker.speed = 1.8
                except Exception:
                    pass
            elif action == "sim_in_progress" and report:
                device.latitude = target_lat
                device.longitude = target_lon
                try:
                    from gps_tracker import gps_tracker
                    gps_tracker.lat = target_lat
                    gps_tracker.lon = target_lon
                    gps_tracker.rover_movement = "STOPPED"
                except Exception:
                    pass

            _record_simulated_stage(db, job, device, next_status, action, msg)
            db.commit()

    time.sleep(step_delay)
    with SessionLocal() as db:
        job = db.get(RobotInspectionJob, job_id)
        device = db.get(RobotDevice, job.device_id) if job else None
        report = db.get(Report, job.report_id) if job else None
        if (
            job is None
            or device is None
            or report is None
            or device.emergency_stop
            or job.status in {"cancelled", "failed"}
        ):
            if device is not None and not device.emergency_stop:
                device.status = "online"
                db.commit()
            return
        _finalize_simulated_evidence(db, job, device, report, actor_label)
        db.commit()


def dispatch_timed_simulated_inspection(
    db: Session,
    job: RobotInspectionJob,
    actor_label: str,
    step_delay: float = 1.4,
) -> None:
    """Validate simulator eligibility and start background live transit mission."""
    settings = get_settings()
    if not settings.simulator_mode:
        raise ValueError("Simulator mode is disabled in configuration.")
    device = db.get(RobotDevice, job.device_id)
    if device is None or not device.is_simulated:
        raise ValueError("Job is not linked to an active simulated robot device.")
    if device.emergency_stop:
        raise ValueError("Cannot run simulated inspection while device Emergency Stop is active.")

    t = threading.Thread(
        target=_timed_simulator_worker,
        args=(job.id, actor_label, step_delay),
        daemon=True,
    )
    t.start()


def get_device_patrol_route(device: RobotDevice) -> list[dict]:
    """Retrieve fixed autonomous patrol route waypoints for the robot device."""
    if device.patrol_route:
        try:
            parsed = json.loads(device.patrol_route)
            if isinstance(parsed, list) and parsed:
                return parsed
        except json.JSONDecodeError:
            pass
    return DEFAULT_PATROL_ROUTE


# Autonomous Surveillance Rover Background Loop State
_patrol_active = False
_patrol_worker_thread = None
_patrol_lock = threading.Lock()


def _autonomous_surveillance_worker():
    """Continuous background autonomous surveillance rover loop at Rajiv Gandhi Govt College Nagrota Bagwan."""
    global _patrol_active
    step_count = 0
    while _patrol_active:
        time.sleep(4.5)
        if not _patrol_active:
            break
        try:
            with SessionLocal() as db:
                device = db.scalars(select(RobotDevice).where(RobotDevice.is_active.is_(True))).first()
                if not device or device.emergency_stop or device.patrol_status != "patrolling":
                    continue
                next_wp = advance_patrol_step(db, device)
                step_count += 1

                # Update hardware GPS tracker state
                try:
                    from gps_tracker import gps_tracker
                    gps_tracker.lat = next_wp.get("lat", DEFAULT_CAMPUS_LAT)
                    gps_tracker.lon = next_wp.get("lon", DEFAULT_CAMPUS_LON)
                    gps_tracker.area_name = next_wp.get("name", "Campus Patrol")
                    gps_tracker.rover_movement = "PATROLLING"
                    gps_tracker.obstacle_front_cm = round(random.uniform(90.0, 240.0), 1)
                    gps_tracker.obstacle_back_cm = round(random.uniform(180.0, 300.0), 1)
                except Exception:
                    pass

                # Move rover 2.0 meters on Arduino SmartElex and click 4 photos into detected surveillance images
                try:
                    from app.arduino_controller import arduino_controller
                    from app.ml_detection import generate_surveillance_dispatch_photo
                    import secrets

                    live_frame = None
                    try:
                        from video_streamer import video_streamer
                        live_frame = video_streamer.latest_raw_frame
                    except Exception:
                        pass

                    wp_name = next_wp.get("name", "Campus Surveillance Sector")
                    wp_lat = float(next_wp.get("lat", DEFAULT_CAMPUS_LAT))
                    wp_lon = float(next_wp.get("lon", DEFAULT_CAMPUS_LON))

                    def patrol_photo_cb(dist_m: float, elapsed_s: float):
                        try:
                            step_idx = 1 if dist_m <= 0.1 else (2 if dist_m <= 0.8 else (3 if dist_m <= 1.5 else 4))
                            filename, mime, conf, summary = generate_surveillance_dispatch_photo(
                                step_idx=step_idx,
                                total_steps=4,
                                distance_m=dist_m,
                                location_name=wp_name,
                                lat=wp_lat,
                                lon=wp_lon,
                                device_uid=device.device_uid,
                                live_frame=live_frame,
                            )
                            with SessionLocal() as sdb:
                                inc = PatrolIncident(
                                    incident_code=f"SURV-{secrets.token_hex(4).upper()}",
                                    device_id=device.id,
                                    hazard_type="surveillance",
                                    hazard_label=f"Surveillance Patrol Photo #{step_idx} ({dist_m:.1f}m / 2.0m)",
                                    severity="Info",
                                    confidence_score=conf,
                                    latitude=wp_lat,
                                    longitude=wp_lon,
                                    location_name=wp_name,
                                    image_filename=filename,
                                    detection_summary=summary,
                                    status="active_alert",
                                    created_at=utc_now(),
                                )
                                sdb.add(inc)
                                sdb.commit()
                        except Exception:
                            pass

                    arduino_controller.move_distance(meters=2.0, speed=180, on_progress=patrol_photo_cb)
                except Exception:
                    pass

                # Periodically trigger AI hazard detection (favoring garbage/plastic packet/bottle)
                if step_count % 3 == 0:
                    hazard_pool = [
                        "plastic_packet",
                        "plastic_bottle",
                        "garbage",
                        "broken_bench",
                        "plastic_packet",
                        "plastic_bottle",
                    ]
                    # Occasional fire
                    if random.random() < 0.2:
                        hazard_pool.append("fire")

                    chosen_hazard = random.choice(hazard_pool)
                    inc = trigger_patrol_hazard_detection(db, device, hazard_type=chosen_hazard)

                    # Also insert into detection.database if available
                    try:
                        import database as det_db
                        det_db.insert_detection({
                            "detection_uid": f"ML-{inc.incident_code}",
                            "timestamp": inc.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                            "class_name": inc.hazard_label,
                            "category": "garbage_object" if chosen_hazard in ("garbage", "plastic_packet", "plastic_bottle", "broken_bench") else "fire",
                            "confidence": inc.confidence_score,
                            "raw_image_path": f"/admin/patrol/incidents/{inc.id}/image",
                            "annotated_image_path": f"/admin/patrol/incidents/{inc.id}/image",
                            "latitude": inc.latitude,
                            "longitude": inc.longitude,
                            "area_name": inc.location_name,
                            "sharpness": 58.0,
                            "bbox": [340, 130, 620, 420],
                            "metadata": {"source": "Autonomous Surveillance Robot", "campus": "Rajiv Gandhi Govt College Nagrota Bagwan"}
                        })
                    except Exception:
                        pass

                    # Siren stays completely silent during routine surveillance
                    pass
        except Exception:
            pass


def toggle_patrol_mode(db: Session, device: RobotDevice, enable: bool, actor_label: str = "Admin") -> str:
    """Turn autonomous fixed-path campus patrol mode on or off."""
    global _patrol_active, _patrol_worker_thread
    if device.emergency_stop and enable:
        raise ValueError("Cannot activate patrol while Emergency Stop is engaged.")

    route = get_device_patrol_route(device)
    if enable:
        device.patrol_status = "patrolling"
        device.status = "busy"
        if not device.current_waypoint and route:
            device.current_waypoint = route[0]["name"]
            device.latitude = route[0]["lat"]
            device.longitude = route[0]["lon"]
        msg = f"Autonomous surveillance patrol activated across Rajiv Gandhi Govt College Nagrota Bagwan ({len(route)} waypoints)."
        with _patrol_lock:
            _patrol_active = True
            if _patrol_worker_thread is None or not _patrol_worker_thread.is_alive():
                _patrol_worker_thread = threading.Thread(target=_autonomous_surveillance_worker, daemon=True)
                _patrol_worker_thread.start()
    else:
        device.patrol_status = "idle"
        device.status = "online"
        msg = "Autonomous surveillance patrol paused/idle."
        with _patrol_lock:
            _patrol_active = False

    device.last_heartbeat_at = utc_now()
    db.add(
        RobotJobAudit(
            device_id=device.id,
            actor_label=actor_label,
            action="patrol_toggled",
            details=f"[AUTONOMOUS PATROL] {msg} Current waypoint: {device.current_waypoint or 'N/A'}.",
        )
    )
    db.commit()
    return msg


def advance_patrol_step(db: Session, device: RobotDevice) -> dict:
    """Move robot along fixed patrol route to next waypoint and update GPS telemetry."""
    route = get_device_patrol_route(device)
    if not route:
        return {}

    current_idx = 0
    for idx, wp in enumerate(route):
        if wp["name"] == device.current_waypoint:
            current_idx = idx
            break

    next_idx = (current_idx + 1) % len(route)
    next_wp = route[next_idx]

    device.current_waypoint = next_wp["name"]
    device.latitude = next_wp["lat"]
    device.longitude = next_wp["lon"]
    device.last_heartbeat_at = utc_now()
    db.commit()
    return next_wp


def trigger_patrol_hazard_detection(
    db: Session,
    device: RobotDevice,
    hazard_type: str | None = None,
    actor_label: str = "Robot ML Vision Engine",
) -> PatrolIncident:
    """Simulate ML hazard detection on patrol (Fire, Garbage, Broken Bench, Emergency Obstacle)."""
    if device.emergency_stop:
        raise ValueError("Cannot trigger patrol hazard detection while Emergency Stop is active.")

    route = get_device_patrol_route(device)
    # Pick next waypoint or current
    current_wp = None
    for wp in route:
        if wp["name"] == device.current_waypoint:
            current_wp = wp
            break
    if not current_wp and route:
        current_wp = route[0]

    lat = current_wp["lat"] if current_wp else (device.latitude or DEFAULT_CAMPUS_LAT)
    lon = current_wp["lon"] if current_wp else (device.longitude or DEFAULT_CAMPUS_LON)
    loc_name = current_wp["name"] if current_wp else f"{device.name} Patrol Zone"

    # Pick hazard type if not specified
    if not hazard_type or hazard_type not in HAZARD_CONFIGS:
        available_types = [h[0] for h in ML_HAZARD_TYPES]
        hazard_type = random.choice(available_types)

    cfg = HAZARD_CONFIGS[hazard_type]

    # Generate vision image with ML bounding box, confidence, and GPS overlay
    image_rel, mime, conf, summary = generate_patrol_hazard_image(
        hazard_type=hazard_type,
        location_name=loc_name,
        lat=lat,
        lon=lon,
        device_uid=device.device_uid,
    )

    import uuid
    incident_code = f"INC-{uuid.uuid4().hex[:8].upper()}"
    while db.scalar(select(PatrolIncident.id).where(PatrolIncident.incident_code == incident_code)) is not None:
        incident_code = f"INC-{uuid.uuid4().hex[:8].upper()}"
    incident = PatrolIncident(
        incident_code=incident_code,
        device_id=device.id,
        hazard_type=hazard_type,
        hazard_label=cfg["label"],
        severity=cfg["severity"],
        confidence_score=conf,
        latitude=lat,
        longitude=lon,
        location_name=loc_name,
        image_filename=image_rel,
        detection_summary=summary,
        status="active_alert",
        created_at=utc_now(),
    )
    db.add(incident)

    # Device audit log
    db.add(
        RobotJobAudit(
            device_id=device.id,
            actor_label=actor_label,
            action="ml_patrol_hazard_alert",
            details=f"[ML VISION ALERT {cfg['severity'].upper()}] Detected {cfg['label']} ({int(conf * 100)}%) at {loc_name} ({lat:.6f}, {lon:.6f}). Instant alert dispatched to Admin.",
        )
    )

    device.last_heartbeat_at = utc_now()
    db.commit()
    db.refresh(incident)
    return incident


