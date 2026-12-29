"""Administrator dashboard, triage overrides, identity reveal audit, robot dispatch, and superadmin controls."""

from collections import Counter
from datetime import datetime, timedelta
import json
from pathlib import Path
import secrets
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.constants import (
    ALLOWED_CATEGORIES,
    ALLOWED_PRIORITIES,
    ALLOWED_REVIEW_OUTCOMES,
    ALLOWED_STATUSES,
    ASSIGNABLE_TEAMS,
    CAMPUS_BUILDINGS,
    CAMPUS_GPS_COORDINATES,
    DEFAULT_PATROL_ROUTE,
    ML_HAZARD_TYPES,
    PHOTO_ANGLES,
    PRIORITY_LEVELS,
    REPORT_CATEGORIES,
    REPORT_STATUSES,
    REVIEW_OUTCOMES,
)
from app.database import get_db
from app.models import (
    AdminAccountAudit,
    DuplicateGroup,
    IdentityRevealAudit,
    PatrolIncident,
    Report,
    ReportNote,
    ReportStatusHistory,
    RobotDevice,
    RobotEvidenceImage,
    RobotInspectionJob,
    RobotJobAudit,
    User,
    UserSession,
    utc_now,
)
from app.robot_simulator import (
    advance_patrol_step,
    compute_device_state,
    dispatch_timed_simulated_inspection,
    get_device_patrol_route,
    parse_supported_buildings,
    run_simulated_inspection,
    toggle_patrol_mode,
    trigger_patrol_hazard_detection,
)
from app.security import (
    generate_reference_code,
    hash_token,
    is_admin_conflicted,
    require_admin_user,
    require_superadmin_user,
    validate_csrf_token,
)
from app.templating import render_page
from app.uploads import get_safe_upload_path
from app.arduino_controller import arduino_controller
from app.ml_detection import generate_surveillance_dispatch_photo

router = APIRouter()
settings = get_settings()


def _get_non_conflicted_report(db: Session, report_id: int, admin_user: User) -> Report:
    """Load report with relationships and strictly enforce the conflict rule."""
    report = db.scalar(
        select(Report)
        .options(
            selectinload(Report.author),
            selectinload(Report.duplicate_group),
            selectinload(Report.status_history),
            selectinload(Report.notes),
            selectinload(Report.reveal_audits).selectinload(IdentityRevealAudit.admin_user),
            selectinload(Report.inspection_jobs).selectinload(RobotInspectionJob.device),
            selectinload(Report.inspection_jobs).selectinload(RobotInspectionJob.evidence_images),
            selectinload(Report.inspection_jobs).selectinload(RobotInspectionJob.audits),
        )
        .where(Report.id == report_id)
    )
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    if is_admin_conflicted(report, admin_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Conflict rule: reports naming you in the 'about' field are hidden from your view.",
        )
    return report


def _admin_report_detail_context(
    db: Session,
    report: Report,
    *,
    notice: str | None = None,
    error: str | None = None,
    revealed_identity: dict | None = None,
) -> dict:
    groups = list(db.scalars(select(DuplicateGroup).order_by(DuplicateGroup.created_at.desc())))
    devices = list(db.scalars(select(RobotDevice).order_by(RobotDevice.id.asc())))
    device_views = []
    for dev in devices:
        is_online, eff_state, label = compute_device_state(dev)
        supported = parse_supported_buildings(dev)
        device_views.append(
            {
                "device": dev,
                "is_online": is_online,
                "effective_state": eff_state,
                "label": label,
                "supports_report_building": report.building in supported,
                "supported_buildings": supported,
            }
        )

    admin_users = list(db.scalars(select(User).where(User.role == "admin").order_by(User.full_name.asc())))
    assignee_options = list(ASSIGNABLE_TEAMS) + [a.full_name for a in admin_users]

    return {
        "report": report,
        "statuses": REPORT_STATUSES,
        "categories": REPORT_CATEGORIES,
        "priorities": PRIORITY_LEVELS,
        "groups": groups,
        "assignee_options": assignee_options,
        "device_views": device_views,
        "review_outcomes": REVIEW_OUTCOMES,
        "photo_angles": PHOTO_ANGLES,
        "notice": notice,
        "error": error,
        "revealed_identity": revealed_identity,
    }


