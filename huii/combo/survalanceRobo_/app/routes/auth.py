"""Authentication routes: registration, DEV MODE OTP verification, separate Student & Admin sign-in, logout."""

from datetime import timedelta
import secrets
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.constants import AFFILIATIONS, ALLOWED_AFFILIATIONS
from app.database import get_db
from app.models import EmailVerificationCode, User, UserSession, utc_now
from app.security import (
    clear_session_cookie,
    create_user_session,
    generate_anon_id,
    get_current_user_and_session,
    hash_password,
    hash_token,
    is_allowed_college_email,
    set_session_cookie,
    validate_csrf_token,
    verify_password,
)
from app.templating import render_page

router = APIRouter()
settings = get_settings()


def _issue_dev_otp(db: Session, user: User) -> str:
    """Create a 6-digit verification code and print it ONLY to server console (no PII logged)."""
    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    ref_code = f"VRF-{secrets.token_hex(2).upper()}"
    record = EmailVerificationCode(
        user_id=user.id,
        reference_code=ref_code,
        code_hash=hash_token(otp_code),
        attempts=0,
        expires_at=utc_now() + timedelta(minutes=settings.otp_ttl_minutes),
    )
    db.add(record)
    db.commit()

    print(
        f"[CampusCare DEV MODE OTP] Ref {ref_code} -> Code: {otp_code} "
        f"(valid {settings.otp_ttl_minutes} min; no real email sent)",
        flush=True,
    )
    return ref_code


def _dashboard_for_user(user: User) -> str:
    return "/admin" if user.role == "admin" else "/my-reports"


@router.get("/register")
def register_page(
    request: Request,
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
):
    current_user, session = auth
    if current_user is not None:
        return RedirectResponse(url=_dashboard_for_user(current_user), status_code=status.HTTP_303_SEE_OTHER)

    return render_page(
        request,
        "auth/register.html",
        current_user=None,
        session=session,
        context={"affiliations": AFFILIATIONS, "form_data": {}},
    )


@router.post("/register")
def register_submit(
    request: Request,
    full_name: str = Form(""),
    email: str = Form(""),
    affiliation: str = Form("student"),
    password: str = Form(""),
    confirm_password: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)

    if current_user is not None:
        return RedirectResponse(url=_dashboard_for_user(current_user), status_code=status.HTTP_303_SEE_OTHER)

    clean_name = full_name.strip()
    clean_email = email.strip().lower()
    clean_affiliation = affiliation.strip().lower()

    form_data = {"full_name": clean_name, "email": clean_email, "affiliation": clean_affiliation}
    errors: list[str] = []

    if len(clean_name) < 2 or len(clean_name) > 120:
        errors.append("Full name must be between 2 and 120 characters.")
    if not is_allowed_college_email(clean_email):
        errors.append(f"Registration requires a valid {settings.allowed_domains_display} email.")
    if clean_affiliation not in ALLOWED_AFFILIATIONS:
        errors.append("Select either Student or Faculty affiliation.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if password != confirm_password:
        errors.append("Password and confirmation do not match.")

    existing = db.scalar(select(User).where(User.email == clean_email))
    if existing is not None:
        if existing.is_verified:
            errors.append("An account with this email is already registered.")
        else:
            if not errors:
                existing.full_name = clean_name
                existing.affiliation = clean_affiliation
                existing.password_hash = hash_password(password)
                db.commit()
                ref_code = _issue_dev_otp(db, existing)
                return RedirectResponse(
                    url=f"/verify?email={clean_email}&ref={ref_code}",
                    status_code=status.HTTP_303_SEE_OTHER,
                )

    if errors:
        return render_page(
            request,
            "auth/register.html",
            current_user=None,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context={
                "affiliations": AFFILIATIONS,
                "form_data": form_data,
                "error": " ".join(errors),
            },
        )

    anon_id = generate_anon_id()
    while db.scalar(select(User.id).where(User.anon_id == anon_id)) is not None:
        anon_id = generate_anon_id()

    # Role is ALWAYS hardcoded to "student" on public registration (never admin).
    new_user = User(
        email=clean_email,
        full_name=clean_name,
        role="student",
        affiliation=clean_affiliation,
        is_superadmin=False,
        is_verified=False,
        anon_id=anon_id,
        password_hash=hash_password(password),
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    ref_code = _issue_dev_otp(db, new_user)
    return RedirectResponse(
        url=f"/verify?email={clean_email}&ref={ref_code}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/verify")
def verify_page(
    request: Request,
    email: str = "",
    ref: str = "",
    resent: str = "",
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
):
    current_user, session = auth
    if current_user is not None:
        return RedirectResponse(url=_dashboard_for_user(current_user), status_code=status.HTTP_303_SEE_OTHER)

    notice = (
        "A fresh verification code was generated and printed to the server console."
        if resent == "1"
        else None
    )
    return render_page(
        request,
        "auth/verify.html",
        current_user=None,
        session=session,
        context={
            "email": email.strip().lower(),
            "ref_code": ref.strip().upper(),
            "notice": notice,
        },
    )


@router.post("/verify")
def verify_submit(
    request: Request,
    email: str = Form(""),
    code: str = Form(""),
    ref_code: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
    db: Session = Depends(get_db),
):
    _, session = auth
    validate_csrf_token(request, csrf_token, session)

    clean_email = email.strip().lower()
    clean_code = code.strip()
    clean_ref = ref_code.strip().upper()

    user = db.scalar(select(User).where(User.email == clean_email))
    if user is None:
        return render_page(
            request,
            "auth/verify.html",
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context={
                "email": clean_email,
                "ref_code": clean_ref,
                "error": "No pending registration found for that email.",
            },
        )

    if user.is_verified:
        return RedirectResponse(url="/login?verified=1", status_code=status.HTTP_303_SEE_OTHER)

    otp_record = db.scalar(
        select(EmailVerificationCode)
        .where(
            EmailVerificationCode.user_id == user.id,
            EmailVerificationCode.used_at.is_(None),
        )
        .order_by(EmailVerificationCode.created_at.desc(), EmailVerificationCode.id.desc())
    )

    if otp_record is None or otp_record.expires_at < utc_now():
        return render_page(
            request,
            "auth/verify.html",
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context={
                "email": clean_email,
                "ref_code": clean_ref,
                "error": "Verification code expired or missing. Request a new code below.",
            },
        )

    if otp_record.attempts >= 5:
        return render_page(
            request,
            "auth/verify.html",
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context={
                "email": clean_email,
                "ref_code": otp_record.reference_code,
                "error": "Too many incorrect attempts. Please request a new code.",
            },
        )

    if hash_token(clean_code) != otp_record.code_hash:
        otp_record.attempts += 1
        db.commit()
        return render_page(
            request,
            "auth/verify.html",
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context={
                "email": clean_email,
                "ref_code": otp_record.reference_code,
                "error": "Incorrect verification code. Check the server console output.",
            },
        )

    otp_record.used_at = utc_now()
    user.is_verified = True
    db.commit()

    return RedirectResponse(url="/login?verified=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/verify/resend")
def verify_resend(
    request: Request,
    email: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
    db: Session = Depends(get_db),
):
    _, session = auth
    validate_csrf_token(request, csrf_token, session)

    clean_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == clean_email))
    if user is None or user.is_verified:
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)

    ref_code = _issue_dev_otp(db, user)
    return RedirectResponse(
        url=f"/verify?email={clean_email}&ref={ref_code}&resent=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/login")
