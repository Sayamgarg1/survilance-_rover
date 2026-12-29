"""Tests for GPS coordinates, 360-degree inspection photos, and autonomous patrol with ML hazard detections."""

import json
import re
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.constants import CAMPUS_GPS_COORDINATES, DEFAULT_PATROL_ROUTE, ML_HAZARD_TYPES
from app.database import SessionLocal
from app.main import app
from app.models import PatrolIncident, Report, RobotDevice, RobotEvidenceImage, RobotInspectionJob
from app.security import hash_token
from manage import create_admin


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "CSRF token hidden input not found in form HTML"
    return match.group(1)


def _register_and_login_student(client: TestClient, capsys, email: str, name: str) -> None:
    reg_page = client.get("/register")
    csrf = _extract_csrf(reg_page.text)
    r = client.post(
        "/register",
        data={
            "full_name": name,
            "email": email,
            "affiliation": "student",
            "password": "Password123!",
            "confirm_password": "Password123!",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    otp = re.search(r"Code:\s*(\d{6})", capsys.readouterr().out).group(1)
    v_page = client.get(r.headers["location"])
    v_csrf = _extract_csrf(v_page.text)
    client.post("/verify", data={"email": email, "code": otp, "csrf_token": v_csrf}, follow_redirects=False)

    l_page = client.get("/login")
    l_csrf = _extract_csrf(l_page.text)
    client.post("/login", data={"email": email, "password": "Password123!", "csrf_token": l_csrf}, follow_redirects=False)


def _login_admin(client: TestClient, email: str, password: str) -> None:
    page = client.get("/admin/login")
    csrf = _extract_csrf(page.text)
    client.post("/admin/login", data={"email": email, "password": password, "csrf_token": csrf}, follow_redirects=False)


def test_gps_coordinates_submission_and_autofill(capsys):
    """Verify students can submit explicit GPS coordinates and that building coordinates auto-fill when omitted."""
    with TestClient(app) as client:
        _register_and_login_student(client, capsys, "gps.student@college.edu", "GPS Student")

        # 1. Submit with explicit custom GPS coordinates
        sub_page = client.get("/reports/new")
        csrf = _extract_csrf(sub_page.text)
        resp1 = client.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "infrastructure",
                "building": "Science & Engineering Wing",
                "floor": "2nd Floor",
                "location_text": "Physics Lab West",
                "latitude": "28.546789",
                "longitude": "77.193654",
                "gps_accuracy": "1.8",
                "description": "Flickering overhead emergency lights in Physics Lab West.",
                "privacy_notice": "on",
                "csrf_token": csrf,
            },
            follow_redirects=False,
        )
        assert resp1.status_code == 303
        r1_id = int(resp1.headers["location"].split("?")[0].rsplit("/", 1)[-1])

        # 2. Submit with empty GPS coordinates -> auto-fills from CAMPUS_GPS_COORDINATES
        sub_page2 = client.get("/reports/new")
        csrf2 = _extract_csrf(sub_page2.text)
        resp2 = client.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "sanitation",
                "building": "Central Library",
                "floor": "Ground Floor",
                "location_text": "Entry foyer",
                "latitude": "",
                "longitude": "",
                "gps_accuracy": "",
                "description": "Water dispenser leak causing slippery puddle at entry foyer.",
                "privacy_notice": "on",
                "csrf_token": csrf2,
            },
            follow_redirects=False,
        )
        assert resp2.status_code == 303
        r2_id = int(resp2.headers["location"].split("?")[0].rsplit("/", 1)[-1])

        with SessionLocal() as db:
            rep1 = db.get(Report, r1_id)
            assert rep1 is not None
            assert abs(rep1.latitude - 28.546789) < 0.00001
            assert abs(rep1.longitude - 77.193654) < 0.00001
            assert rep1.gps_accuracy == 1.8

            rep2 = db.get(Report, r2_id)
            assert rep2 is not None
            expected_lat, expected_lon = CAMPUS_GPS_COORDINATES["Central Library"]
            assert abs(rep2.latitude - expected_lat) < 0.0001
            assert abs(rep2.longitude - expected_lon) < 0.0001


