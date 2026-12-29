"""SQLAlchemy ORM models for CampusCare (Users, Reports, Triage, Audits, Robot Inspections)."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    """Return current UTC timestamp normalized as naive datetime for SQLite."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    """Registered college account (only two roles: 'student' and 'admin')."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="student")
    affiliation: Mapped[str] = mapped_column(String(20), nullable=False, default="student")
    is_superadmin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    anon_id: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    reports: Mapped[list["Report"]] = relationship(
        "Report", back_populates="author", cascade="all, delete-orphan"
    )
    sessions: Mapped[list["UserSession"]] = relationship(
        "UserSession", back_populates="user", cascade="all, delete-orphan"
    )
    verification_codes: Mapped[list["EmailVerificationCode"]] = relationship(
        "EmailVerificationCode", back_populates="user", cascade="all, delete-orphan"
    )


class EmailVerificationCode(Base):
    """DEV MODE verification OTP linked to a newly registered account."""

    __tablename__ = "email_verification_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reference_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    user: Mapped["User"] = relationship("User", back_populates="verification_codes")


class UserSession(Base):
    """Server-side authenticated session backed by HttpOnly session cookie."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    user: Mapped["User"] = relationship("User", back_populates="sessions")


class DuplicateGroup(Base):
    """Recurring issue group clustering similar reports in the same building."""

    __tablename__ = "duplicate_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    group_code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    building: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    reports: Mapped[list["Report"]] = relationship("Report", back_populates="duplicate_group")


class Report(Base):
    """Student/faculty complaint or suggestion report."""

    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    reference_code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    report_type: Mapped[str] = mapped_column(String(20), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    building: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    floor: Mapped[str] = mapped_column(String(60), nullable=False)
    location_text: Mapped[str] = mapped_column(String(255), nullable=False)
    about: Mapped[str | None] = mapped_column(String(120), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    gps_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    image_filename: Mapped[str | None] = mapped_column(String(120), nullable=True)
    image_mime: Mapped[str | None] = mapped_column(String(40), nullable=True)
    privacy_acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Submitted", index=True)
    is_withdrawn: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Triage & admin assignment fields
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="Normal", index=True)
    recommended_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    recommendation_confidence: Mapped[str | None] = mapped_column(String(20), nullable=True)
    recommended_urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    urgency_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    duplicate_group_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("duplicate_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )
    assigned_to: Mapped[str | None] = mapped_column(String(120), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    author: Mapped["User"] = relationship("User", back_populates="reports")
    duplicate_group: Mapped["DuplicateGroup | None"] = relationship(
        "DuplicateGroup", back_populates="reports"
    )
    status_history: Mapped[list["ReportStatusHistory"]] = relationship(
        "ReportStatusHistory",
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="ReportStatusHistory.changed_at.asc(), ReportStatusHistory.id.asc()",
    )
    notes: Mapped[list["ReportNote"]] = relationship(
        "ReportNote",
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="ReportNote.created_at.desc(), ReportNote.id.desc()",
    )
    reveal_audits: Mapped[list["IdentityRevealAudit"]] = relationship(
        "IdentityRevealAudit",
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="IdentityRevealAudit.revealed_at.desc(), IdentityRevealAudit.id.desc()",
    )
    inspection_jobs: Mapped[list["RobotInspectionJob"]] = relationship(
        "RobotInspectionJob",
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="RobotInspectionJob.created_at.desc(), RobotInspectionJob.id.desc()",
    )


class ReportStatusHistory(Base):
    """Audit trail of status transitions for every report."""

    __tablename__ = "report_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    old_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    changed_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    changed_by_role_label: Mapped[str] = mapped_column(String(60), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    report: Mapped["Report"] = relationship("Report", back_populates="status_history")


class ReportNote(Base):
    """Admin updates (public to submitter) and private internal notes (admin-only)."""

    __tablename__ = "report_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    author_label: Mapped[str] = mapped_column(String(80), nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    report: Mapped["Report"] = relationship("Report", back_populates="notes")


class IdentityRevealAudit(Base):
    """Mandatory audit record whenever an admin reveals a complainant identity."""

    __tablename__ = "identity_reveal_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    admin_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    revealed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    report: Mapped["Report"] = relationship("Report", back_populates="reveal_audits")
    admin_user: Mapped["User"] = relationship("User")


class AdminAccountAudit(Base):
    """Audit log for superadmin account promotions or revocations."""

    __tablename__ = "admin_account_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_admin_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    target_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)


class RobotDevice(Base):
    """Registered Raspberry Pi (or simulator) camera inspection unit."""

    __tablename__ = "robot_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    device_uid: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    supported_buildings: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="offline")
    emergency_stop: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    # GPS coordinates & Autonomous Patrol Mode fields
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    patrol_status: Mapped[str] = mapped_column(String(30), nullable=False, default="idle")
    current_waypoint: Mapped[str | None] = mapped_column(String(120), nullable=True)
    patrol_route: Mapped[str | None] = mapped_column(Text, nullable=True)

    jobs: Mapped[list["RobotInspectionJob"]] = relationship(
        "RobotInspectionJob", back_populates="device"
    )
    patrol_incidents: Mapped[list["PatrolIncident"]] = relationship(
        "PatrolIncident", back_populates="device", cascade="all, delete-orphan", order_by="PatrolIncident.created_at.desc()"
    )


class RobotInspectionJob(Base):
    """Time-limited inspection job linking a report to a registered robot device."""

    __tablename__ = "robot_inspection_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("robot_devices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requested_by_admin_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    device_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Human review outcome (robot never determines complaint truth)
    review_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_admin_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    report: Mapped["Report"] = relationship("Report", back_populates="inspection_jobs")
    device: Mapped["RobotDevice"] = relationship("RobotDevice", back_populates="jobs")
    evidence_images: Mapped[list["RobotEvidenceImage"]] = relationship(
        "RobotEvidenceImage",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="RobotEvidenceImage.captured_at.asc(), RobotEvidenceImage.id.asc()",
    )
    audits: Mapped[list["RobotJobAudit"]] = relationship(
        "RobotJobAudit",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="RobotJobAudit.created_at.asc(), RobotJobAudit.id.asc()",
    )


class RobotEvidenceImage(Base):
    """Still image captured during an inspection job (stored outside web root)."""

    __tablename__ = "robot_evidence_images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("robot_inspection_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(120), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(40), nullable=False)
    caption: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_360: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    view_angle: Mapped[str | None] = mapped_column(String(40), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    job: Mapped["RobotInspectionJob"] = relationship("RobotInspectionJob", back_populates="evidence_images")


class RobotJobAudit(Base):
    """Audit trail of all robot job requests, status updates, stops, and reviews."""

    __tablename__ = "robot_job_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("robot_inspection_jobs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    device_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("robot_devices.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_label: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    job: Mapped["RobotInspectionJob | None"] = relationship("RobotInspectionJob", back_populates="audits")


class PatrolIncident(Base):
    """Incident automatically detected by autonomous robot patrol using ML vision model."""

    __tablename__ = "patrol_incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    incident_code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    device_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("robot_devices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    hazard_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    hazard_label: Mapped[str] = mapped_column(String(120), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="High")
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.90)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_name: Mapped[str] = mapped_column(String(180), nullable=False)
    image_filename: Mapped[str] = mapped_column(String(120), nullable=False)
    detection_summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active_alert", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acknowledged_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    device: Mapped["RobotDevice"] = relationship("RobotDevice", back_populates="patrol_incidents")
    acknowledged_by_user: Mapped["User | None"] = relationship("User")