def student_login_page(
    request: Request,
    verified: str = "",
    logged_out: str = "",
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
):
    current_user, session = auth
    if current_user is not None:
        return RedirectResponse(url=_dashboard_for_user(current_user), status_code=status.HTTP_303_SEE_OTHER)

    notice = None
    if verified == "1":
        notice = "Email verified! Sign in with your student or faculty credentials."
    elif logged_out == "1":
        notice = "You have been signed out safely."

    return render_page(
        request,
        "auth/login.html",
        current_user=None,
        session=session,
        context={"notice": notice, "email": ""},
    )


@router.post("/login")
def student_login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
    db: Session = Depends(get_db),
):
    _, session = auth
    validate_csrf_token(request, csrf_token, session)

    clean_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == clean_email))

    if user is None or not verify_password(password, user.password_hash):
        return render_page(
            request,
            "auth/login.html",
            session=session,
            status_code=status.HTTP_401_UNAUTHORIZED,
            context={
                "email": clean_email,
                "error": "Invalid email or password.",
            },
        )

    if user.role != "student":
        return render_page(
            request,
            "auth/login.html",
            session=session,
            status_code=status.HTTP_403_FORBIDDEN,
            context={
                "email": clean_email,
                "error": "Administrator accounts must sign in using the dedicated Administrator Sign-In page.",
            },
        )

    if not user.is_verified:
        ref_code = _issue_dev_otp(db, user)
        return RedirectResponse(
            url=f"/verify?email={clean_email}&ref={ref_code}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    raw_token, _new_session = create_user_session(db, user)
    response = RedirectResponse(url="/my-reports", status_code=status.HTTP_303_SEE_OTHER)
    set_session_cookie(response, raw_token)
    return response


@router.get("/admin/login")
def admin_login_page(
    request: Request,
    logged_out: str = "",
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
):
    current_user, session = auth
    if current_user is not None:
        return RedirectResponse(url=_dashboard_for_user(current_user), status_code=status.HTTP_303_SEE_OTHER)

    notice = "Administrator session ended cleanly." if logged_out == "1" else None
    return render_page(
        request,
        "auth/admin_login.html",
        current_user=None,
        session=session,
        context={"notice": notice, "email": ""},
    )


@router.post("/admin/login")
def admin_login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
    db: Session = Depends(get_db),
):
    _, session = auth
    validate_csrf_token(request, csrf_token, session)

    clean_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == clean_email))

    if user is None or not verify_password(password, user.password_hash):
        return render_page(
            request,
            "auth/admin_login.html",
            session=session,
            status_code=status.HTTP_401_UNAUTHORIZED,
            context={
                "email": clean_email,
                "error": "Invalid administrator credentials.",
            },
        )

    if user.role != "admin":
        return render_page(
            request,
            "auth/admin_login.html",
            session=session,
            status_code=status.HTTP_403_FORBIDDEN,
            context={
                "email": clean_email,
                "error": "This sign-in page is restricted to verified administrators. Students and faculty must use Student Sign-In.",
            },
        )

    if not user.is_verified:
        return render_page(
            request,
            "auth/admin_login.html",
            session=session,
            status_code=status.HTTP_403_FORBIDDEN,
            context={
                "email": clean_email,
                "error": "Administrator account is not verified.",
            },
        )

    raw_token, _new_session = create_user_session(db, user)
    response = RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)
    set_session_cookie(response, raw_token)
    return response


@router.post("/logout")
def logout_submit(
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    was_admin = current_user is not None and current_user.role == "admin"

    if session is not None:
        db.delete(session)
        db.commit()

    target = "/admin/login?logged_out=1" if was_admin else "/login?logged_out=1"
    response = RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)
    clear_session_cookie(response)
    return response
