"""End-to-end tests for separate portals, triage, conflict rule, reveal audit, Pi API, simulator & human review."""

import io
import json
import re

from fastapi.testclient import TestClient
from PIL import Image

from app.constants import CAMPUS_BUILDINGS
from app.database import SessionLocal
from app.main import app
from app.models import IdentityRevealAudit, Report, RobotDevice, RobotInspectionJob
from app.security import hash_token
from manage import create_admin


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "CSRF token hidden input not found"
    return match.group(1)


def _register_verify_login_student(client: TestClient, capsys, email: str, name: str) -> None:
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
    v = client.post("/verify", data={"email": email, "code": otp, "csrf_token": v_csrf}, follow_redirects=False)
    assert v.status_code == 303

    l_page = client.get("/login")
    l_csrf = _extract_csrf(l_page.text)
    login_r = client.post(
        "/login",
        data={"email": email, "password": "Password123!", "csrf_token": l_csrf},
        follow_redirects=False,
    )
    assert login_r.status_code == 303
    assert login_r.headers["location"] == "/my-reports"


def _login_admin(client: TestClient, email: str, password: str) -> None:
    page = client.get("/admin/login")
    assert page.status_code == 200
    csrf = _extract_csrf(page.text)
    resp = client.post(
        "/admin/login",
        data={"email": email, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/admin"


def _make_jpeg_bytes() -> bytes:
    img = Image.new("RGB", (64, 64), color=(50, 140, 220))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_end_to_end_student_admin_robot_pipeline(capsys):
    # Provision 1 superadmin and 1 standard admin
    assert create_admin("e2e.super@college.edu", "Super Priya", "AdminPass123!", is_superadmin=True) == 0
    assert create_admin("e2e.staff@college.edu", "Marcus Conflicted", "AdminPass123!", is_superadmin=False) == 0

    with TestClient(app) as stu_client, TestClient(app) as adm_client, TestClient(app) as staff_client:
        # 1. Student registers, verifies, signs in
        _register_verify_login_student(stu_client, capsys, "e2e.student@college.edu", "E2E Student RealName")

        # Student cannot sign in via /admin/login or visit /admin
        adm_login_page = stu_client.get("/admin/login")
        # Wait: logged-in student visiting /admin/login redirects to /my-reports; check fresh client
        with TestClient(app) as fresh_client:
            p = fresh_client.get("/admin/login")
            c = _extract_csrf(p.text)
            bad_adm = fresh_client.post(
                "/admin/login",
                data={"email": "e2e.student@college.edu", "password": "Password123!", "csrf_token": c},
            )
            assert bad_adm.status_code == 403

        assert stu_client.get("/admin").status_code == 403

        # 2. Student submits urgent complaint (triggers keyword triage)
        sub_page = stu_client.get("/reports/new")
        sub_csrf = _extract_csrf(sub_page.text)
        sub_resp = stu_client.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "safety",
                "building": "Science & Engineering Wing",
                "floor": "2nd Floor",
                "location_text": "Lab 204",
                "about": "",
                "description": "Electric outlet emitting sparks and burning smell near Lab 204.",
                "privacy_notice": "on",
                "csrf_token": sub_csrf,
            },
            follow_redirects=False,
        )
        assert sub_resp.status_code == 303
        report_id = int(sub_resp.headers["location"].split("?")[0].rsplit("/", 1)[-1])

        # 3. Student edits report while still Submitted
        edit_page = stu_client.get(f"/reports/{report_id}/edit")
        assert edit_page.status_code == 200
        edit_csrf = _extract_csrf(edit_page.text)
        edit_resp = stu_client.post(
            f"/reports/{report_id}/edit",
            data={
                "report_type": "complaint",
                "category": "safety",
                "building": "Science & Engineering Wing",
                "floor": "2nd Floor",
                "location_text": "Lab 204 Bench B",
                "about": "",
                "description": "Electric outlet emitting sparks and burning smell near Lab 204 Bench B.",
                "privacy_notice": "on",
                "csrf_token": edit_csrf,
            },
            follow_redirects=False,
        )
        assert edit_resp.status_code == 303

        # 4. Admin signs in at /admin/login; cannot call student submission route
        _login_admin(adm_client, "e2e.super@college.edu", "AdminPass123!")
        _login_admin(staff_client, "e2e.staff@college.edu", "AdminPass123!")

        assert adm_client.get("/my-reports").status_code == 403
        assert staff_client.get("/admin/manage").status_code == 403

        # Admin sees anonymised ID, NOT student real name or email by default
        adm_detail = adm_client.get(f"/admin/reports/{report_id}")
        assert adm_detail.status_code == 200
        assert "E2E Student RealName" not in adm_detail.text
        assert "e2e.student@college.edu" not in adm_detail.text
        assert "Recommendation" in adm_detail.text
        assert "Urgent" in adm_detail.text

        # 5. Admin updates status to In Progress + adds public note & private internal note
        adm_csrf = _extract_csrf(adm_detail.text)
        upd_pub = adm_client.post(
            f"/admin/reports/{report_id}/update",
            data={
                "new_status": "In Progress",
                "category": "safety",
                "priority": "Urgent",
                "assigned_to": "Campus Safety",
                "duplicate_group_id": "none",
                "note_body": "Public Update: Electrician team dispatched to Lab 204.",
                "note_visibility": "public",
                "csrf_token": adm_csrf,
            },
            follow_redirects=False,
        )
        assert upd_pub.status_code == 303

        upd_priv = adm_client.post(
            f"/admin/reports/{report_id}/update",
            data={
                "new_status": "In Progress",
                "category": "safety",
                "priority": "Urgent",
                "assigned_to": "Campus Safety",
                "duplicate_group_id": "none",
                "note_body": "SECRET INTERNAL ADMIN NOTE: check breaker logs.",
                "note_visibility": "internal",
                "csrf_token": adm_csrf,
            },
            follow_redirects=False,
        )
        assert upd_priv.status_code == 303

        # Once In Progress, student CANNOT edit or withdraw the report
        assert stu_client.get(f"/reports/{report_id}/edit").status_code == 403
        assert stu_client.post(f"/reports/{report_id}/withdraw", data={"csrf_token": sub_csrf}).status_code == 403

        # Student sees Public Update but NEVER Private Internal Admin Note
        stu_view = stu_client.get(f"/reports/{report_id}")
        assert stu_view.status_code == 200
        assert "Public Update: Electrician team dispatched" in stu_view.text
        assert "SECRET INTERNAL ADMIN NOTE" not in stu_view.text

        # 6. Identity reveal without reason is rejected; valid reason logs audit & reveals
        bad_reveal = adm_client.post(
            f"/admin/reports/{report_id}/reveal",
            data={"reason": "", "csrf_token": adm_csrf},
        )
        assert bad_reveal.status_code == 400
        assert "E2E Student RealName" not in bad_reveal.text

        good_reveal = adm_client.post(
            f"/admin/reports/{report_id}/reveal",
            data={"reason": "Need student keycard timestamp for safety follow-up", "csrf_token": adm_csrf},
        )
        assert good_reveal.status_code == 200
        assert "E2E Student RealName" in good_reveal.text
        assert "e2e.student@college.edu" in good_reveal.text
        with SessionLocal() as db:
            audits = db.query(IdentityRevealAudit).filter(IdentityRevealAudit.report_id == report_id).all()
            assert len(audits) == 1
            assert "keycard timestamp" in audits[0].reason

        # 7. Robot device auth & Pi inspection workflow
        # Invalid device token rejected
        assert adm_client.get("/api/robot/jobs/poll", headers={"Authorization": "Bearer invalid-token"}).status_code == 401

        raw_pi_token = "test-pi-secret-token-xyz"
        with SessionLocal() as db:
            pi_dev = RobotDevice(
                device_uid="RPI-E2E-01",
                name="E2E Pi Camera",
                token_hash=hash_token(raw_pi_token),
                supported_buildings=json.dumps(list(CAMPUS_BUILDINGS)),
                is_active=True,
                is_simulated=False,
                status="offline",
            )
            db.add(pi_dev)
            db.commit()
            db.refresh(pi_dev)
            pi_dev_id = pi_dev.id

        # Pi sends heartbeat -> becomes online
        hb = adm_client.post(
            "/api/robot/heartbeat",
            json={"status": "online"},
            headers={"Authorization": f"Bearer {raw_pi_token}"},
        )
        assert hb.status_code == 200
        assert hb.json()["emergency_stop"] is False

        # Admin dispatches inspection job for that report
        disp = adm_client.post(
            f"/admin/reports/{report_id}/robot-inspect",
            data={
                "device_id": str(pi_dev_id),
                "instructions": "Inspect Lab 204 outlet",
                "csrf_token": adm_csrf,
            },
            follow_redirects=False,
        )
        assert disp.status_code == 303

        # Pi polls job (contains exact target location, zero student PII present)
        poll = adm_client.get("/api/robot/jobs/poll", headers={"Authorization": f"Bearer {raw_pi_token}"})
        assert poll.status_code == 200
        job_data = poll.json()["job"]
        assert job_data is not None
        assert job_data["building"] == "Science & Engineering Wing"
        assert job_data["floor"] == "2nd Floor"
        assert job_data["location_text"] == "Lab 204 Bench B"
        assert "Lab 204 Bench B" in job_data["exact_location"]
        assert "E2E Student RealName" not in json.dumps(job_data)
        assert "e2e.student@college.edu" not in json.dumps(job_data)
        job_id = job_data["id"]

        # Pi updates status accepted -> travelling -> in_progress -> uploads still image
        assert (
            adm_client.post(
                f"/api/robot/jobs/{job_id}/status",
                json={"status": "accepted"},
                headers={"Authorization": f"Bearer {raw_pi_token}"},
            ).status_code
            == 200
        )
        assert (
            adm_client.post(
                f"/api/robot/jobs/{job_id}/status",
                json={"status": "travelling", "device_notes": "Moving to Chemistry Lab 204"},
                headers={"Authorization": f"Bearer {raw_pi_token}"},
            ).status_code
            == 200
        )
        # Student sees travelling summary safely, never admin status polling endpoint
        stu_trav = stu_client.get(f"/reports/{report_id}")
        assert "Travelling to Exact Location" in stu_trav.text
        assert stu_client.get(f"/admin/reports/{report_id}/robot-status").status_code == 403

        assert (
            adm_client.post(
                f"/api/robot/jobs/{job_id}/status",
                json={"status": "in_progress"},
                headers={"Authorization": f"Bearer {raw_pi_token}"},
            ).status_code
            == 200
        )

        # Wrong-type robot upload rejected
        bad_ev = adm_client.post(
            f"/api/robot/jobs/{job_id}/evidence",
            files=[("images", ("bad.txt", b"not-an-image", "text/plain"))],
            headers={"Authorization": f"Bearer {raw_pi_token}"},
        )
        assert bad_ev.status_code == 400

        # Valid JPG upload succeeds
        good_ev = adm_client.post(
            f"/api/robot/jobs/{job_id}/evidence",
            files=[("images", ("frame1.jpg", _make_jpeg_bytes(), "image/jpeg"))],
            data={"device_notes": "Captured 1 still frame of socket burn mark."},
            headers={"Authorization": f"Bearer {raw_pi_token}"},
        )
        assert good_ev.status_code == 200
        assert good_ev.json()["status"] == "evidence_uploaded"

        # Admin sees "Evidence received, review required", live status poll, reviews evidence, records human outcome
        status_poll = adm_client.get(f"/admin/reports/{report_id}/robot-status")
        assert status_poll.status_code == 200
        assert status_poll.json()["jobs"][-1]["status"] == "evidence_uploaded"
        assert status_poll.json()["jobs"][-1]["evidence_count"] == 1
        adm_review_view = adm_client.get(f"/admin/reports/{report_id}")
        assert "Evidence received, review required" in adm_review_view.text
        rev_resp = adm_client.post(
            f"/admin/robot-jobs/{job_id}/review",
            data={
                "outcome": "confirmed",
                "review_notes": "Scorched outlet visible in still capture.",
                "public_summary": "Inspection completed; repair crew confirmed scorched socket.",
                "csrf_token": adm_csrf,
            },
            follow_redirects=False,
        )
        assert rev_resp.status_code == 303

        # Student sees safe outcome update, still zero private admin notes
        stu_final = stu_client.get(f"/reports/{report_id}")
        assert "Issue Confirmed" in stu_final.text
        assert "Inspection completed; repair crew confirmed" in stu_final.text
        assert "SECRET INTERNAL ADMIN NOTE" not in stu_final.text


