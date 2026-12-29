"""Phase 1 core tests: auth, domain check, DEV OTP, CSRF, uploads (EXIF/type/size), privacy, rate limit."""

import io
import re

from fastapi.testclient import TestClient
from PIL import Image

from app.config import get_settings
from app.database import SessionLocal
from app.main import app
from app.models import Report, User
from manage import create_admin


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "CSRF token hidden input not found in form HTML"
    return match.group(1)


def _register_and_verify(client: TestClient, capsys, email: str, name: str, affiliation: str = "student") -> None:
    resp = client.get("/register")
    assert resp.status_code == 200
    csrf = _extract_csrf(resp.text)

    resp = client.post(
        "/register",
        data={
            "full_name": name,
            "email": email,
            "affiliation": affiliation,
            "password": "Password123!",
            "confirm_password": "Password123!",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"].startswith("/verify")

    captured = capsys.readouterr().out
    otp_match = re.search(r"Code:\s*(\d{6})", captured)
    assert otp_match, "Expected DEV MODE verification code in stdout"
    assert email not in captured, "Private user email must not be logged with OTP"
    otp_code = otp_match.group(1)

    verify_page = client.get(resp.headers["location"])
    assert verify_page.status_code == 200
    assert "DEV MODE" in verify_page.text
    verify_csrf = _extract_csrf(verify_page.text)

    verify_resp = client.post(
        "/verify",
        data={"email": email, "code": otp_code, "csrf_token": verify_csrf},
        follow_redirects=False,
    )
    assert verify_resp.status_code == 303
    assert "/login?verified=1" in verify_resp.headers["location"]


def _login_student(client: TestClient, email: str, password: str = "Password123!") -> None:
    login_page = client.get("/login")
    assert login_page.status_code == 200
    csrf = _extract_csrf(login_page.text)
    resp = client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/my-reports"


def _make_jpeg_with_exif() -> bytes:
    img = Image.new("RGB", (64, 64), color=(120, 45, 210))
    exif = Image.Exif()
    exif[0x010F] = "SecretCameraMake"
    exif[0x0131] = "SecretGPSDevice"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def test_registration_rejects_disallowed_domain_and_allows_gmail(capsys):
    with TestClient(app) as client:
        page = client.get("/register")
        csrf = _extract_csrf(page.text)
        resp = client.post(
            "/register",
            data={
                "full_name": "Outside User",
                "email": "outsider@untrusted.org",
                "affiliation": "student",
                "password": "Password123!",
                "confirm_password": "Password123!",
                "csrf_token": csrf,
            },
        )
        assert resp.status_code == 400
        assert "@college.edu" in resp.text

        gmail_email = "campus.user@gmail.com"
        _register_and_verify(client, capsys, gmail_email, "Gmail Student", "student")
        _login_student(client, gmail_email)
        reports_resp = client.get("/my-reports")
        assert reports_resp.status_code == 200


def test_csrf_rejection_on_post():
    with TestClient(app) as client:
        client.get("/login")
        resp = client.post(
            "/login",
            data={"email": "nobody@college.edu", "password": "Password123!", "csrf_token": "tampered"},
        )
        assert resp.status_code == 403


def test_student_faculty_registration_and_isolation(capsys):
    student_a = "student.a@college.edu"
    student_b = "faculty.b@college.edu"

    with TestClient(app) as client_a, TestClient(app) as client_b:
        _register_and_verify(client_a, capsys, student_a, "Student Alpha", "student")
        _register_and_verify(client_b, capsys, student_b, "Faculty Beta", "faculty")

        with SessionLocal() as db:
            user_b = db.query(User).filter(User.email == student_b).one()
            assert user_b.role == "student"
            assert user_b.affiliation == "faculty"
            assert user_b.is_superadmin is False

        _login_student(client_a, student_a)
        _login_student(client_b, student_b)

        # Student A cannot access admin endpoint
        admin_resp = client_a.get("/admin", follow_redirects=False)
        assert admin_resp.status_code == 403

        # Student A submits report with EXIF JPEG
        form_page = client_a.get("/reports/new")
        assert form_page.status_code == 200
        assert "not monitored in real time" in form_page.text.lower()
        csrf_a = _extract_csrf(form_page.text)

        jpeg_bytes = _make_jpeg_with_exif()
        submit_resp = client_a.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "safety",
                "building": "Main Academic Block",
                "floor": "2nd Floor",
                "location_text": "Room 204 Corridor",
                "about": "",
                "description": "Loose ceiling light fixture hanging near Room 204 entrance.",
                "privacy_notice": "on",
                "csrf_token": csrf_a,
            },
            files={"image": ("camera_gps.jpg", jpeg_bytes, "image/jpeg")},
            follow_redirects=False,
        )
        assert submit_resp.status_code == 303
        detail_url = submit_resp.headers["location"].split("?")[0]
        report_id = int(detail_url.rsplit("/", 1)[-1])

        # Verify EXIF stripped and filename is random outside web root
        with SessionLocal() as db:
            rep = db.get(Report, report_id)
            assert rep is not None
            assert rep.image_filename is not None
            assert rep.image_filename != "camera_gps.jpg"
            stored_file = get_settings().upload_dir / rep.image_filename
            assert stored_file.exists()
            with Image.open(stored_file) as saved_img:
                assert len(saved_img.getexif()) == 0

            # Not reachable directly under /static
            assert client_a.get(f"/static/{rep.image_filename}").status_code == 404

        # Owner can view detail + status history + attachment
        owner_detail = client_a.get(detail_url)
        assert owner_detail.status_code == 200
        assert "Submitted" in owner_detail.text
        assert client_a.get(f"/reports/{report_id}/image").status_code == 200

        # Another student (faculty.b) CANNOT fetch Student A's report or attachment
        other_detail = client_b.get(detail_url)
        assert other_detail.status_code == 403
        other_img = client_b.get(f"/reports/{report_id}/image")
        assert other_img.status_code == 403

        # Other student's /my-reports list must not leak Student A's report or email
        other_list = client_b.get("/my-reports")
        assert other_list.status_code == 200
        assert "Loose ceiling light fixture" not in other_list.text
        assert student_a not in other_list.text


