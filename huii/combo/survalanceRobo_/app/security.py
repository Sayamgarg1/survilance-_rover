"""Security helpers: bcrypt passwords, session cookies, CSRF protection, role & device auth."""

from datetime import timedelta
import hashlib
import hmac
import secrets
import bcrypt
from fastapi import Depends, HTTPException, Request, Response, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Report, RobotDevice, User, UserSession, utc_now

settings = get_settings()
_csrf_serializer = URLSafeTimedSerializer(settings.secret_key, salt="campuscare-preauth-csrf")
PREAUTH_CSRF_COOKIE = "campuscare_csrf"


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def hash_token(raw_token: str) -> str:
    """Return HMAC-SHA256 hex digest of an opaque token, OTP, or robot device token."""
    return hmac.new(
        settings.secret_key.encode("utf-8"),
        raw_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def generate_anon_id() -> str:
    """Generate a non-identifying reporter code (e.g. CMP-8A4F2C)."""
    return f"CMP-{secrets.token_hex(3).upper()}"


def generate_reference_code(prefix: str = "CC") -> str:
    """Generate a readable unique reference code."""
    year = utc_now().year
    return f"{prefix}-{year}-{secrets.token_hex(3).upper()}"


def is_allowed_college_email(email: str) -> bool:
    """Verify email syntax and strict match against configured COLLEGE_EMAIL_DOMAIN allowlist."""
    cleaned = email.strip().lower()
    if "@" not in cleaned or cleaned.count("@") != 1:
        return False
    local, domain = cleaned.split("@", 1)
    if not local or " " in local or not domain:
        return False
    return domain in settings.allowed_email_domains


def create_user_session(db: Session, user: User) -> tuple[str, UserSession]:
    """Create a persistent DB session and return (raw_cookie_token, UserSession)."""
    raw_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    session = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        csrf_token=csrf_token,
        expires_at=utc_now() + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return raw_token, session


def set_session_cookie(response: Response, raw_token: str) -> None:
    """Attach HttpOnly SameSite=Lax session cookie to response."""
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=not settings.dev_mode,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Expire the session cookie."""
    response.delete_cookie(key=settings.session_cookie_name, path="/")


def get_active_session(request: Request, db: Session) -> UserSession | None:
    """Look up current valid session from cookie; purge if expired."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        return None
    token_digest = hash_token(raw_token)
    session = db.scalar(select(UserSession).where(UserSession.token_hash == token_digest))
    if session is None:
        return None
    if session.expires_at < utc_now():
        db.delete(session)
        db.commit()
        return None
    return session


def get_current_user_and_session(
    request: Request, db: Session = Depends(get_db)
) -> tuple[User | None, UserSession | None]:
    """Resolve authenticated user + session or (None, None)."""
    session = get_active_session(request, db)
    if session is None:
        return None, None
    user = db.get(User, session.user_id)
    if user is None or not user.is_verified:
        return None, None
    return user, session


def require_authenticated_user(
    request: Request, db: Session = Depends(get_db)
) -> tuple[User, UserSession]:
    """Dependency requiring an authenticated verified user."""
    user, session = get_current_user_and_session(request, db)
    if user is None or session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user, session


def require_student_user(
    auth: tuple[User, UserSession] = Depends(require_authenticated_user),
) -> tuple[User, UserSession]:
    """Dependency enforcing student/faculty portal access (rejects admins)."""
    user, _session = auth
    if user.role != "student":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This portal is restricted to student and faculty accounts.",
        )
    return auth


def require_admin_user(
    auth: tuple[User, UserSession] = Depends(require_authenticated_user),
) -> tuple[User, UserSession]:
    """Dependency enforcing admin-only access on the server."""
    user, _session = auth
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required.",
        )
    return auth


def require_superadmin_user(
    auth: tuple[User, UserSession] = Depends(require_admin_user),
) -> tuple[User, UserSession]:
    """Dependency enforcing superadmin privileges for account promotion and device tokens."""
    user, _session = auth
    if not user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Superadmin privileges required for account or device token management.",
        )
    return auth


def is_admin_conflicted(report: Report, admin_user: User) -> bool:
    """Return True when report.about names the given admin (Conflict rule)."""
    if not report.about:
        return False
    about_lower = report.about.strip().lower()
    if not about_lower:
        return False
    if admin_user.email.lower() in about_lower:
        return True
    full_lower = admin_user.full_name.strip().lower()
    if full_lower and full_lower in about_lower:
        return True
    if len(about_lower) >= 4 and about_lower in full_lower:
        return True
    return False


def authenticate_robot_device(
    request: Request,
    db: Session = Depends(get_db),
) -> RobotDevice:
    """Authenticate Raspberry Pi device token via Bearer or X-Device-Token header."""
    raw_token = ""
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
    if not raw_token:
        raw_token = request.headers.get("x-device-token", "").strip()

    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing robot device token.",
        )

    expected_hash = hash_token(raw_token)
    device = db.scalar(select(RobotDevice).where(RobotDevice.token_hash == expected_hash))
    if device is None or not hmac.compare_digest(device.token_hash, expected_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid robot device token.",
        )
    if not device.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Robot device token has been deactivated.",
        )
    return device


def prepare_csrf_token(request: Request, session: UserSession | None) -> tuple[str, str | None]:
    """Return (plain_csrf_token, optional_signed_cookie_to_set)."""
    if session is not None:
        return session.csrf_token, None

    signed_cookie = request.cookies.get(PREAUTH_CSRF_COOKIE)
    if signed_cookie:
        try:
            token = _csrf_serializer.loads(signed_cookie, max_age=3600 * 12)
            if isinstance(token, str) and len(token) >= 16:
                return token, None
        except (BadSignature, SignatureExpired):
            pass

    fresh_token = secrets.token_urlsafe(32)
    signed_value = _csrf_serializer.dumps(fresh_token)
    return fresh_token, signed_value


def attach_preauth_csrf_cookie(response: Response, signed_cookie: str | None) -> None:
    """Set pre-auth CSRF cookie if freshly generated."""
    if signed_cookie:
        response.set_cookie(
            key=PREAUTH_CSRF_COOKIE,
            value=signed_cookie,
            httponly=True,
            samesite="lax",
            secure=not settings.dev_mode,
            max_age=3600 * 12,
            path="/",
        )


def validate_csrf_token(
    request: Request,
    submitted_token: str | None,
    session: UserSession | None,
) -> None:
    """Validate submitted CSRF token against active session or signed pre-auth cookie."""
    if not submitted_token:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing CSRF token.")

    if session is not None:
        if not secrets.compare_digest(submitted_token, session.csrf_token):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")
        return

    signed_cookie = request.cookies.get(PREAUTH_CSRF_COOKIE)
    if not signed_cookie:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing CSRF cookie.")
    try:
        expected = _csrf_serializer.loads(signed_cookie, max_age=3600 * 12)
    except (BadSignature, SignatureExpired) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Expired CSRF token.") from exc

    if not isinstance(expected, str) or not secrets.compare_digest(submitted_token, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")


def check_submission_rate_limit(db: Session, user_id: int) -> tuple[bool, int]:
    """Return (is_allowed, recent_count) based on configured sliding window."""
    cutoff = utc_now() - timedelta(minutes=settings.rate_limit_window_minutes)
    recent_count = db.scalar(
        select(func.count(Report.id)).where(
            Report.user_id == user_id,
            Report.created_at >= cutoff,
        )
    )
    count = int(recent_count or 0)
    return count < settings.rate_limit_max_reports, count