def test_conflict_rule_simulator_emergency_stop_and_withdraw(capsys):
    with TestClient(app) as stu_client, TestClient(app) as super_client, TestClient(app) as conflict_client:
        _register_verify_login_student(stu_client, capsys, "conflict.stu@college.edu", "Conflict Reporter")
        _login_admin(super_client, "e2e.super@college.edu", "AdminPass123!")
        _login_admin(conflict_client, "e2e.staff@college.edu", "AdminPass123!")

        # Submit report naming "Marcus Conflicted" in about field
        sub_page = stu_client.get("/reports/new")
        stu_csrf = _extract_csrf(sub_page.text)
        r = stu_client.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "student services",
                "building": "Administration Building",
                "floor": "1st Floor",
                "location_text": "Counter 2",
                "about": "Marcus Conflicted",
                "description": "Delayed response from Marcus Conflicted regarding fee waiver desk.",
                "privacy_notice": "on",
                "csrf_token": stu_csrf,
            },
            follow_redirects=False,
        )
        assert r.status_code == 303
        conflicted_id = int(r.headers["location"].split("?")[0].rsplit("/", 1)[-1])

        # Conflicted admin CANNOT see it in /admin or open /admin/reports/{id}
        conf_dash = conflict_client.get("/admin")
        assert "Delayed response from Marcus Conflicted" not in conf_dash.text
        assert conflict_client.get(f"/admin/reports/{conflicted_id}").status_code == 403

        # Non-conflicted superadmin CAN view it
        assert super_client.get(f"/admin/reports/{conflicted_id}").status_code == 200

        # Student withdraws report cleanly while still Submitted
        w_resp = stu_client.post(
            f"/reports/{conflicted_id}/withdraw",
            data={"csrf_token": stu_csrf},
            follow_redirects=False,
        )
        assert w_resp.status_code == 303
        with SessionLocal() as db:
            rep = db.get(Report, conflicted_id)
            assert rep.is_withdrawn is True
            assert rep.status == "Rejected"

        # Simulator + Emergency Stop
        with SessionLocal() as db:
            sim_dev = RobotDevice(
                device_uid="RPI-SIM-TEST",
                name="Sim Rover Test",
                token_hash=hash_token("sim-test-token"),
                supported_buildings=json.dumps(list(CAMPUS_BUILDINGS)),
                is_active=True,
                is_simulated=True,
                status="online",
            )
            db.add(sim_dev)
            db.commit()
            db.refresh(sim_dev)
            sim_id = sim_dev.id

        sup_dash = super_client.get("/admin")
        sup_csrf = _extract_csrf(sup_dash.text)

        # Submit a 2nd report and run simulated inspection
        r2 = stu_client.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "safety",
                "building": "Central Library",
                "floor": "1st Floor",
                "location_text": "Stairs",
                "description": "Water leak near Central Library stairs causing slippery floor.",
                "privacy_notice": "on",
                "csrf_token": stu_csrf,
            },
            follow_redirects=False,
        )
        rep2_id = int(r2.headers["location"].split("?")[0].rsplit("/", 1)[-1])

        sim_run = super_client.post(
            f"/admin/reports/{rep2_id}/robot-inspect",
            data={
                "device_id": str(sim_id),
                "instructions": "Simulate inspection",
                "auto_simulate": "1",
                "csrf_token": sup_csrf,
            },
            follow_redirects=False,
        )
        assert sim_run.status_code == 303
        sim_view = super_client.get(f"/admin/reports/{rep2_id}")
        assert "SIMULATED ACTIVITY" in sim_view.text
        assert "Evidence received, review required" in sim_view.text

        # Trigger Emergency Stop -> active jobs cancelled & polling blocked
        estop = super_client.post(
            f"/admin/robot-devices/{sim_id}/emergency-stop",
            data={"csrf_token": sup_csrf},
            follow_redirects=False,
        )
        assert estop.status_code == 303
        hb_estop = super_client.post(
            "/api/robot/heartbeat",
            json={"status": "online"},
            headers={"Authorization": "Bearer sim-test-token"},
        )
        assert hb_estop.json()["emergency_stop"] is True

