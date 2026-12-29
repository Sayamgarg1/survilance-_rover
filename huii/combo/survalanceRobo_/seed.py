"""Reset database and seed realistic CampusCare demo data (Admins, Students, Triage, Duplicate Groups, Robot Jobs)."""

from datetime import timedelta
import json
from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.config import BASE_DIR, get_settings
from app.constants import CAMPUS_BUILDINGS, CAMPUS_GPS_COORDINATES, DEFAULT_PATROL_ROUTE
from app.database import SessionLocal, engine
from app.models import (
    PatrolIncident,
    Report,
    ReportNote,
    ReportStatusHistory,
    RobotDevice,
    RobotInspectionJob,
    RobotJobAudit,
    User,
    utc_now,
)
from app.robot_simulator import run_simulated_inspection, trigger_patrol_hazard_detection
from app.security import hash_password, hash_token
from app.triage import analyze_report_text, assign_duplicate_group

DEMO_ADMIN_PASSWORD = "AdminCare!2026"
DEMO_STUDENT_PASSWORD = "StudentCare!2026"
DEMO_SIM_DEVICE_TOKEN = "demo-sim-token-campuscare-2026"
DEMO_PI_DEVICE_TOKEN = "demo-rpi-token-campuscare-2026"


def reset_database() -> None:
    """Drop existing SQLite files and re-apply Alembic migrations cleanly."""
    engine.dispose()
    settings = get_settings()

    if settings.database_url.startswith("sqlite:///"):
        raw_path = settings.database_url.replace("sqlite:///", "", 1)
        db_path = Path(raw_path)
        if not db_path.is_absolute():
            db_path = (BASE_DIR / db_path).resolve()
        if db_path.exists():
            db_path.unlink()

    if settings.upload_dir.exists():
        for item in settings.upload_dir.rglob("*"):
            if item.is_file():
                item.unlink()

    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    (settings.upload_dir / "evidence").mkdir(parents=True, exist_ok=True)

    alembic_cfg = Config(str(BASE_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
    command.upgrade(alembic_cfg, "head")


def seed_all() -> None:
    """Populate 2 admins, 8 students/faculty, 25 complaints, 3 duplicate groups, and 3 robot jobs."""
    reset_database()
    settings = get_settings()
    domain = settings.college_email_domain
    now = utc_now()

    admins_spec = [
        ("admin@{}".format(domain), "Dr. Priya Nair", True, "CMP-ADM001"),
        ("facilities.admin@{}".format(domain), "Marcus Vance", False, "CMP-ADM002"),
    ]

    students_spec = [
        ("aarav.sharma@{}".format(domain), "Aarav Sharma", "student", "CMP-104A2B"),
        ("maya.lin@{}".format(domain), "Maya Lin", "student", "CMP-208C4D"),
        ("liam.oconnor@{}".format(domain), "Liam O'Connor", "student", "CMP-312E6F"),
        ("zara.khan@{}".format(domain), "Zara Khan", "student", "CMP-416A8B"),
        ("noah.patel@{}".format(domain), "Noah Patel", "student", "CMP-520C0D"),
        ("elena.rostova@{}".format(domain), "Elena Rostova", "student", "CMP-624E2F"),
        ("prof.david.kim@{}".format(domain), "Prof. David Kim", "faculty", "CMP-728A4B"),
        ("dr.ananya.rao@{}".format(domain), "Dr. Ananya Rao", "faculty", "CMP-832C6D"),
    ]

    # 25 realistic complaints/suggestions across categories, buildings, statuses, plus 3 TF-IDF duplicate clusters
    reports_spec = [
        (0, "complaint", "safety", "Science & Engineering Wing", "2nd Floor", "Chemistry Lab 204", None, "Awaiting Inspection", 1,
         "Strong burning smell and sparks noticed near the fume hood electric power socket in Chemistry Lab 204."),
        (1, "complaint", "infrastructure", "Science & Engineering Wing", "2nd Floor", "Chemistry Lab 204 Panel", None, "Under Review", 2,
         "Sparks and burning smell from the fume hood electric power socket inside Chemistry Lab 204."),
        (2, "complaint", "safety", "Science & Engineering Wing", "2nd Floor", "Chemistry Lab 204 Corridor", None, "Submitted", 0,
         "Exposed electric socket wiring and burning smell outside Chemistry Lab 204."),
        (3, "complaint", "sanitation", "Student Hostel North", "1st Floor", "Washroom Block B", None, "In Progress", 3,
         "Continuous water pipe leak above the washroom sinks causing slippery floor tiles."),
        (4, "complaint", "sanitation", "Student Hostel North", "1st Floor", "Washroom Block B", None, "Under Review", 2,
         "Water pipe leak soaking the washroom sinks and floor tiles in Hostel North."),
        (5, "complaint", "infrastructure", "Central Library", "3rd Floor", "Quiet Study Zone East", None, "Submitted", 4,
         "Three study table power strips are dead and overhead LED panel flickers constantly."),
        (6, "complaint", "academics", "Main Academic Block", "1st Floor", "Lecture Hall 102", None, "Resolved", 9,
         "Projector HDMI port is loose and audio echoes severely during morning lectures."),
        (7, "suggestion", "academics", "Main Academic Block", "2nd Floor", "Seminar Room 210", None, "Under Review", 5,
         "Add dual whiteboard markers and a backup USB-C display cable for guest seminars."),
        (0, "complaint", "accessibility", "Central Library", "Ground Floor", "Main Entrance Ramp", None, "In Progress", 6,
         "Automatic door opener button at the accessible main entrance ramp fails to trigger reliably."),
        (1, "complaint", "accessibility", "Central Library", "Ground Floor", "Main Entrance Ramp", None, "Submitted", 1,
         "Automatic accessible main entrance ramp door opener button sticks and fails to trigger."),
        (2, "complaint", "safety", "Student Hostel South", "Ground Floor", "Bicycle Bay Gate", None, "Awaiting Inspection", 2,
         "Emergency exit gate lock is jammed and exterior floodlight has been out for three nights."),
        (3, "complaint", "sanitation", "Cafeteria & Student Center", "Ground Floor", "Dish Return Counter", None, "Resolved", 11,
         "Overflowing food waste bins near the dish return line attract flies during lunch hours."),
        (4, "suggestion", "student services", "Cafeteria & Student Center", "1st Floor", "Counseling & Aid Desk", None, "Submitted", 3,
         "Extend evening advising drop-in hours until 7 PM during midterms and finals week."),
        (5, "complaint", "infrastructure", "Sports Complex", "Basement", "Locker Room Corridor", None, "In Progress", 7,
         "Ventilation exhaust fan has stopped working, leaving humidity high throughout the locker corridor."),
        (6, "complaint", "student services", "Administration Building", "Ground Floor", "Registrar Counter 3", "Marcus Vance", "Under Review", 4,
         "Transcript verification requests submitted online showed no status update for ten days after desk handoff."),
        (7, "complaint", "safety", "Main Academic Block", "3rd Floor", "North Stairwell", None, "Awaiting Inspection", 1,
         "Loose handrail bracket on the 3rd floor stairwell landing and a cracked step nosing."),
        (0, "suggestion", "other", "Sports Complex", "Outdoor / Courtyard", "Track Perimeter", None, "Submitted", 8,
         "Install two shaded water bottle refill stations near the outdoor running track bleachers."),
        (1, "complaint", "infrastructure", "Student Hostel South", "4th Floor", "Room 412 Hallway", None, "Resolved", 14,
         "Rainwater seeping through the hallway window seal during heavy storms."),
        (2, "complaint", "accessibility", "Main Academic Block", "2nd Floor", "Elevator A", None, "In Progress", 3,
         "Elevator braille plate on floor 2 button is detached and voice floor announcement is muted."),
        (3, "complaint", "sanitation", "Science & Engineering Wing", "Ground Floor", "Restroom near Lobby", None, "Resolved", 12,
         "Soap dispensers empty and broken latch on the corner stall door."),
        (4, "complaint", "other", "Student Hostel North", "Outdoor / Courtyard", "East Parking Lot", None, "Rejected", 10,
         "Requesting reserved private parking spots for first-year residents near the hostel porch."),
        (5, "suggestion", "infrastructure", "Central Library", "2nd Floor", "Group Pod C", None, "Submitted", 5,
         "Add acoustic foam panels inside Group Pod C to reduce sound bleed into quiet desks."),
        (6, "complaint", "academics", "Science & Engineering Wing", "1st Floor", "CAD Lab 108", None, "In Progress", 6,
         "Four workstations fail to mount network home drives during scheduled lab exams."),
        (7, "complaint", "safety", "Cafeteria & Student Center", "Outdoor / Courtyard", "Loading Alley", None, "Under Review", 2,
         "Delivery vans reverse through student walkway without mirrors or speed bumps at dusk."),
        (0, "complaint", "student services", "Administration Building", "1st Floor", "ID Card Office", None, "Resolved", 15,
         "Replacement smartcard printer jammed repeatedly, delaying student hostel access activation."),
    ]

    with SessionLocal() as db:
        admins: list[User] = []
        for email, name, is_super, anon in admins_spec:
            u = User(
                email=email,
                full_name=name,
                role="admin",
                affiliation="student",
                is_superadmin=is_super,
                is_verified=True,
                anon_id=anon,
                password_hash=hash_password(DEMO_ADMIN_PASSWORD),
                created_at=now - timedelta(days=30),
            )
            db.add(u)
            admins.append(u)

        students: list[User] = []
        for email, name, affil, anon in students_spec:
            u = User(
                email=email,
                full_name=name,
                role="student",
                affiliation=affil,
                is_superadmin=False,
                is_verified=True,
                anon_id=anon,
                password_hash=hash_password(DEMO_STUDENT_PASSWORD),
                created_at=now - timedelta(days=20),
            )
            db.add(u)
            students.append(u)

        db.flush()
        primary_admin = admins[0]
        created_reports: list[Report] = []

        for idx, spec in enumerate(reports_spec, start=1):
            s_idx, r_type, cat, building, floor, loc, about, final_status, days_ago, desc = spec
            author = students[s_idx]
            created_ts = now - timedelta(days=days_ago, hours=(idx % 7) + 1)
            triage = analyze_report_text(desc, r_type)
            coords = CAMPUS_GPS_COORDINATES.get(building, (32.086200, 76.354000))

            report = Report(
                reference_code=f"CC-2026-{idx:04d}",
                user_id=author.id,
                report_type=r_type,
                category=cat,
                description=desc,
                building=building,
                floor=floor,
                location_text=loc,
                about=about,
                latitude=coords[0],
                longitude=coords[1],
                gps_accuracy=2.5,
                privacy_acknowledged=True,
                status=final_status,
                priority=triage["recommended_priority"],
                recommended_category=triage["recommended_category"],
                recommendation_confidence=triage["confidence"],
                recommended_urgent=triage["recommended_urgent"],
                urgency_reason=triage["urgency_reason"],
                assigned_to="Campus Safety" if cat == "safety" else ("Facilities Team" if cat == "infrastructure" else None),
                created_at=created_ts,
                updated_at=created_ts,
            )
            db.add(report)
            db.flush()
            assign_duplicate_group(db, report)
            created_reports.append(report)

            transitions = ["Submitted"]
            if final_status == "Under Review":
                transitions.append("Under Review")
            elif final_status == "In Progress":
                transitions.extend(["Under Review", "In Progress"])
            elif final_status == "Awaiting Inspection":
                transitions.extend(["Under Review", "Awaiting Inspection"])
            elif final_status == "Resolved":
                transitions.extend(["Under Review", "In Progress", "Resolved"])
            elif final_status == "Rejected":
                transitions.extend(["Under Review", "Rejected"])

            prev = None
            last_ts = created_ts
            for step_idx, st in enumerate(transitions):
                step_ts = created_ts + timedelta(hours=step_idx * 6)
                last_ts = step_ts
                is_initial = prev is None
                db.add(
                    ReportStatusHistory(
                        report_id=report.id,
                        old_status=prev,
                        new_status=st,
                        changed_by_user_id=author.id if is_initial else primary_admin.id,
                        changed_by_role_label="Reporter" if is_initial else "CampusCare Review Staff",
                        note=(
                            "Initial report logged via CampusCare portal."
                            if is_initial
                            else f"Status updated to {st} during review."
                        ),
                        changed_at=step_ts,
                    )
                )
                prev = st
            report.updated_at = last_ts

        # Add a sample public update & private admin note on first report
        db.add(
            ReportNote(
                report_id=created_reports[0].id,
                author_user_id=primary_admin.id,
                author_label="CampusCare Review Team",
                is_public=True,
                body="Safety team notified; stationary camera inspection scheduled for Chemistry Lab 204.",
                created_at=now - timedelta(hours=4),
            )
        )
        db.add(
            ReportNote(
                report_id=created_reports[0].id,
                author_user_id=primary_admin.id,
                author_label=f"Admin ({primary_admin.anon_id})",
                is_public=False,
                body="Internal note: coordinate electrical breaker check with campus maintenance supervisor.",
                created_at=now - timedelta(hours=3),
            )
        )

        # Seed Robot Devices (1 Simulator + 1 Hardware Pi Unit)
        sim_device = RobotDevice(
            device_uid="RPI-SIM-01",
            name="CampusCare Rover 01 (Simulator)",
            token_hash=hash_token(DEMO_SIM_DEVICE_TOKEN),
            supported_buildings=json.dumps(list(CAMPUS_BUILDINGS)),
            is_active=True,
            is_simulated=True,
            status="busy",
            emergency_stop=False,
            last_heartbeat_at=now,
            latitude=32.086200,
            longitude=76.353800,
            patrol_status="patrolling",
            current_waypoint="Academic Wing Pathway",
            patrol_route=json.dumps(DEFAULT_PATROL_ROUTE),
        )
        pi_device = RobotDevice(
            device_uid="RPI-PI-01",
            name="CampusCare Pi Camera Unit 01",
            token_hash=hash_token(DEMO_PI_DEVICE_TOKEN),
            supported_buildings=json.dumps(list(CAMPUS_BUILDINGS)),
            is_active=True,
            is_simulated=False,
            status="offline",
            emergency_stop=False,
            last_heartbeat_at=None,
        )
        db.add_all([sim_device, pi_device])
        db.flush()

        # Seed 3 Robot Inspection Jobs:
        # Job 1: Simulated evidence uploaded & awaiting human review ("Evidence received, review required")
        job1 = RobotInspectionJob(
            job_code="JOB-2026-0001",
            report_id=created_reports[0].id,
            device_id=sim_device.id,
            requested_by_admin_id=primary_admin.id,
            attempt_number=1,
            status="queued",
            instructions="Capture 2 still photos of Chemistry Lab 204 fume hood socket panel.",
            is_simulated=True,
            expires_at=now + timedelta(hours=4),
        )
        # Job 2: Simulated inspection already human-reviewed (confirmed)
        job2 = RobotInspectionJob(
            job_code="JOB-2026-0002",
            report_id=created_reports[10].id,
            device_id=sim_device.id,
            requested_by_admin_id=primary_admin.id,
            attempt_number=1,
            status="queued",
            instructions="Photograph Hostel South Bicycle Bay Gate latch and exterior light fixture.",
            is_simulated=True,
            expires_at=now + timedelta(hours=4),
        )
        # Job 3: Queued inspection job waiting for simulator or Pi client pickup
        job3 = RobotInspectionJob(
            job_code="JOB-2026-0003",
            report_id=created_reports[15].id,
            device_id=sim_device.id,
            requested_by_admin_id=primary_admin.id,
            attempt_number=1,
            status="queued",
            instructions="Verify Main Academic Block 3rd Floor North Stairwell handrail bracket.",
            is_simulated=True,
            expires_at=now + timedelta(hours=6),
        )
        db.add_all([job1, job2, job3])
        db.flush()

        for j in (job1, job2, job3):
            db.add(
                RobotJobAudit(
                    job_id=j.id,
                    device_id=sim_device.id,
                    actor_user_id=primary_admin.id,
                    actor_label=f"Admin ({primary_admin.anon_id})",
                    action="job_requested",
                    details=f"Seeded inspection job {j.job_code}.",
                )
            )
        db.commit()

        # Generate simulated evidence for Job 1 & Job 2
        run_simulated_inspection(db, job1, f"Admin ({primary_admin.anon_id})")
        run_simulated_inspection(db, job2, f"Admin ({primary_admin.anon_id})")

        # Seed initial active ML hazard detection incidents on autonomous patrol
        for h_type in ["fire", "plastic_packet", "plastic_bottle", "garbage", "broken_bench"]:
            trigger_patrol_hazard_detection(
                db,
                sim_device,
                hazard_type=h_type,
                actor_label="Autonomous Robot ML Vision",
            )

        job2.review_outcome = "confirmed"
        job2.review_notes = "Human review confirmed jammed gate latch and unlit exterior floodlight."
        job2.reviewed_by_admin_id = primary_admin.id
        job2.reviewed_at = utc_now()
        db.add(
            RobotJobAudit(
                job_id=job2.id,
                device_id=sim_device.id,
                actor_user_id=primary_admin.id,
                actor_label=f"Admin ({primary_admin.anon_id})",
                action="human_evidence_reviewed",
                details="Human outcome recorded: confirmed.",
            )
        )
        db.commit()

        total_reports = db.execute(text("SELECT COUNT(*) FROM reports")).scalar_one()
        total_groups = db.execute(text("SELECT COUNT(*) FROM duplicate_groups")).scalar_one()
        total_jobs = db.execute(text("SELECT COUNT(*) FROM robot_inspection_jobs")).scalar_one()

    print("\n=== CampusCare Database Reset & Seeded ===")
    print(f"Seeded: 2 admins, {len(students_spec)} students/faculty, {total_reports} reports, "
          f"{total_groups} duplicate groups, {total_jobs} robot jobs")
    print("\nDemo Credentials:")
    print(f"  Superadmin (use /admin/login) : admin@{domain} / {DEMO_ADMIN_PASSWORD}")
    print(f"  Admin      (use /admin/login) : facilities.admin@{domain} / {DEMO_ADMIN_PASSWORD}")
    print(f"  Student 1  (use /login)       : aarav.sharma@{domain} / {DEMO_STUDENT_PASSWORD}")
    print(f"  Student 2  (use /login)       : maya.lin@{domain} / {DEMO_STUDENT_PASSWORD}")
    print(f"  Faculty    (use /login)       : prof.david.kim@{domain} / {DEMO_STUDENT_PASSWORD}")
    print("\nRobot Device Tokens (for robot_client/client.py):")
    print(f"  RPI-PI-01 (Physical Pi)       : {DEMO_PI_DEVICE_TOKEN}")
    print(f"  RPI-SIM-01 (Simulator Unit)   : {DEMO_SIM_DEVICE_TOKEN}")
    print("===========================================\n")


if __name__ == "__main__":
    seed_all()