def test_upload_rejects_wrong_type_and_oversized_and_rate_limit(capsys):
    email = "uploader@college.edu"
    with TestClient(app) as client:
        _register_and_verify(client, capsys, email, "Upload Tester")
        _login_student(client, email)

        form_page = client.get("/reports/new")
        csrf = _extract_csrf(form_page.text)

        # Wrong file type disguised as .jpg
        bad_resp = client.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "infrastructure",
                "building": "Central Library",
                "floor": "1st Floor",
                "location_text": "Desk 12",
                "description": "Power socket sparking intermittently at Desk 12.",
                "privacy_notice": "on",
                "csrf_token": csrf,
            },
            files={"image": ("fake.jpg", b"not-a-real-image-payload", "image/jpeg")},
        )
        assert bad_resp.status_code == 400

        # Oversized > 3 MB payload
        oversized = b"\xff\xd8\xff\xe0" + (b"0" * (3 * 1024 * 1024 + 512))
        big_resp = client.post(
            "/reports/new",
            data={
                "report_type": "complaint",
                "category": "infrastructure",
                "building": "Central Library",
                "floor": "1st Floor",
                "location_text": "Desk 12",
                "description": "Power socket sparking intermittently at Desk 12.",
                "privacy_notice": "on",
                "csrf_token": csrf,
            },
            files={"image": ("huge.jpg", oversized, "image/jpeg")},
        )
        assert big_resp.status_code == 413

        # Rate limit (configured to 5 in conftest.py)
        for i in range(5):
            ok_resp = client.post(
                "/reports/new",
                data={
                    "report_type": "suggestion",
                    "category": "academics",
                    "building": "Central Library",
                    "floor": "2nd Floor",
                    "location_text": f"Pod {i}",
                    "description": f"Requesting additional whiteboard markers in study pod {i}.",
                    "privacy_notice": "on",
                    "csrf_token": csrf,
                },
                follow_redirects=False,
            )
            assert ok_resp.status_code == 303

        limited_resp = client.post(
            "/reports/new",
            data={
                "report_type": "suggestion",
                "category": "academics",
                "building": "Central Library",
                "floor": "2nd Floor",
                "location_text": "Pod 99",
                "description": "Sixth submission inside the rate limit window should fail.",
                "privacy_notice": "on",
                "csrf_token": csrf,
            },
        )
        assert limited_resp.status_code == 429


def test_cli_admin_creation_and_separate_admin_login():
    rc = create_admin("cli.admin@college.edu", "CLI Admin", "AdminPass123!", is_superadmin=True)
    assert rc == 0

    with TestClient(app) as client:
        # Admin cannot log in on student /login portal
        stu_login = client.get("/login")
        stu_csrf = _extract_csrf(stu_login.text)
        rejected = client.post(
            "/login",
            data={"email": "cli.admin@college.edu", "password": "AdminPass123!", "csrf_token": stu_csrf},
        )
        assert rejected.status_code == 403

        # Admin signs in cleanly on dedicated /admin/login
        adm_login = client.get("/admin/login")
        assert adm_login.status_code == 200
        adm_csrf = _extract_csrf(adm_login.text)
        ok = client.post(
            "/admin/login",
            data={"email": "cli.admin@college.edu", "password": "AdminPass123!", "csrf_token": adm_csrf},
            follow_redirects=False,
        )
        assert ok.status_code == 303
        assert ok.headers["location"] == "/admin"

        dash = client.get("/admin")
        assert dash.status_code == 200
        assert "Administrator Dashboard" in dash.text