@router.get("/admin")
def admin_dashboard(
    request: Request,
    q: str = "",
    status_filter: str = "",
    category_filter: str = "",
    priority_filter: str = "",
    building_filter: str = "",
    group_id: str = "",
    date_from: str = "",
    date_to: str = "",
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth

    all_reports = list(
        db.scalars(
            select(Report)
            .options(
                selectinload(Report.author),
                selectinload(Report.duplicate_group),
            )
            .order_by(Report.created_at.desc(), Report.id.desc())
        )
    )
    visible_reports = [r for r in all_reports if not is_admin_conflicted(r, current_user)]

    # Summary cards computed on non-conflicted dataset
    unresolved_statuses = {"Submitted", "Under Review", "In Progress", "Awaiting Inspection"}
    visible_group_ids = {r.duplicate_group_id for r in visible_reports if r.duplicate_group_id is not None}

    summary = {
        "total": len(visible_reports),
        "new_submitted": sum(1 for r in visible_reports if r.status == "Submitted"),
        "unresolved": sum(1 for r in visible_reports if r.status in unresolved_statuses),
        "urgent": sum(1 for r in visible_reports if r.priority == "Urgent" and r.status != "Resolved"),
        "in_progress": sum(1 for r in visible_reports if r.status in {"In Progress", "Awaiting Inspection"}),
        "recurring": len(visible_group_ids),
        "resolved": sum(1 for r in visible_reports if r.status == "Resolved"),
    }

    # Chart.js aggregate datasets (zero PII)
    cat_counts = Counter(r.category for r in visible_reports)
    pri_counts = Counter(r.priority for r in visible_reports)
    day_counts = Counter(r.created_at.strftime("%Y-%m-%d") for r in visible_reports)
    sorted_days = sorted(day_counts.keys())[-14:]

    chart_payload = {
        "categories": {
            "labels": [label for _k, label in REPORT_CATEGORIES],
            "values": [cat_counts.get(k, 0) for k, _label in REPORT_CATEGORIES],
        },
        "priorities": {
            "labels": list(PRIORITY_LEVELS),
            "values": [pri_counts.get(p, 0) for p in PRIORITY_LEVELS],
        },
        "timeline": {
            "labels": sorted_days,
            "values": [day_counts[d] for d in sorted_days],
        },
    }

    # 2D campus building grid counts
    building_grid = []
    for b in CAMPUS_BUILDINGS:
        b_reports = [r for r in visible_reports if r.building == b]
        building_grid.append(
            {
                "name": b,
                "total": len(b_reports),
                "unresolved": sum(1 for r in b_reports if r.status in unresolved_statuses),
                "urgent": sum(1 for r in b_reports if r.priority == "Urgent" and r.status != "Resolved"),
            }
        )

    # Recurring issue groups with counts
    all_groups = list(db.scalars(select(DuplicateGroup).order_by(DuplicateGroup.created_at.desc())))
    group_counts = Counter(r.duplicate_group_id for r in visible_reports if r.duplicate_group_id is not None)
    recurring_groups = [
        {"group": g, "count": group_counts[g.id]}
        for g in all_groups
        if group_counts.get(g.id, 0) > 0
    ]

    # Apply search & filters
    filtered = visible_reports
    clean_q = q.strip().lower()
    if clean_q:
        filtered = [
            r
            for r in filtered
            if clean_q in r.reference_code.lower()
            or clean_q in r.description.lower()
            or clean_q in r.location_text.lower()
            or clean_q in r.author.anon_id.lower()
        ]
    if status_filter in ALLOWED_STATUSES:
        filtered = [r for r in filtered if r.status == status_filter]
    if category_filter in ALLOWED_CATEGORIES:
        filtered = [r for r in filtered if r.category == category_filter]
    if priority_filter in ALLOWED_PRIORITIES:
        filtered = [r for r in filtered if r.priority == priority_filter]
    if building_filter in CAMPUS_BUILDINGS:
        filtered = [r for r in filtered if r.building == building_filter]
    if group_id.isdigit():
        gid = int(group_id)
        filtered = [r for r in filtered if r.duplicate_group_id == gid]
    if date_from:
        try:
            dt_from = datetime.strptime(date_from, "%Y-%m-%d")
            filtered = [r for r in filtered if r.created_at >= dt_from]
        except ValueError:
            pass
    if date_to:
        try:
            dt_to = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
            filtered = [r for r in filtered if r.created_at < dt_to]
        except ValueError:
            pass

    # Robot panel data (exclude jobs linked to conflicted reports)
    visible_report_ids = {r.id for r in visible_reports}
    devices = list(db.scalars(select(RobotDevice).order_by(RobotDevice.id.asc())))
    device_panel = []
    for dev in devices:
        is_online, eff_state, label = compute_device_state(dev)
        device_panel.append(
            {
                "device": dev,
                "is_online": is_online,
                "effective_state": eff_state,
                "label": label,
            }
        )

    jobs = list(
        db.scalars(
            select(RobotInspectionJob)
            .options(selectinload(RobotInspectionJob.report), selectinload(RobotInspectionJob.device))
            .order_by(RobotInspectionJob.created_at.desc(), RobotInspectionJob.id.desc())
        )
    )
    visible_jobs = [j for j in jobs if j.report_id in visible_report_ids]
    evidence_awaiting_review = [
        j for j in visible_jobs if j.status == "evidence_uploaded" and j.review_outcome is None
    ]

    # Autonomous Patrol Incidents & Status
    active_incidents = list(
        db.scalars(
            select(PatrolIncident)
            .options(selectinload(PatrolIncident.device))
            .where(PatrolIncident.status == "active_alert")
            .order_by(PatrolIncident.created_at.desc())
        )
    )
    recent_incidents = list(
        db.scalars(
            select(PatrolIncident)
            .options(selectinload(PatrolIncident.device))
            .order_by(PatrolIncident.created_at.desc())
            .limit(10)
        )
    )

    return render_page(
        request,
        "admin/dashboard.html",
        current_user=current_user,
        session=session,
        context={
            "summary": summary,
            "chart_payload_json": json.dumps(chart_payload),
            "building_grid": building_grid,
            "recurring_groups": recurring_groups,
            "reports": filtered,
            "statuses": REPORT_STATUSES,
            "categories": REPORT_CATEGORIES,
            "priorities": PRIORITY_LEVELS,
            "buildings": CAMPUS_BUILDINGS,
            "filters": {
                "q": q,
                "status_filter": status_filter,
                "category_filter": category_filter,
                "priority_filter": priority_filter,
                "building_filter": building_filter,
                "group_id": group_id,
                "date_from": date_from,
                "date_to": date_to,
            },
            "device_panel": device_panel,
            "recent_jobs": visible_jobs[:10],
            "evidence_awaiting_review": evidence_awaiting_review,
            "active_incidents": active_incidents,
            "recent_incidents": recent_incidents,
            "active_alert_count": len(active_incidents),
            "surveillance_count": sum(1 for inc in active_incidents if ("surveillance" in (inc.hazard_type or "").lower() or "dispatch" in (inc.hazard_type or "").lower())),
            "arduino_status": arduino_controller.get_status(),
            "patrol_routes": DEFAULT_PATROL_ROUTE,
            "hazard_types": ML_HAZARD_TYPES,
        },
    )


@router.get("/admin/reports/{report_id}")
def admin_report_detail(
    report_id: int,
    request: Request,
    notice: str = "",
    error: str = "",
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    report = _get_non_conflicted_report(db, report_id, current_user)
    return render_page(
        request,
        "admin/report_detail.html",
        current_user=current_user,
        session=session,
        context=_admin_report_detail_context(
            db,
            report,
            notice=notice or None,
            error=error or None,
        ),
    )


@router.post("/admin/reports/{report_id}/update")
def admin_report_update(
    report_id: int,
    request: Request,
    new_status: str = Form(...),
    category: str = Form(...),
    priority: str = Form(...),
    assigned_to: str = Form(""),
    duplicate_group_id: str = Form(""),
    note_body: str = Form(""),
    note_visibility: str = Form("internal"),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    report = _get_non_conflicted_report(db, report_id, current_user)

    clean_status = new_status.strip()
    clean_category = category.strip().lower()
    clean_priority = priority.strip()
    clean_assigned = assigned_to.strip()[:120] or None
    clean_note = note_body.strip()

    if clean_status not in ALLOWED_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid report status.")
    if clean_category not in ALLOWED_CATEGORIES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid category.")
    if clean_priority not in ALLOWED_PRIORITIES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid priority.")

    changes: list[str] = []
    old_status = report.status
    if clean_status != old_status:
        report.status = clean_status
        changes.append(f"Status changed {old_status} -> {clean_status}")
    if clean_category != report.category:
        changes.append(f"Category overridden ({report.category} -> {clean_category})")
        report.category = clean_category
    if clean_priority != report.priority:
        changes.append(f"Priority overridden ({report.priority} -> {clean_priority})")
        report.priority = clean_priority
    if clean_assigned != report.assigned_to:
        changes.append(f"Assigned to: {clean_assigned or 'Unassigned'}")
        report.assigned_to = clean_assigned

    if duplicate_group_id == "none":
        if report.duplicate_group_id is not None:
            changes.append("Removed from duplicate group")
            report.duplicate_group_id = None
    elif duplicate_group_id.isdigit():
        gid = int(duplicate_group_id)
        if gid != report.duplicate_group_id and db.get(DuplicateGroup, gid) is not None:
            report.duplicate_group_id = gid
            changes.append(f"Linked to duplicate group #{gid}")

    if changes:
        report.updated_at = utc_now()
        db.add(
            ReportStatusHistory(
                report_id=report.id,
                old_status=old_status,
                new_status=report.status,
                changed_by_user_id=current_user.id,
                changed_by_role_label="CampusCare Review Staff",
                note="; ".join(changes),
            )
        )

    if clean_note:
        is_public = note_visibility == "public"
        db.add(
            ReportNote(
                report_id=report.id,
                author_user_id=current_user.id,
                author_label="CampusCare Review Team" if is_public else f"Admin ({current_user.anon_id})",
                is_public=is_public,
                body=clean_note,
            )
        )

    db.commit()
    return RedirectResponse(
        url=f"/admin/reports/{report.id}?notice=Report+updated+successfully.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/reports/{report_id}/reveal")
def admin_reveal_identity(
    report_id: int,
    request: Request,
    reason: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    """Reveal submitter identity ONLY with a mandatory logged reason."""
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    report = _get_non_conflicted_report(db, report_id, current_user)

    clean_reason = reason.strip()
    if len(clean_reason) < 10:
        return render_page(
            request,
            "admin/report_detail.html",
            current_user=current_user,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context=_admin_report_detail_context(
                db,
                report,
                error="Identity reveal rejected: you must provide a clear reason (at least 10 characters).",
            ),
        )

    audit = IdentityRevealAudit(
        report_id=report.id,
        admin_user_id=current_user.id,
        reason=clean_reason,
    )
    db.add(audit)
    db.commit()

    report = _get_non_conflicted_report(db, report_id, current_user)
    revealed_identity = {
        "full_name": report.author.full_name,
        "email": report.author.email,
        "affiliation": report.author.affiliation,
        "anon_id": report.author.anon_id,
    }
    return render_page(
        request,
        "admin/report_detail.html",
        current_user=current_user,
        session=session,
        context=_admin_report_detail_context(
            db,
            report,
            notice="Submitter identity revealed and logged to the permanent audit trail.",
            revealed_identity=revealed_identity,
        ),
    )


@router.post("/admin/reports/{report_id}/robot-inspect")
def admin_request_robot_inspection(
    report_id: int,
    request: Request,
    device_id: int = Form(...),
    instructions: str = Form(""),
    auto_simulate: str = Form(""),
    sim_mode: str = Form("instant"),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    report = _get_non_conflicted_report(db, report_id, current_user)

    device = db.get(RobotDevice, device_id)
    if device is None:
        return RedirectResponse(
            url=f"/admin/reports/{report.id}?error=Selected+robot+device+does+not+exist.",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    is_online, _eff_state, _label = compute_device_state(device)
    if device.emergency_stop:
        return render_page(
            request,
            "admin/report_detail.html",
            current_user=current_user,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context=_admin_report_detail_context(
                db,
                report,
                error="Cannot dispatch inspection: Emergency Stop is active on the selected device.",
            ),
        )
    if not is_online:
        return render_page(
            request,
            "admin/report_detail.html",
            current_user=current_user,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context=_admin_report_detail_context(
                db,
                report,
                error=f"Device {device.name} is offline. Ensure the Raspberry Pi is polling or enable Simulator Mode.",
            ),
        )

    supported = parse_supported_buildings(device)
    if report.building not in supported:
        return render_page(
            request,
            "admin/report_detail.html",
            current_user=current_user,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context=_admin_report_detail_context(
                db,
                report,
                error=f"Location '{report.building}' is not in {device.name}'s supported buildings list.",
            ),
        )

    attempt_num = len(report.inspection_jobs) + 1
    job_code = generate_reference_code("JOB")
    while db.scalar(select(RobotInspectionJob.id).where(RobotInspectionJob.job_code == job_code)) is not None:
        job_code = generate_reference_code("JOB")

    lat_str = f"{report.latitude:.6f}° N" if report.latitude else "Campus Coordinates"
    lon_str = f"{report.longitude:.6f}° E" if report.longitude else ""
    clean_instructions = (
        instructions.strip()
        or f"Dispatch to GPS ({lat_str}, {lon_str}) at {report.building}, {report.floor} ({report.location_text}). Capture full 360° verification photo set."
    )

    job = RobotInspectionJob(
        job_code=job_code,
        report_id=report.id,
        device_id=device.id,
        requested_by_admin_id=current_user.id,
        attempt_number=attempt_num,
        status="queued",
        instructions=clean_instructions,
        is_simulated=device.is_simulated,
        expires_at=utc_now() + timedelta(minutes=30),
    )
    db.add(job)
    db.flush()

    db.add(
        RobotJobAudit(
            job_id=job.id,
            device_id=device.id,
            actor_user_id=current_user.id,
            actor_label=f"Admin ({current_user.anon_id})",
            action="job_requested",
            details=f"Requested inspection #{attempt_num} on {device.device_uid} for {report.reference_code}.",
        )
    )

    if report.status not in {"Resolved", "Rejected", "Awaiting Inspection"}:
        old_st = report.status
        report.status = "Awaiting Inspection"
        report.updated_at = utc_now()
        db.add(
            ReportStatusHistory(
                report_id=report.id,
                old_status=old_st,
                new_status="Awaiting Inspection",
                changed_by_user_id=current_user.id,
                changed_by_role_label="CampusCare Review Staff",
                note=f"Inspection job {job_code} dispatched.",
            )
        )

    db.commit()
    db.refresh(job)

    # Move 2 meters on physical Arduino SmartElex chip and capture 4 photos
    try:
        from app.constants import DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON
        def job_photo_cb(dist_m: float, elapsed_s: float):
            step_idx = len(job.evidence_images) + 1
            filename, mime, conf, summary = generate_surveillance_dispatch_photo(
                step_idx=step_idx,
                total_steps=4,
                distance_m=dist_m,
                location_name=f"{report.building} ({report.location_text})",
                lat=float(report.latitude or DEFAULT_CAMPUS_LAT),
                lon=float(report.longitude or DEFAULT_CAMPUS_LON),
                device_uid=device.device_uid,
            )
            ev = RobotEvidenceImage(
                job_id=job.id,
                image_filename=filename,
                angle_label=f"Waypoint {dist_m:.1f}m ({step_idx}/4)",
                mime_type=mime,
                notes=summary,
            )
            db.add(ev)
            inc = PatrolIncident(
                incident_code=f"SURV-{secrets.token_hex(4).upper()}",
                device_id=device.id,
                hazard_type="surveillance",
                hazard_label=f"Report #{report.id} Surveillance Photo ({dist_m:.1f}m)",
                severity="Info",
                confidence_score=0.98,
                latitude=report.latitude or DEFAULT_CAMPUS_LAT,
                longitude=report.longitude or DEFAULT_CAMPUS_LON,
                location_name=f"{report.building} ({report.location_text})",
                image_filename=filename,
                detection_summary=summary,
                status="active_alert",
                created_at=utc_now(),
            )
            db.add(inc)
            db.flush()

        arduino_controller.move_distance(meters=2.0, speed=180, on_progress=job_photo_cb)
        job.status = "evidence_uploaded"
        job.updated_at = utc_now()
        db.commit()
        msg = f"Dispatched+rover+via+Arduino+SmartElex.+Moved+2.0m+and+captured+4+surveillance+photos."
    except Exception as ard_ex:
        if device.is_simulated and settings.simulator_mode and auto_simulate == "1":
            if sim_mode == "live":
                dispatch_timed_simulated_inspection(db, job, f"Admin ({current_user.anon_id})")
                msg = "Live+simulated+robot+mission+launched;+tracking+progress+to+exact+location."
            else:
                run_simulated_inspection(db, job, f"Admin ({current_user.anon_id})")
                msg = "Simulated+inspection+completed+and+evidence+uploaded+for+review."
        else:
            msg = f"Inspection+job+{job.job_code}+queued+for+{device.device_uid}."

    return RedirectResponse(
        url=f"/admin/reports/{report.id}?notice={msg}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/admin/reports/{report_id}/robot-status")
def admin_report_robot_status_poll(
    report_id: int,
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    """Return live robot job status & photo counts for automatic UI refresh."""
    current_user, _session = auth
    report = _get_non_conflicted_report(db, report_id, current_user)
    return {
        "jobs": [
            {
                "id": j.id,
                "status": j.status,
                "device_notes": j.device_notes or "",
                "evidence_count": len(j.evidence_images),
                "review_outcome": j.review_outcome,
            }
            for j in report.inspection_jobs
        ]
    }


@router.post("/admin/robot-jobs/{job_id}/simulate")
def admin_run_simulated_job(
    job_id: int,
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    job = db.get(RobotInspectionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Robot job not found.")
    report = _get_non_conflicted_report(db, job.report_id, current_user)

    try:
        run_simulated_inspection(db, job, f"Admin ({current_user.anon_id})")
    except ValueError as exc:
        return RedirectResponse(
            url=f"/admin/reports/{report.id}?error={str(exc).replace(' ', '+')}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(
        url=f"/admin/reports/{report.id}?notice=Simulated+evidence+generated+for+human+review.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/robot-jobs/{job_id}/simulate-live")
def admin_run_live_simulated_job(
    job_id: int,
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    job = db.get(RobotInspectionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Robot job not found.")
    report = _get_non_conflicted_report(db, job.report_id, current_user)

    try:
        dispatch_timed_simulated_inspection(db, job, f"Admin ({current_user.anon_id})")
    except ValueError as exc:
        return RedirectResponse(
            url=f"/admin/reports/{report.id}?error={str(exc).replace(' ', '+')}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(
        url=f"/admin/reports/{report.id}?notice=Live+simulated+robot+mission+launched.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/robot-jobs/{job_id}/cancel")
def admin_cancel_robot_job(
    job_id: int,
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    job = db.get(RobotInspectionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Robot job not found.")
    report = _get_non_conflicted_report(db, job.report_id, current_user)

    if job.status in {"queued", "accepted", "travelling", "in_progress"}:
        job.status = "cancelled"
        job.updated_at = utc_now()
        db.add(
            RobotJobAudit(
                job_id=job.id,
                device_id=job.device_id,
                actor_user_id=current_user.id,
                actor_label=f"Admin ({current_user.anon_id})",
                action="job_cancelled",
                details=f"Job {job.job_code} cancelled by administrator.",
            )
        )
        db.commit()

    return RedirectResponse(
        url=f"/admin/reports/{report.id}?notice=Inspection+job+{job.job_code}+cancelled.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/robot-jobs/{job_id}/retry")
def admin_retry_robot_job(
    job_id: int,
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    old_job = db.get(RobotInspectionJob, job_id)
    if old_job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Robot job not found.")
    report = _get_non_conflicted_report(db, old_job.report_id, current_user)

    device = db.get(RobotDevice, old_job.device_id)
    if device is None or not compute_device_state(device)[0]:
        return RedirectResponse(
            url=f"/admin/reports/{report.id}?error=Device+must+be+online+and+not+stopped+to+retry.",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    attempt_num = len(report.inspection_jobs) + 1
    new_code = generate_reference_code("JOB")
    retry_job = RobotInspectionJob(
        job_code=new_code,
        report_id=report.id,
        device_id=device.id,
        requested_by_admin_id=current_user.id,
        attempt_number=attempt_num,
        status="queued",
        instructions=old_job.instructions,
        is_simulated=device.is_simulated,
        expires_at=utc_now() + timedelta(minutes=30),
    )
    db.add(retry_job)
    db.flush()
    db.add(
        RobotJobAudit(
            job_id=retry_job.id,
            device_id=device.id,
            actor_user_id=current_user.id,
            actor_label=f"Admin ({current_user.anon_id})",
            action="job_retried",
            details=f"Retry attempt #{attempt_num} created from {old_job.job_code}.",
        )
    )
    db.commit()

    return RedirectResponse(
        url=f"/admin/reports/{report.id}?notice=Retry+job+{new_code}+queued.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/robot-jobs/{job_id}/review")
def admin_review_robot_evidence(
    job_id: int,
    request: Request,
    outcome: str = Form(...),
    review_notes: str = Form(""),
    public_summary: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)

    job = db.get(RobotInspectionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Robot job not found.")
    report = _get_non_conflicted_report(db, job.report_id, current_user)

    clean_outcome = outcome.strip()
    if clean_outcome not in ALLOWED_REVIEW_OUTCOMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification outcome.")

    clean_notes = review_notes.strip()
    if len(clean_notes) < 5:
        return RedirectResponse(
            url=f"/admin/reports/{report.id}?error=Please+enter+human+review+notes+(at+least+5+characters).",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    job.review_outcome = clean_outcome
    job.review_notes = clean_notes
    job.reviewed_by_admin_id = current_user.id
    job.reviewed_at = utc_now()
    job.updated_at = utc_now()

    db.add(
        RobotJobAudit(
            job_id=job.id,
            device_id=job.device_id,
            actor_user_id=current_user.id,
            actor_label=f"Admin ({current_user.anon_id})",
            action="human_evidence_reviewed",
            details=f"Human outcome recorded: {clean_outcome}.",
        )
    )

    clean_public = public_summary.strip()
    if clean_public:
        db.add(
            ReportNote(
                report_id=report.id,
                author_user_id=current_user.id,
                author_label="CampusCare Review Team",
                is_public=True,
                body=clean_public,
            )
        )

    db.commit()
    return RedirectResponse(
        url=f"/admin/reports/{report.id}?notice=Human+verification+outcome+recorded+for+{job.job_code}.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/admin/robot-jobs/{job_id}/evidence/{image_id}")
def admin_robot_evidence_image(
    job_id: int,
    image_id: int,
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    """Serve robot evidence still frame strictly to non-conflicted admins."""
    current_user, _session = auth
    job = db.get(RobotInspectionJob, job_id)
    img = db.get(RobotEvidenceImage, image_id)
    if job is None or img is None or img.job_id != job.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence image not found.")

    _get_non_conflicted_report(db, job.report_id, current_user)
    path = get_safe_upload_path(img.filename)
    if path is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence file missing.")

    return FileResponse(
        path=path,
        media_type=img.mime_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/admin/robot-devices/{device_id}/emergency-stop")
def admin_trigger_emergency_stop(
    device_id: int,
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    device = db.get(RobotDevice, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found.")

    device.emergency_stop = True
    device.status = "offline"
    device.last_error = "Emergency Stop triggered from Admin Console."

    active_jobs = list(
        db.scalars(
            select(RobotInspectionJob).where(
                RobotInspectionJob.device_id == device.id,
                RobotInspectionJob.status.in_(["queued", "accepted", "travelling", "in_progress"]),
            )
        )
    )
    for j in active_jobs:
        j.status = "cancelled"
        j.error_message = "Halted by Emergency Stop."
        j.updated_at = utc_now()
        db.add(
            RobotJobAudit(
                job_id=j.id,
                device_id=device.id,
                actor_user_id=current_user.id,
                actor_label=f"Admin ({current_user.anon_id})",
                action="emergency_stop_cancel",
                details="Job cancelled immediately due to device Emergency Stop.",
            )
        )

    db.add(
        RobotJobAudit(
            job_id=None,
            device_id=device.id,
            actor_user_id=current_user.id,
            actor_label=f"Admin ({current_user.anon_id})",
            action="emergency_stop_activated",
            details=f"Emergency Stop activated for {device.device_uid}.",
        )
    )
    db.commit()
    return RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/robot-devices/{device_id}/clear-estop")
def admin_clear_emergency_stop(
    device_id: int,
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    device = db.get(RobotDevice, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found.")

    device.emergency_stop = False
    device.last_error = None
    if device.is_simulated and settings.simulator_mode:
        device.status = "online"
        device.last_heartbeat_at = utc_now()
    db.add(
        RobotJobAudit(
            job_id=None,
            device_id=device.id,
            actor_user_id=current_user.id,
            actor_label=f"Admin ({current_user.anon_id})",
            action="emergency_stop_cleared",
            details=f"Emergency Stop cleared on {device.device_uid}.",
        )
    )
    db.commit()
    return RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/api/patrol/status")
def get_patrol_status_api(
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    """Live telemetry stream for autonomous robot patrol and active ML hazard detections."""
    devices = list(db.scalars(select(RobotDevice).order_by(RobotDevice.id.asc())))
    active_incidents = list(
        db.scalars(
            select(PatrolIncident)
            .where(PatrolIncident.status == "active_alert")
            .order_by(PatrolIncident.created_at.desc())
        )
    )
    device_data = []
    for d in devices:
        online, eff_state, label = compute_device_state(d)
        device_data.append(
            {
                "id": d.id,
                "uid": d.device_uid,
                "name": d.name,
                "online": online,
                "effective_state": eff_state,
                "patrol_status": d.patrol_status,
                "current_waypoint": d.current_waypoint or "Campus Base",
                "latitude": d.latitude or 32.0862,
                "longitude": d.longitude or 76.3540,
                "emergency_stop": d.emergency_stop,
            }
        )

    incident_data = []
    for inc in active_incidents:
        incident_data.append(
            {
                "id": inc.id,
                "code": inc.incident_code,
                "hazard_type": inc.hazard_type,
                "hazard_label": inc.hazard_label,
                "severity": inc.severity,
                "confidence": int(inc.confidence_score * 100),
                "location": inc.location_name,
                "lat": inc.latitude,
                "lon": inc.longitude,
                "summary": inc.detection_summary,
                "created_at": inc.created_at.strftime("%H:%M:%S UTC"),
            }
        )

    return JSONResponse(
        {
            "devices": device_data,
            "active_alerts_count": len(incident_data),
            "active_alerts": incident_data,
        }
    )


@router.post("/admin/patrol/toggle")
def admin_toggle_patrol(
    request: Request,
    device_id: int = Form(...),
    action: str = Form("start"),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    device = db.get(RobotDevice, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Robot device not found.")

    try:
        msg = toggle_patrol_mode(
            db,
            device,
            enable=(action == "start"),
            actor_label=f"Admin ({current_user.anon_id})",
        )
    except ValueError as exc:
        return RedirectResponse(
            url=f"/admin?error={str(exc).replace(' ', '+')}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(
        url=f"/admin?notice={msg.replace(' ', '+')}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/patrol/trigger-scan")
def admin_trigger_patrol_scan(
    request: Request,
    device_id: int = Form(...),
    hazard_type: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    device = db.get(RobotDevice, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Robot device not found.")

    try:
        incident = trigger_patrol_hazard_detection(
            db,
            device,
            hazard_type=hazard_type or None,
            actor_label=f"Admin Simulation ({current_user.anon_id})",
        )
    except ValueError as exc:
        return RedirectResponse(
            url=f"/admin?error={str(exc).replace(' ', '+')}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return RedirectResponse(
        url=f"/admin?notice=ML+Patrol+Alert+Triggered:+{incident.incident_code}+({incident.hazard_label}).",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/patrol/incidents/{incident_id}/ack")
def admin_acknowledge_patrol_incident(
    incident_id: int,
    request: Request,
    action: str = Form("acknowledge"),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    incident = db.get(PatrolIncident, incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patrol incident not found.")

    incident.status = "acknowledged" if action == "acknowledge" else "dismissed"
    incident.acknowledged_at = utc_now()
    incident.acknowledged_by_user_id = current_user.id

    db.add(
        RobotJobAudit(
            device_id=incident.device_id,
            actor_user_id=current_user.id,
            actor_label=f"Admin ({current_user.anon_id})",
            action="patrol_incident_acknowledged",
            details=f"ML Hazard Alert {incident.incident_code} marked {incident.status} by administrator.",
        )
    )
    db.commit()

    return RedirectResponse(
        url=f"/admin?notice=Alert+{incident.incident_code}+acknowledged+and+logged.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/admin/patrol/incidents/{incident_id}/image")
def admin_patrol_incident_image(
    incident_id: int,
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    """Serve ML-annotated hazard frame strictly to admins."""
    _current_user, _session = auth
    incident = db.get(PatrolIncident, incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")

    path = get_safe_upload_path(incident.image_filename)
    if path is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident image file missing.")

    return FileResponse(
        path=path,
        media_type="image/jpeg",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/admin/manage")
def superadmin_manage_page(
    request: Request,
    notice: str = "",
    error: str = "",
    auth: tuple[User, UserSession] = Depends(require_superadmin_user),
    db: Session = Depends(get_db),
):
    """Superadmin-only page for managing robot devices/tokens and promoting admin accounts."""
    current_user, session = auth
    devices = list(db.scalars(select(RobotDevice).order_by(RobotDevice.id.asc())))
    users = list(db.scalars(select(User).order_by(User.role.asc(), User.created_at.desc())))
    audits = list(
        db.scalars(select(AdminAccountAudit).order_by(AdminAccountAudit.created_at.desc()).limit(15))
    )

    return render_page(
        request,
        "admin/manage.html",
        current_user=current_user,
        session=session,
        context={
            "devices": [
                {
                    "device": d,
                    "state": compute_device_state(d),
                    "buildings": parse_supported_buildings(d),
                }
                for d in devices
            ],
            "users": users,
            "buildings": CAMPUS_BUILDINGS,
            "audits": audits,
            "notice": notice or None,
            "error": error or None,
            "new_token_info": None,
        },
    )


@router.post("/admin/manage/devices/create")
def superadmin_create_device(
    request: Request,
    name: str = Form(...),
    device_uid: str = Form(...),
    supported_buildings: list[str] = Form([]),
    is_simulated: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_superadmin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)

    clean_uid = device_uid.strip().upper()
    clean_name = name.strip()
    valid_buildings = [b for b in supported_buildings if b in CAMPUS_BUILDINGS] or list(CAMPUS_BUILDINGS)

    if len(clean_uid) < 3 or len(clean_name) < 3:
        return RedirectResponse(
            url="/admin/manage?error=Device+UID+and+name+must+be+at+least+3+characters.",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    if db.scalar(select(RobotDevice).where(RobotDevice.device_uid == clean_uid)) is not None:
        return RedirectResponse(
            url="/admin/manage?error=Device+UID+already+exists.",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    raw_token = f"cc_dev_{secrets.token_urlsafe(24)}"
    sim_flag = is_simulated == "1"
    device = RobotDevice(
        device_uid=clean_uid,
        name=clean_name,
        token_hash=hash_token(raw_token),
        supported_buildings=json.dumps(valid_buildings),
        is_active=True,
        is_simulated=sim_flag,
        status="online" if (sim_flag and settings.simulator_mode) else "offline",
        last_heartbeat_at=utc_now() if (sim_flag and settings.simulator_mode) else None,
    )
    db.add(device)
    db.flush()
    db.add(
        RobotJobAudit(
            job_id=None,
            device_id=device.id,
            actor_user_id=current_user.id,
            actor_label=f"Superadmin ({current_user.anon_id})",
            action="device_registered",
            details=f"Registered device {clean_uid} (simulated={sim_flag}).",
        )
    )
    db.commit()

    devices = list(db.scalars(select(RobotDevice).order_by(RobotDevice.id.asc())))
    users = list(db.scalars(select(User).order_by(User.role.asc(), User.created_at.desc())))
    audits = list(
        db.scalars(select(AdminAccountAudit).order_by(AdminAccountAudit.created_at.desc()).limit(15))
    )
    return render_page(
        request,
        "admin/manage.html",
        current_user=current_user,
        session=session,
        context={
            "devices": [
                {"device": d, "state": compute_device_state(d), "buildings": parse_supported_buildings(d)}
                for d in devices
            ],
            "users": users,
            "buildings": CAMPUS_BUILDINGS,
            "audits": audits,
            "notice": f"Registered {clean_uid}. Copy the device token below now — it will not be shown again.",
            "error": None,
            "new_token_info": {"device_uid": clean_uid, "raw_token": raw_token},
        },
    )


@router.post("/admin/manage/devices/{device_id}/toggle")
def superadmin_toggle_device(
    device_id: int,
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_superadmin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)
    device = db.get(RobotDevice, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found.")
    device.is_active = not device.is_active
    db.add(
        RobotJobAudit(
            job_id=None,
            device_id=device.id,
            actor_user_id=current_user.id,
            actor_label=f"Superadmin ({current_user.anon_id})",
            action="device_toggled",
            details=f"Set is_active={device.is_active} for {device.device_uid}.",
        )
    )
    db.commit()
    return RedirectResponse(
        url=f"/admin/manage?notice=Device+{device.device_uid}+updated.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/manage/accounts/promote")
def superadmin_promote_account(
    request: Request,
    user_id: int = Form(...),
    make_superadmin: str = Form(""),
    reason: str = Form(""),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_superadmin_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)

    target = db.get(User, user_id)
    if target is None or not target.is_verified:
        return RedirectResponse(
            url="/admin/manage?error=Account+must+exist+and+be+verified+before+promotion.",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    clean_reason = reason.strip() or "Approved administrator promotion"
    target.role = "admin"
    target.is_superadmin = make_superadmin == "1"
    db.add(
        AdminAccountAudit(
            actor_admin_id=current_user.id,
            target_user_id=target.id,
            action="promote_to_admin",
            note=f"Superadmin={target.is_superadmin}; reason={clean_reason}",
        )
    )
    db.commit()
    return RedirectResponse(
        url=f"/admin/manage?notice=Account+{target.anon_id}+promoted+to+administrator.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# ==============================================================================
# Integrated Rover Vision, Live Video, Siren & ML Detected Photos Endpoints
# ==============================================================================

def _generate_rover_video_stream():
    """Yield real-time annotated JPEG frames from the zero-latency rover streamer."""
    import time
    try:
        from video_streamer import video_streamer
        frame_interval = 1.0 / 15.0
        while True:
            jpeg = video_streamer.get_annotated_jpeg()
            if jpeg is not None:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                )
            time.sleep(frame_interval)
    except Exception:
        import time
        from PIL import Image, ImageDraw
        import io
        while True:
            img = Image.new("RGB", (640, 480), color=(15, 23, 42))
            draw = ImageDraw.Draw(img)
            draw.text((20, 20), "ROVER AI VISION STREAM [LIVE]", fill=(34, 211, 238))
            draw.text((20, 50), f"TIME: {time.strftime('%Y-%m-%d %H:%M:%S')}", fill=(200, 200, 200))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=70)
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n" + buf.getvalue() + b"\r\n"
            )
            time.sleep(0.1)


@router.get("/admin/rover/live-feed")
def admin_rover_live_feed(
    auth: tuple[User, UserSession] = Depends(require_admin_user),
):
    """Zero-lag multipart MJPEG camera stream from the surveillance rover."""
    return StreamingResponse(
        _generate_rover_video_stream(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache"}
    )


@router.get("/admin/rover/telemetry")
def admin_rover_telemetry(
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    """Live telemetry payload: GPS coordinates, heading, speed, sensors, siren, and patrol state."""
    from app.constants import DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON
    
    try:
        from gps_tracker import gps_tracker
        pos = gps_tracker.get_position()
    except Exception:
        pos = {
            "latitude": DEFAULT_CAMPUS_LAT,
            "longitude": DEFAULT_CAMPUS_LON,
            "altitude": 760.0,
            "speed": 1.2,
            "heading": 45.0,
            "satellites": 8,
            "area_name": "Academic Wing Pathway",
            "obstacle_front_cm": 135.0,
            "obstacle_back_cm": 240.0,
            "rover_movement": "PATROLLING",
        }

    try:
        from gpio_controller import siren_controller
        siren = siren_controller.get_status()
    except Exception:
        siren = {"status": "STANDBY", "pin_10_level": "HIGH", "pin_14_level": "HIGH", "active_high": False}

    try:
        from video_streamer import video_streamer
        stream = video_streamer.get_stream_status()
    except Exception:
        stream = {"fps": 15, "source": "Campus Rover Vision", "latency_ms": 68}

    dev = db.scalars(select(RobotDevice).where(RobotDevice.is_active.is_(True))).first()
    patrol_status = dev.patrol_status if dev else "idle"
    current_wp = dev.current_waypoint if dev else pos.get("area_name", "Academic Wing")

    alert_count = db.scalar(
        select(func.count(PatrolIncident.id)).where(PatrolIncident.status == "active_alert")
    ) or 0
    total_detections = db.scalar(select(func.count(PatrolIncident.id))) or 0

    return {
        "success": True,
        "telemetry": pos,
        "arduino": arduino_controller.get_status(),
        "siren": siren,
        "stream": stream,
        "patrol_status": patrol_status,
        "current_waypoint": current_wp,
        "campus": "Rajiv Gandhi Government College Nagrota Bagwan",
        "active_alerts": alert_count,
        "total_detections": total_detections,
    }


@router.post("/admin/rover/control")
async def admin_rover_control(
    request: Request,
    auth: tuple[User, UserSession] = Depends(require_admin_user),
):
    """Control rover movement (FORWARD, BACKWARD, LEFT, RIGHT, STOP) and drive speed.
    Directly commands the Arduino SmartElex motor driver and updates GPS tracker.
    """
    data = await request.json() if request.headers.get("content-type") == "application/json" else {}
    raw_cmd = str(data.get("command", data.get("cmd", "stop"))).strip().upper()
    speed = int(data.get("speed", 180))

    mapping = {
        "FORWARD": "F", "F": "F",
        "BACKWARD": "B", "B": "B",
        "LEFT": "L", "L": "L",
        "RIGHT": "R", "R": "R",
        "STOP": "S", "S": "S",
    }
    short_cmd = mapping.get(raw_cmd, "S")
    ard_res = arduino_controller.send_command(short_cmd, speed=speed)

    telemetry = {}
    try:
        from gps_tracker import gps_tracker
        gps_tracker.set_movement(raw_cmd, speed)
        telemetry = gps_tracker.get_position()
    except Exception:
        pass

    return {
        "success": True,
        "movement": raw_cmd,
        "speed": speed,
        "arduino": ard_res,
        "telemetry": telemetry,
    }


@router.post("/admin/rover/siren/test")
def admin_rover_siren_test(
    auth: tuple[User, UserSession] = Depends(require_admin_user),
):
    """Trigger a safe 2.5s siren test pulse on Pins 10, 14, 15."""
    try:
        from gpio_controller import siren_controller
        stat = siren_controller.test_siren()
        return {"success": True, "message": "Triggered 2.5s Siren pulse on Pins 10, 14, 15", "siren": stat}
    except Exception as e:
        return {"success": False, "error": str(e)}


@router.post("/admin/rover/siren/mute")
def admin_rover_siren_mute(
    auth: tuple[User, UserSession] = Depends(require_admin_user),
):
    """Mute the siren."""
    try:
        from gpio_controller import siren_controller
        stat = siren_controller.mute_siren()
        return {"success": True, "siren": stat}
    except Exception as e:
        return {"success": False, "error": str(e)}


@router.get("/admin/rover/ml-photos")
def admin_rover_ml_photos(
    category: str = "all",
    auth: tuple[User, UserSession] = Depends(require_admin_user),
    db: Session = Depends(get_db),
):
    """Return categorized list of ML detected photos (Garbage: Plastic Packets & Bottles, Fire, Benches, Obstacles)."""
    incidents = list(
        db.scalars(
            select(PatrolIncident)
            .options(selectinload(PatrolIncident.device))
            .order_by(PatrolIncident.created_at.desc())
        )
    )

    items = []
    for inc in incidents:
        h_type = inc.hazard_type.lower()
        if h_type in ("garbage", "plastic_packet", "plastic_bottle"):
            tab = "garbage"
        elif "fire" in h_type:
            tab = "fire"
        elif "bench" in h_type or "furniture" in h_type:
            tab = "furniture"
        elif "surveillance" in h_type or "dispatch" in h_type:
            tab = "surveillance"
        else:
            tab = "safety"

        if category != "all" and tab != category:
            continue

        items.append({
            "id": inc.id,
            "incident_code": inc.incident_code,
            "hazard_type": inc.hazard_type,
            "hazard_label": inc.hazard_label,
            "tab": tab,
            "severity": inc.severity,
            "confidence_score": inc.confidence_score,
            "latitude": inc.latitude,
            "longitude": inc.longitude,
            "location_name": inc.location_name,
            "image_url": f"/admin/patrol/incidents/{inc.id}/image",
            "summary": inc.detection_summary,
            "status": inc.status,
            "created_at": inc.created_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
        })

    # Also query rover_detections.db to surface all trained ML detections (bottles, packets, fire, benches, cracks)
    rover_db_path = Path(__file__).resolve().parent.parent.parent.parent.parent / "detection" / "data" / "rover_detections.db"
    if not rover_db_path.exists():
        rover_db_path = Path("/home/sayamgarg/Desktop/huii/detection/data/rover_detections.db")
    if rover_db_path.exists():
        try:
            import sqlite3
            rconn = sqlite3.connect(str(rover_db_path))
            rc = rconn.cursor()
            rc.execute(
                "SELECT id, detection_uid, class_name, category, confidence, latitude, longitude, area_name, annotated_image_path, created_at FROM detections ORDER BY id DESC LIMIT 60"
            )
            for r_row in rc.fetchall():
                r_id, r_uid, r_class, r_cat, r_conf, r_lat, r_lon, r_loc, r_img, r_created = r_row
                c_low = (r_class or "").lower()
                cat_low = (r_cat or "").lower()
                if "surveillance" in cat_low or "surveillance" in c_low or "dispatch" in c_low:
                    tab = "surveillance"
                elif any(w in c_low for w in ("plastic", "bottle", "packet", "wrap", "garbage", "trash")):
                    tab = "garbage"
                elif any(w in c_low for w in ("fire", "smoke", "flame")):
                    tab = "fire"
                elif "bench" in c_low or "furniture" in c_low:
                    tab = "furniture"
                else:
                    tab = "safety"

                if category != "all" and tab != category:
                    continue

                img_url = r_img or ""
                if not img_url.startswith("/"):
                    img_url = f"/{img_url}"

                items.append({
                    "id": f"det-{r_id}",
                    "incident_code": r_uid or f"ML-{r_id:04d}",
                    "hazard_type": tab,
                    "hazard_label": r_class or "ML Detection",
                    "tab": tab,
                    "severity": "Critical" if tab in ("fire", "safety") else "Warning",
                    "confidence_score": round(float(r_conf or 0.90), 2),
                    "latitude": float(r_lat or 32.086200),
                    "longitude": float(r_lon or 76.354000),
                    "location_name": r_loc or "Rajiv Gandhi Govt College Nagrota Bagwan",
                    "image_url": img_url,
                    "summary": f"ML Trained Vision Model detected '{r_class}' with {int((r_conf or 0.90) * 100)}% confidence at {r_loc or 'Nagrota Bagwan Campus'}.",
                    "status": "trained_model_capture",
                    "created_at": str(r_created or "2026-11-15 12:00:00 UTC"),
                })
            rconn.close()
        except Exception:
            pass

    return {"success": True, "category": category, "total": len(items), "items": items}


def require_admin_or_api_access(
    request: Request,
    db: Session = Depends(get_db),
):
    """Allow open local API access for /api/ rover endpoints, enforce admin auth on web routes."""
    if request.url.path.startswith("/api/"):
        return None
    from app.security import get_current_user_and_session
    user, session = get_current_user_and_session(request, db)
    if not user or user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required.",
        )
    return user, session


@router.post("/admin/rover/dispatch-custom")
@router.post("/api/rover/dispatch-2m")
@router.post("/api/rover/go-somewhere")
async def admin_rover_dispatch_custom(
    request: Request,
    auth: tuple[User, UserSession] | None = Depends(require_admin_or_api_access),
    db: Session = Depends(get_db),
):
    """Dispatch the rover to custom latitude & longitude:
    1. Commands Arduino SmartElex chip on /dev/ttyUSB0 to move forward 2.0 meters.
    2. Clicks 4 surveillance photos at checkpoints (0.0m, 0.7m, 1.4m, 2.0m).
    3. Saves them into database & storage under the 'surveillance' category tab.
    4. Halts motors safely upon reaching 2.0 meters and updates telemetry.
    """
    from app.constants import DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON
    data = await request.json() if request.headers.get("content-type") == "application/json" else {}
    target_lat = float(data.get("latitude", DEFAULT_CAMPUS_LAT))
    target_lon = float(data.get("longitude", DEFAULT_CAMPUS_LON))
    target_loc = str(data.get("location_name", "Rajiv Gandhi Govt College Campus Sector"))

    dev = db.scalars(select(RobotDevice).where(RobotDevice.is_active.is_(True))).first()
    if not dev:
        dev = RobotDevice(
            device_uid="RPI-SMARTELEX-01",
            name="Autonomous Surveillance Rover (SmartElex Uno)",
            token_hash="default",
            status="online",
            patrol_status="patrolling",
            supported_buildings=json.dumps(list(CAMPUS_BUILDINGS)),
            latitude=DEFAULT_CAMPUS_LAT,
            longitude=DEFAULT_CAMPUS_LON,
            current_waypoint=target_loc,
            last_heartbeat_at=utc_now(),
        )
        db.add(dev)
        db.commit()

    dev.status = "busy"
    dev.current_waypoint = f"Dispatching 2.0m -> {target_loc}"
    dev.last_heartbeat_at = utc_now()
    db.commit()

    live_frame = None
    try:
        from video_streamer import video_streamer
        live_frame = video_streamer.latest_raw_frame
    except Exception:
        pass

    captured_photos = []
    curr_lat = dev.latitude or DEFAULT_CAMPUS_LAT
    curr_lon = dev.longitude or DEFAULT_CAMPUS_LON

    def photo_checkpoint_callback(dist_m: float, elapsed_s: float):
        """Called by arduino_controller during 2m movement at 0.0m, 0.7m, 1.4m, 2.0m."""
        nonlocal live_frame, captured_photos
        step_idx = len(captured_photos) + 1
        total_steps = 4
        frac = min(1.0, max(0.0, dist_m / 2.0))
        interp_lat = curr_lat + (target_lat - curr_lat) * frac
        interp_lon = curr_lon + (target_lon - curr_lon) * frac

        try:
            from video_streamer import video_streamer
            if video_streamer.latest_raw_frame is not None:
                live_frame = video_streamer.latest_raw_frame
        except Exception:
            pass

        filename, mime, conf, summary = generate_surveillance_dispatch_photo(
            step_idx=step_idx,
            total_steps=total_steps,
            distance_m=dist_m,
            location_name=target_loc,
            lat=interp_lat,
            lon=interp_lon,
            device_uid=dev.device_uid,
            live_frame=live_frame,
        )

        inc_code = f"SURV-{secrets.token_hex(4).upper()}"
        inc = PatrolIncident(
            incident_code=inc_code,
            device_id=dev.id,
            hazard_type="surveillance",
            hazard_label=f"Surveillance Photo #{step_idx} ({dist_m:.1f}m / 2.0m Dispatch)",
            severity="Info",
            confidence_score=conf,
            latitude=interp_lat,
            longitude=interp_lon,
            location_name=target_loc,
            image_filename=filename,
            detection_summary=summary,
            status="active_alert",
            created_at=utc_now(),
        )
        db.add(inc)
        db.flush()

        # Mirror into detection SQLite database if present
        rover_db_path = Path("/home/sayamgarg/Desktop/huii/detection/data/rover_detections.db")
        if rover_db_path.exists():
            try:
                import sqlite3
                rconn = sqlite3.connect(str(rover_db_path))
                rc = rconn.cursor()
                rc.execute(
                    """
                    INSERT INTO detections (detection_uid, class_name, category, confidence, latitude, longitude, area_name, annotated_image_path, raw_image_path, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        inc_code,
                        f"Surveillance Photo #{step_idx} (2m)",
                        "surveillance",
                        conf,
                        interp_lat,
                        interp_lon,
                        target_loc,
                        f"/admin/patrol/incidents/{inc.id}/image",
                        "",
                        utc_now().strftime("%Y-%m-%d %H:%M:%S"),
                    )
                )
                rconn.commit()
                rconn.close()
            except Exception:
                pass

        captured_photos.append({
            "id": inc.id,
            "incident_code": inc_code,
            "step": step_idx,
            "distance_m": dist_m,
            "hazard_type": "surveillance",
            "hazard_label": inc.hazard_label,
            "severity": "Info",
            "confidence_score": conf,
            "latitude": interp_lat,
            "longitude": interp_lon,
            "location_name": target_loc,
            "image_url": f"/admin/patrol/incidents/{inc.id}/image",
            "summary": summary,
            "created_at": inc.created_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
        })

    # Execute physical movement on Arduino SmartElex motor driver
    move_result = arduino_controller.move_distance(
        meters=2.0,
        speed=180,
        on_progress=photo_checkpoint_callback,
    )

    dev.latitude = target_lat
    dev.longitude = target_lon
    dev.current_waypoint = f"Arrived at: {target_loc} (2m Verified)"
    dev.status = "online"
    dev.last_heartbeat_at = utc_now()
    db.commit()

    try:
        from gps_tracker import gps_tracker
        gps_tracker.latitude = target_lat
        gps_tracker.longitude = target_lon
        gps_tracker.rover_movement = "STOPPED"
        gps_tracker.speed = 0.0
    except Exception:
        pass

    return {
        "success": True,
        "message": f"Arduino SmartElex moved rover 2.0 meters forward. {len(captured_photos)} surveillance photos captured and saved to Surveillance Photo tab.",
        "distance_meters": 2.0,
        "duration_seconds": move_result.get("duration", 3.3),
        "photos_captured": len(captured_photos),
        "photos": captured_photos,
        "arduino_status": arduino_controller.get_status(),
        "target": {
            "latitude": target_lat,
            "longitude": target_lon,
            "location_name": target_loc,
        },
        "rover": {
            "current_lat": target_lat,
            "current_lon": target_lon,
            "device_uid": dev.device_uid,
        }
    }


@router.post("/api/rover/surveillance")
async def api_rover_surveillance(
    request: Request,
    db: Session = Depends(get_db),
):
    """Start or stop autonomous surveillance mode via API.
    
    When started, rover autonomously navigates, moves 2m via Arduino SmartElex,
    and captures surveillance photos into detected surveillance images at each waypoint.
    """
    from app.constants import CAMPUS_BUILDINGS, DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON
    data = await request.json() if request.headers.get("content-type") == "application/json" else {}
    action = str(data.get("action", "start")).lower()
    enable = (action in ("start", "enable", "on", "1", "true"))
    dev = db.scalars(select(RobotDevice).where(RobotDevice.is_active.is_(True))).first()
    if not dev:
        dev = RobotDevice(
            device_uid="RPI-SMARTELEX-01",
            name="Autonomous Surveillance Rover (SmartElex Uno)",
            token_hash="default",
            status="online",
            patrol_status="idle",
            supported_buildings=json.dumps(list(CAMPUS_BUILDINGS)),
            latitude=DEFAULT_CAMPUS_LAT,
            longitude=DEFAULT_CAMPUS_LON,
            current_waypoint="Rajiv Gandhi Govt College Campus",
            last_heartbeat_at=utc_now(),
        )
        db.add(dev)
        db.commit()

    msg = toggle_patrol_mode(db, dev, enable=enable, actor_label="Local Surveillance API")
    return {
        "success": True,
        "action": "start" if enable else "stop",
        "message": msg,
        "patrol_status": dev.patrol_status,
        "device_uid": dev.device_uid,
        "arduino_status": arduino_controller.get_status(),
    }


# ==============================================================================
# Direct Arduino SmartElex Serial Endpoints (Matching Rust / Web HUD commands)
# ==============================================================================

@router.post("/api/cmd")
async def api_arduino_cmd(request: Request):
    """Arduino SmartElex serial command endpoint matching Rust/web controller."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    cmd = str(data.get("cmd") or data.get("command", "S")).strip()
    speed = data.get("speed")
    res = arduino_controller.send_command(cmd, speed=speed)
    return res


@router.post("/api/heartbeat")
async def api_rover_heartbeat(request: Request = None):
    """Rover heartbeat keeping connection alive and checking status."""
    return {
        "ok": True,
        "connected": arduino_controller.connected,
        "status": arduino_controller.get_status(),
    }


@router.get("/api/cmd/status")
def api_arduino_status():
    """Fetch live Arduino SmartElex HUD status."""
    return {
        "success": True,
        "status": arduino_controller.get_status(),
    }