def test_robot_dispatch_to_gps_and_360_photo_generation(capsys):
    """Verify admin dispatches robot to GPS coordinates and simulator generates 360 photo suite."""
    create_admin("admin.gps@college.edu", "Admin GPS", "AdminPass123!", is_superadmin=True)

    with TestClient(app) as stu_client, TestClient(app) as adm_client:
        _register_and_login_student(stu_client, capsys, "student.360@college.edu", "Student 360")
        _login_admin(adm_client, "admin.gps@college.edu", "AdminPass123!")

        # Create report with coordinates
        sub_page = stu_client.get("/reports/new")
        csrf = _extract_csrf(sub_page.text)
        resp = stu_client.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "safety",
                "building": "Science & Engineering Wing",
                "floor": "3rd Floor",
                "location_text": "Robotics Lab 301",
                "latitude": "28.546500",
                "longitude": "77.193500",
                "description": "Exposed high voltage wiring near robotics test bed.",
                "privacy_notice": "on",
                "csrf_token": csrf,
            },
            follow_redirects=False,
        )
        rep_id = int(resp.headers["location"].split("?")[0].rsplit("/", 1)[-1])

        # Register simulator device
        with SessionLocal() as db:
            sim_dev = RobotDevice(
                device_uid="RPI-SIM-360",
                name="360 Rover Unit",
                token_hash=hash_token("token-sim-360"),
                supported_buildings=json.dumps(["Science & Engineering Wing", "Central Library"]),
                is_active=True,
                is_simulated=True,
                status="online",
            )
            db.add(sim_dev)
            db.commit()
            db.refresh(sim_dev)
            dev_id = sim_dev.id

        # Admin opens report detail and sees GPS coordinates
        detail_view = adm_client.get(f"/admin/reports/{rep_id}")
        assert detail_view.status_code == 200
        assert "28.546500° N" in detail_view.text
        assert "77.193500° E" in detail_view.text
        adm_csrf = _extract_csrf(detail_view.text)

        # Admin dispatches robot with instant simulation
        dispatch_resp = adm_client.post(
            f"/admin/reports/{rep_id}/robot-inspect",
            data={
                "device_id": str(dev_id),
                "instructions": "Capture full 360 photo verification at Robotics Lab 301.",
                "auto_simulate": "1",
                "sim_mode": "instant",
                "csrf_token": adm_csrf,
            },
            follow_redirects=False,
        )
        assert dispatch_resp.status_code == 303

        # Verify 360 photo suite was created and attached to job
        with SessionLocal() as db:
            rep = db.get(Report, rep_id)
            assert len(rep.inspection_jobs) >= 1
            job = rep.inspection_jobs[0]
            assert job.status == "evidence_uploaded"
            assert len(job.evidence_images) == 5  # 0° N, 90° E, 180° S, 270° W, 360° Panorama

            angles = [img.view_angle for img in job.evidence_images]
            assert "0° North" in angles
            assert "90° East" in angles
            assert "180° South" in angles
            assert "270° West" in angles
            assert "360° Panoramic Scan" in angles

            for img in job.evidence_images:
                assert img.is_360 is True

        # Check admin report detail displays 360 photo viewer tabs
        after_disp = adm_client.get(f"/admin/reports/{rep_id}")
        assert after_disp.status_code == 200
        assert "360° Multi-Angle Inspection Photos" in after_disp.text
        assert "0° North" in after_disp.text
        assert "360° Panoramic Scan" in after_disp.text
        assert "Auto-Rotate 360°" in after_disp.text


def test_autonomous_patrol_toggle_ml_hazard_detection_and_alert():
    """Verify autonomous fixed-path patrol toggle, ML hazard detection, and instant admin alerting."""
    with TestClient(app) as adm_client:
        _login_admin(adm_client, "admin.gps@college.edu", "AdminPass123!")

        with SessionLocal() as db:
            patrol_dev = RobotDevice(
                device_uid="RPI-PATROL-01",
                name="Autonomous Patrol Unit",
                token_hash=hash_token("token-patrol-01"),
                supported_buildings=json.dumps(["Main Academic Block", "Central Library"]),
                is_active=True,
                is_simulated=True,
                status="online",
                patrol_status="idle",
                latitude=28.545800,
                longitude=77.192000,
                current_waypoint="Academic Quad Pathway",
                patrol_route=json.dumps(DEFAULT_PATROL_ROUTE),
            )
            db.add(patrol_dev)
            db.commit()
            db.refresh(patrol_dev)
            p_dev_id = patrol_dev.id

        dash = adm_client.get("/admin")
        adm_csrf = _extract_csrf(dash.text)

        # 1. Toggle patrol mode to START
        start_resp = adm_client.post(
            "/admin/patrol/toggle",
            data={"device_id": str(p_dev_id), "action": "start", "csrf_token": adm_csrf},
            follow_redirects=False,
        )
        assert start_resp.status_code == 303

        with SessionLocal() as db:
            dev = db.get(RobotDevice, p_dev_id)
            assert dev.patrol_status == "patrolling"

        # 2. Trigger ML Hazard Detection on patrol (e.g. Fire)
        hazard_resp = adm_client.post(
            "/admin/patrol/trigger-scan",
            data={"device_id": str(p_dev_id), "hazard_type": "fire", "csrf_token": adm_csrf},
            follow_redirects=False,
        )
        assert hazard_resp.status_code == 303

        # Verify PatrolIncident was created with active_alert status
        with SessionLocal() as db:
            incidents = list(
                db.scalars(
                    select(PatrolIncident)
                    .where(PatrolIncident.device_id == p_dev_id)
                    .order_by(PatrolIncident.created_at.desc())
                )
            )
            assert len(incidents) >= 1
            inc = incidents[0]
            assert inc.hazard_type == "fire"
            assert inc.status == "active_alert"
            assert inc.severity == "Critical"
            assert inc.confidence_score >= 0.85
            assert inc.image_filename != ""
            inc_id = inc.id

        # 3. Check /api/patrol/status endpoint returns active alert
        status_api = adm_client.get("/api/patrol/status")
        assert status_api.status_code == 200
        data = status_api.json()
        assert data["active_alerts_count"] >= 1
        found_alert = any(a["id"] == inc_id for a in data["active_alerts"])
        assert found_alert is True

        # 4. Check admin dashboard renders the alert banner
        dash_after = adm_client.get("/admin")
        assert "Active Autonomous Patrol ML Hazard Alerts" in dash_after.text
        assert "Active Fire / Smoke" in dash_after.text

        # 5. Acknowledge the alert
        ack_resp = adm_client.post(
            f"/admin/patrol/incidents/{inc_id}/ack",
            data={"action": "acknowledge", "csrf_token": adm_csrf},
            follow_redirects=False,
        )
        assert ack_resp.status_code == 303

        with SessionLocal() as db:
            inc_updated = db.get(PatrolIncident, inc_id)
            assert inc_updated.status == "acknowledged"
            assert inc_updated.acknowledged_at is not None

