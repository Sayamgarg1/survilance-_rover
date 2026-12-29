"""Jinja2 template setup and shared rendering helpers."""

from datetime import datetime
from pathlib import Path
from fastapi import Request, Response
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.constants import (
    PRIORITY_BADGE_MAP,
    ROBOT_JOB_BADGES,
    ROBOT_JOB_LABELS,
    STATUS_BADGE_MAP,
)
from app.database import SessionLocal
from app.models import User, UserSession
from app.robot_simulator import get_global_robot_indicator
from app.security import attach_preauth_csrf_cookie, prepare_csrf_token

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def format_dt(value: datetime | None) -> str:
    """Format naive UTC datetime cleanly for templates."""
    if value is None:
        return "—"
    return value.strftime("%Y-%m-%d %H:%M UTC")


def status_badge_class(status_value: str) -> str:
    """Map report status string to CSS badge modifier class."""
    return STATUS_BADGE_MAP.get(status_value, "badge-info")


def priority_badge_class(priority_value: str) -> str:
    """Map report priority string to CSS badge modifier class."""
    return PRIORITY_BADGE_MAP.get(priority_value, "badge-indigo")


def robot_job_badge_class(job_status: str) -> str:
    """Map robot job status to CSS badge modifier class."""
    return ROBOT_JOB_BADGES.get(job_status, "badge-info")


def robot_job_label_text(job_status: str) -> str:
    """Human-readable label for a robot inspection job status."""
    return ROBOT_JOB_LABELS.get(job_status, job_status)


def review_outcome_label(outcome: str | None) -> str:
    """Human-readable label for human verification outcome."""
    mapping = {
        "confirmed": "Confirmed",
        "not_confirmed": "Not Confirmed",
        "inconclusive": "Inconclusive",
    }
    if not outcome:
        return "Pending Human Review"
    return mapping.get(outcome, outcome)


templates.env.filters["format_dt"] = format_dt
templates.env.filters["status_badge"] = status_badge_class
templates.env.filters["priority_badge"] = priority_badge_class
templates.env.filters["robot_job_badge"] = robot_job_badge_class
templates.env.filters["robot_job_label"] = robot_job_label_text
templates.env.filters["review_outcome_label"] = review_outcome_label


def render_page(
    request: Request,
    template_name: str,
    *,
    current_user: User | None = None,
    session: UserSession | None = None,
    status_code: int = 200,
    context: dict | None = None,
) -> Response:
    """Render a Jinja2 template with global app, auth, robot indicator, and CSRF context."""
    settings = get_settings()
    csrf_token, preauth_cookie = prepare_csrf_token(request, session)

    with SessionLocal() as indicator_db:
        robot_indicator = get_global_robot_indicator(indicator_db)

    ctx: dict = {
        "request": request,
        "app_name": settings.app_name,
        "dev_mode": settings.dev_mode,
        "simulator_mode": settings.simulator_mode,
        "college_domain": settings.college_email_domain,
        "allowed_domains_display": settings.allowed_domains_display,
        "current_user": current_user,
        "csrf_token": csrf_token,
        "robot_indicator": robot_indicator,
    }
    if context:
        ctx.update(context)

    response = templates.TemplateResponse(request, template_name, ctx, status_code=status_code)
    attach_preauth_csrf_cookie(response, preauth_cookie)
    return response
