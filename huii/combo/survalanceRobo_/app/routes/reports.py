"""Student & faculty portal routes: submit, triage preview, track, edit, withdraw, protected image."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.constants import (
    ALLOWED_CATEGORIES,
    ALLOWED_REPORT_TYPES,
    BUILDING_FLOORS,
    CAMPUS_BUILDINGS,
    CAMPUS_GPS_COORDINATES,
    DEFAULT_CAMPUS_LAT,
    DEFAULT_CAMPUS_LON,
    REPORT_CATEGORIES,
    REPORT_STATUSES,
    REPORT_TYPES,
)
from app.database import get_db
from app.models import (
    Report,
    ReportNote,
    ReportStatusHistory,
    RobotInspectionJob,
    User,
    UserSession,
    utc_now,
)
from app.security import (
    check_submission_rate_limit,
    generate_reference_code,
    is_admin_conflicted,
    require_authenticated_user,
    require_student_user,
    validate_csrf_token,
)
from app.templating import render_page
from app.triage import analyze_report_text, assign_duplicate_group
from app.uploads import UploadValidationError, get_safe_upload_path, process_and_save_image

router = APIRouter()
settings = get_settings()


class TriagePreviewRequest(BaseModel):
    description: str = ""
    report_type: str = "complaint"


def _submit_form_context(
    form_data: dict | None = None,
    error: str | None = None,
    *,
    is_edit: bool = False,
    report: Report | None = None,
) -> dict:
    return {
        "report_types": REPORT_TYPES,
        "categories": REPORT_CATEGORIES,
        "buildings": CAMPUS_BUILDINGS,
        "floors": BUILDING_FLOORS,
        "campus_gps_coordinates": CAMPUS_GPS_COORDINATES,
        "default_campus_lat": DEFAULT_CAMPUS_LAT,
        "default_campus_lon": DEFAULT_CAMPUS_LON,
        "form_data": form_data or {},
        "error": error,
        "is_edit": is_edit,
        "report": report,
    }


def _assert_student_owns_report(report: Report, user: User) -> None:
    """Strictly enforce that only the owning student/faculty user may access this report."""
    if user.role != "student" or report.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this report.",
        )


def _student_safe_inspection_summaries(jobs: list[RobotInspectionJob]) -> list[dict]:
    """Return privacy-safe inspection status summaries without device secrets or internal admin notes."""
    status_messages = {
        "queued": "Inspection requested and queued for campus unit.",
        "accepted": "Inspection unit accepted the dispatch.",
        "travelling": "Inspection unit is travelling to the reported campus location.",
        "in_progress": "Inspection currently in progress at the reported location.",
        "evidence_uploaded": "Camera evidence uploaded; awaiting administrator review.",
        "failed": "Inspection attempt could not be completed.",
        "cancelled": "Inspection request cancelled.",
    }
    outcome_messages = {
        "confirmed": "Staff verification outcome: Issue Confirmed",
        "not_confirmed": "Staff verification outcome: Not Confirmed",
        "inconclusive": "Staff verification outcome: Inconclusive",
    }
    summaries: list[dict] = []
    for j in jobs:
        summaries.append(
            {
                "job_code": j.job_code,
                "attempt_number": j.attempt_number,
                "status": j.status,
                "summary_text": status_messages.get(j.status, j.status),
                "is_simulated": j.is_simulated,
                "review_outcome_text": outcome_messages.get(j.review_outcome) if j.review_outcome else None,
                "updated_at": j.updated_at,
                "reviewed_at": j.reviewed_at,
            }
        )
    return summaries


@router.post("/api/triage/preview")
def triage_preview(
    payload: TriagePreviewRequest,
    request: Request,
    auth: tuple[User, UserSession] = Depends(require_authenticated_user),
):
    """Live category & urgency recommendation preview (labeled Recommendation)."""
    _user, session = auth
    csrf_header = request.headers.get("x-csrf-token", "")
    validate_csrf_token(request, csrf_header, session)

    text = payload.description.strip()
    if len(text) < 8:
        return JSONResponse({"ready": False})

    result = analyze_report_text(text, payload.report_type)
    return JSONResponse(
        {
            "ready": True,
            "label": "Recommendation",
            "recommended_category": result["recommended_category"],
            "confidence": result["confidence"],
            "recommended_urgent": result["recommended_urgent"],
            "urgency_reason": result["urgency_reason"],
        }
    )


@router.get("/reports/new")
def submit_report_page(
    request: Request,
    auth: tuple[User, UserSession] = Depends(require_student_user),
):
    current_user, session = auth
    return render_page(
        request,
        "reports/submit.html",
        current_user=current_user,
        session=session,
        context=_submit_form_context(),
    )


@router.post("/reports/new")
async def submit_report_create(
    request: Request,
    report_type: str = Form("complaint"),
    category: str = Form(""),
    description: str = Form(""),
    building: str = Form(""),
    floor: str = Form(""),
    location_text: str = Form(""),
    about: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    gps_accuracy: str = Form(""),
    privacy_notice: str = Form(""),
    image: UploadFile | None = File(None),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_student_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)

    clean_type = report_type.strip().lower()
    clean_category = category.strip().lower()
    clean_description = description.strip()
    clean_building = building.strip()
    clean_floor = floor.strip()
    clean_location = location_text.strip()
    clean_about = about.strip()[:120] or None
    privacy_ok = privacy_notice.lower() in {"on", "true", "1", "yes"}

    # Parse GPS coordinates (or auto-fill with building coordinates)
    parsed_lat = None
    parsed_lon = None
    parsed_acc = None
    try:
        if latitude.strip():
            val_lat = float(latitude.strip())
            if -90 <= val_lat <= 90:
                parsed_lat = val_lat
    except ValueError:
        pass
    try:
        if longitude.strip():
            val_lon = float(longitude.strip())
            if -180 <= val_lon <= 180:
                parsed_lon = val_lon
    except ValueError:
        pass
    try:
        if gps_accuracy.strip():
            parsed_acc = float(gps_accuracy.strip())
    except ValueError:
        pass

    if parsed_lat is None or parsed_lon is None:
        default_coords = CAMPUS_GPS_COORDINATES.get(clean_building, (DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON))
        parsed_lat = default_coords[0]
        parsed_lon = default_coords[1]
        if parsed_acc is None:
            parsed_acc = 3.0

    form_data = {
        "report_type": clean_type,
        "category": clean_category,
        "description": clean_description,
        "building": clean_building,
        "floor": clean_floor,
        "location_text": clean_location,
        "about": clean_about or "",
        "latitude": parsed_lat,
        "longitude": parsed_lon,
        "gps_accuracy": parsed_acc,
        "privacy_notice": privacy_ok,
    }

    allowed, _recent_count = check_submission_rate_limit(db, current_user.id)
    if not allowed:
        return render_page(
            request,
            "reports/submit.html",
            current_user=current_user,
            session=session,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            context=_submit_form_context(
                form_data,
                error=(
                    f"Submission rate limit reached ({settings.rate_limit_max_reports} reports per "
                    f"{settings.rate_limit_window_minutes} minutes). Please wait before submitting again."
                ),
            ),
        )

    triage_out = analyze_report_text(clean_description, clean_type)
    if not clean_category:
        clean_category = triage_out["recommended_category"]
        form_data["category"] = clean_category

    errors: list[str] = []
    if clean_type not in ALLOWED_REPORT_TYPES:
        errors.append("Select a valid report type (complaint or suggestion).")
    if clean_category not in ALLOWED_CATEGORIES:
        errors.append("Select one of the supported campus categories.")
    if len(clean_description) < 15 or len(clean_description) > 3000:
        errors.append("Description must be between 15 and 3000 characters.")
    if clean_building not in CAMPUS_BUILDINGS:
        errors.append("Select a valid campus building.")
    if clean_floor not in BUILDING_FLOORS:
        errors.append("Select a valid floor.")
    if len(clean_location) < 2 or len(clean_location) > 255:
        errors.append("Provide a specific room, lab, or location detail.")
    if not privacy_ok:
        errors.append("You must acknowledge the privacy notice before submitting.")

    if errors:
        return render_page(
            request,
            "reports/submit.html",
            current_user=current_user,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context=_submit_form_context(form_data, error=" ".join(errors)),
        )

    try:
        saved_filename, saved_mime = await process_and_save_image(image)
    except UploadValidationError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "3 MB" in str(exc)
            else status.HTTP_400_BAD_REQUEST
        )
        return render_page(
            request,
            "reports/submit.html",
            current_user=current_user,
            session=session,
            status_code=code,
            context=_submit_form_context(form_data, error=str(exc)),
        )

    ref_code = generate_reference_code("CC")
    while db.scalar(select(Report.id).where(Report.reference_code == ref_code)) is not None:
        ref_code = generate_reference_code("CC")

    report = Report(
        reference_code=ref_code,
        user_id=current_user.id,
        report_type=clean_type,
        category=clean_category,
        description=clean_description,
        building=clean_building,
        floor=clean_floor,
        location_text=clean_location,
        about=clean_about,
        latitude=parsed_lat,
        longitude=parsed_lon,
        gps_accuracy=parsed_acc,
        image_filename=saved_filename,
        image_mime=saved_mime,
        privacy_acknowledged=True,
        status="Submitted",
        priority=triage_out["recommended_priority"],
        recommended_category=triage_out["recommended_category"],
        recommendation_confidence=triage_out["confidence"],
        recommended_urgent=triage_out["recommended_urgent"],
        urgency_reason=triage_out["urgency_reason"],
    )
    db.add(report)
    db.flush()

    assign_duplicate_group(db, report)

    db.add(
        ReportStatusHistory(
            report_id=report.id,
            old_status=None,
            new_status="Submitted",
            changed_by_user_id=current_user.id,
            changed_by_role_label="Reporter",
            note="Report submitted through CampusCare portal.",
        )
    )
    db.commit()
    db.refresh(report)

    return RedirectResponse(
        url=f"/reports/{report.id}?created=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/my-reports")
def my_reports_list(
    request: Request,
    status_filter: str = "",
    auth: tuple[User, UserSession] = Depends(require_student_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    stmt = (
        select(Report)
        .where(Report.user_id == current_user.id)
        .order_by(Report.created_at.desc(), Report.id.desc())
    )
    if status_filter and status_filter in REPORT_STATUSES:
        stmt = stmt.where(Report.status == status_filter)

    reports = list(db.scalars(stmt))

    all_user_reports = list(
        db.scalars(select(Report.status).where(Report.user_id == current_user.id))
    )
    counts = {
        "total": len(all_user_reports),
        "open": sum(1 for s in all_user_reports if s not in {"Resolved", "Rejected"}),
        "resolved": sum(1 for s in all_user_reports if s == "Resolved"),
    }

    return render_page(
        request,
        "reports/list.html",
        current_user=current_user,
        session=session,
        context={
            "reports": reports,
            "statuses": REPORT_STATUSES,
            "status_filter": status_filter,
            "counts": counts,
        },
    )


@router.get("/reports/{report_id}")
def report_detail(
    report_id: int,
    request: Request,
    created: str = "",
    updated: str = "",
    withdrawn: str = "",
    auth: tuple[User, UserSession] = Depends(require_student_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    report = db.scalar(
        select(Report)
        .options(
            selectinload(Report.status_history),
            selectinload(Report.notes),
            selectinload(Report.inspection_jobs),
        )
        .where(Report.id == report_id)
    )
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")

    _assert_student_owns_report(report, current_user)

    public_notes = [n for n in report.notes if n.is_public]
    inspection_summaries = _student_safe_inspection_summaries(report.inspection_jobs)

    notice = None
    if created == "1":
        notice = f"Report {report.reference_code} has been submitted and recorded."
    elif updated == "1":
        notice = f"Report {report.reference_code} details were updated."
    elif withdrawn == "1":
        notice = f"Report {report.reference_code} has been withdrawn."

    can_edit = report.status == "Submitted" and not report.is_withdrawn
    can_withdraw = report.status in {"Submitted", "Under Review"} and not report.is_withdrawn

    return render_page(
        request,
        "reports/detail.html",
        current_user=current_user,
        session=session,
        context={
            "report": report,
            "public_notes": public_notes,
            "inspection_summaries": inspection_summaries,
            "can_edit": can_edit,
            "can_withdraw": can_withdraw,
            "notice": notice,
        },
    )


@router.get("/reports/{report_id}/edit")
def edit_report_page(
    report_id: int,
    request: Request,
    auth: tuple[User, UserSession] = Depends(require_student_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    _assert_student_owns_report(report, current_user)

    if report.status != "Submitted" or report.is_withdrawn:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reports can only be edited while in 'Submitted' status.",
        )

    form_data = {
        "report_type": report.report_type,
        "category": report.category,
        "description": report.description,
        "building": report.building,
        "floor": report.floor,
        "location_text": report.location_text,
        "about": report.about or "",
        "latitude": report.latitude,
        "longitude": report.longitude,
        "gps_accuracy": report.gps_accuracy,
        "privacy_notice": True,
    }
    return render_page(
        request,
        "reports/submit.html",
        current_user=current_user,
        session=session,
        context=_submit_form_context(form_data, is_edit=True, report=report),
    )


@router.post("/reports/{report_id}/edit")
async def edit_report_submit(
    report_id: int,
    request: Request,
    report_type: str = Form("complaint"),
    category: str = Form(""),
    description: str = Form(""),
    building: str = Form(""),
    floor: str = Form(""),
    location_text: str = Form(""),
    about: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    gps_accuracy: str = Form(""),
    privacy_notice: str = Form(""),
    image: UploadFile | None = File(None),
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_student_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)

    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    _assert_student_owns_report(report, current_user)

    if report.status != "Submitted" or report.is_withdrawn:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reports can only be edited while in 'Submitted' status.",
        )

    clean_type = report_type.strip().lower()
    clean_category = category.strip().lower()
    clean_description = description.strip()
    clean_building = building.strip()
    clean_floor = floor.strip()
    clean_location = location_text.strip()
    clean_about = about.strip()[:120] or None
    privacy_ok = privacy_notice.lower() in {"on", "true", "1", "yes"}

    # Parse GPS coordinates
    parsed_lat = report.latitude
    parsed_lon = report.longitude
    parsed_acc = report.gps_accuracy
    try:
        if latitude.strip():
            val_lat = float(latitude.strip())
            if -90 <= val_lat <= 90:
                parsed_lat = val_lat
    except ValueError:
        pass
    try:
        if longitude.strip():
            val_lon = float(longitude.strip())
            if -180 <= val_lon <= 180:
                parsed_lon = val_lon
    except ValueError:
        pass
    try:
        if gps_accuracy.strip():
            parsed_acc = float(gps_accuracy.strip())
    except ValueError:
        pass

    if parsed_lat is None or parsed_lon is None:
        default_coords = CAMPUS_GPS_COORDINATES.get(clean_building, (DEFAULT_CAMPUS_LAT, DEFAULT_CAMPUS_LON))
        parsed_lat = default_coords[0]
        parsed_lon = default_coords[1]
        if parsed_acc is None:
            parsed_acc = 3.0

    form_data = {
        "report_type": clean_type,
        "category": clean_category,
        "description": clean_description,
        "building": clean_building,
        "floor": clean_floor,
        "location_text": clean_location,
        "about": clean_about or "",
        "latitude": parsed_lat,
        "longitude": parsed_lon,
        "gps_accuracy": parsed_acc,
        "privacy_notice": privacy_ok,
    }

    errors: list[str] = []
    if clean_type not in ALLOWED_REPORT_TYPES:
        errors.append("Select a valid report type.")
    if clean_category not in ALLOWED_CATEGORIES:
        errors.append("Select a valid category.")
    if len(clean_description) < 15 or len(clean_description) > 3000:
        errors.append("Description must be between 15 and 3000 characters.")
    if clean_building not in CAMPUS_BUILDINGS:
        errors.append("Select a valid campus building.")
    if clean_floor not in BUILDING_FLOORS:
        errors.append("Select a valid floor.")
    if len(clean_location) < 2 or len(clean_location) > 255:
        errors.append("Provide a specific location.")
    if not privacy_ok:
        errors.append("Privacy notice acknowledgement is required.")

    if errors:
        return render_page(
            request,
            "reports/submit.html",
            current_user=current_user,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
            context=_submit_form_context(form_data, error=" ".join(errors), is_edit=True, report=report),
        )

    try:
        new_filename, new_mime = await process_and_save_image(image)
    except UploadValidationError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "3 MB" in str(exc)
            else status.HTTP_400_BAD_REQUEST
        )
        return render_page(
            request,
            "reports/submit.html",
            current_user=current_user,
            session=session,
            status_code=code,
            context=_submit_form_context(form_data, error=str(exc), is_edit=True, report=report),
        )

    triage_out = analyze_report_text(clean_description, clean_type)
    report.report_type = clean_type
    report.category = clean_category
    report.description = clean_description
    report.building = clean_building
    report.floor = clean_floor
    report.location_text = clean_location
    report.about = clean_about
    report.latitude = parsed_lat
    report.longitude = parsed_lon
    report.gps_accuracy = parsed_acc
    report.priority = triage_out["recommended_priority"]
    report.recommended_category = triage_out["recommended_category"]
    report.recommendation_confidence = triage_out["confidence"]
    report.recommended_urgent = triage_out["recommended_urgent"]
    report.urgency_reason = triage_out["urgency_reason"]
    report.updated_at = utc_now()

    if new_filename:
        report.image_filename = new_filename
        report.image_mime = new_mime

    assign_duplicate_group(db, report)

    db.add(
        ReportStatusHistory(
            report_id=report.id,
            old_status=report.status,
            new_status=report.status,
            changed_by_user_id=current_user.id,
            changed_by_role_label="Reporter",
            note="Report details edited by submitter prior to staff review.",
        )
    )
    db.commit()

    return RedirectResponse(url=f"/reports/{report.id}?updated=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/reports/{report_id}/withdraw")
def withdraw_report(
    report_id: int,
    request: Request,
    csrf_token: str = Form(""),
    auth: tuple[User, UserSession] = Depends(require_student_user),
    db: Session = Depends(get_db),
):
    current_user, session = auth
    validate_csrf_token(request, csrf_token, session)

    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    _assert_student_owns_report(report, current_user)

    if report.is_withdrawn or report.status not in {"Submitted", "Under Review"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This report can no longer be withdrawn.",
        )

    old_status = report.status
    report.is_withdrawn = True
    report.withdrawn_at = utc_now()
    report.status = "Rejected"
    report.updated_at = utc_now()

    db.add(
        ReportStatusHistory(
            report_id=report.id,
            old_status=old_status,
            new_status="Rejected",
            changed_by_user_id=current_user.id,
            changed_by_role_label="Reporter",
            note="Withdrawn by submitter.",
        )
    )
    db.commit()

    return RedirectResponse(url=f"/reports/{report.id}?withdrawn=1", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/reports/{report_id}/image")
def report_attachment_image(
    report_id: int,
    auth: tuple[User, UserSession] = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Serve stored report attachment strictly to owning student or non-conflicted admin."""
    current_user, _session = auth
    report = db.get(Report, report_id)
    if report is None or not report.image_filename:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found.")

    if current_user.role == "student":
        if report.user_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    elif current_user.role == "admin":
        if is_admin_conflicted(report, current_user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Conflict rule: access restricted for this report.",
            )
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    file_path = get_safe_upload_path(report.image_filename)
    if file_path is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment file missing.")

    return FileResponse(
        path=file_path,
        media_type=report.image_mime or "application/octet-stream",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
