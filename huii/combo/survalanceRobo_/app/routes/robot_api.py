"""Machine-to-machine REST API for Raspberry Pi camera robot client (no inbound ports on Pi)."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.constants import ALLOWED_ROBOT_JOB_STATUSES
from app.database import get_db
from app.models import (
    PatrolIncident,
    RobotDevice,
    RobotEvidenceImage,
    RobotInspectionJob,
    RobotJobAudit,
    utc_now,
)
from app.security import authenticate_robot_device
from app.uploads import UploadValidationError, process_and_save_image

router = APIRouter(prefix="/api/robot")


class HeartbeatPayload(BaseModel):
    status: str = "online"
    last_error: str | None = None


class JobStatusPayload(BaseModel):
    status: str
    device_notes: str | None = None
    error_message: str | None = None


@router.post("/heartbeat")
def robot_heartbeat(
    payload: HeartbeatPayload,
    device: RobotDevice = Depends(authenticate_robot_device),
    db: Session = Depends(get_db),
):
    """Receive device heartbeat and return emergency stop flag."""
    clean_status = payload.status.strip().lower()
    if clean_status not in {"online", "busy", "offline"}:
        clean_status = "online"

    device.last_heartbeat_at = utc_now()
    if not device.emergency_stop:
        device.status = clean_status
    if payload.last_error is not None:
        device.last_error = payload.last_error[:255]
    db.commit()

    return {
        "ok": True,
        "device_uid": device.device_uid,
        "emergency_stop": device.emergency_stop,
        "server_time": utc_now().isoformat(),
    }


@router.get("/jobs/poll")
def robot_poll_job(
    device: RobotDevice = Depends(authenticate_robot_device),
    db: Session = Depends(get_db),
):
    """Return oldest queued, non-expired job for this device (zero reporter PII)."""
    now = utc_now()
    device.last_heartbeat_at = now
    if not device.emergency_stop and device.status == "offline":
        device.status = "online"

    # Expire stale queued jobs cleanly
    stale_jobs = list(
        db.scalars(
            select(RobotInspectionJob).where(
                RobotInspectionJob.device_id == device.id,
                RobotInspectionJob.status == "queued",
                RobotInspectionJob.expires_at < now,
            )
        )
    )
    for sj in stale_jobs:
        sj.status = "failed"
        sj.error_message = "Job expired before device acceptance."
        sj.updated_at = now
        db.add(
            RobotJobAudit(
                job_id=sj.id,
                device_id=device.id,
                actor_label=f"Device ({device.device_uid})",
                action="job_expired",
                details="Queued job timed out before acceptance.",
            )
        )

    if device.emergency_stop:
        db.commit()
        return {"emergency_stop": True, "job": None}

    job = db.scalar(
        select(RobotInspectionJob)
        .options(selectinload(RobotInspectionJob.report))
        .where(
            RobotInspectionJob.device_id == device.id,
            RobotInspectionJob.status == "queued",
            RobotInspectionJob.expires_at >= now,
        )
        .order_by(RobotInspectionJob.created_at.asc(), RobotInspectionJob.id.asc())
    )
    db.commit()

    if job is None:
        return {"emergency_stop": False, "job": None}

    return {
        "emergency_stop": False,
        "job": {
            "id": job.id,
            "job_code": job.job_code,
            "report_reference": job.report.reference_code,
            "building": job.report.building,
            "floor": job.report.floor,
            "location_text": job.report.location_text,
            "latitude": job.report.latitude,
            "longitude": job.report.longitude,
            "gps_accuracy": job.report.gps_accuracy,
            "exact_location": f"{job.report.building} -> {job.report.floor} -> {job.report.location_text}",
            "instructions": job.instructions,
            "expires_at": job.expires_at.isoformat(),
        },
    }


@router.post("/jobs/{job_id}/status")
def robot_update_job_status(
    job_id: int,
    payload: JobStatusPayload,
    device: RobotDevice = Depends(authenticate_robot_device),
    db: Session = Depends(get_db),
):
    """Update inspection job status from the Raspberry Pi client."""
    job = db.get(RobotInspectionJob, job_id)
    if job is None or job.device_id != device.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inspection job not found for device.")

    next_status = payload.status.strip().lower()
    if next_status not in ALLOWED_ROBOT_JOB_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported robot job status.")

    if device.emergency_stop and next_status in {"accepted", "travelling", "in_progress"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Emergency stop is active on this device.",
        )

    old_status = job.status
    job.status = next_status
    if payload.device_notes:
        job.device_notes = payload.device_notes[:1000]
    if payload.error_message:
        job.error_message = payload.error_message[:1000]
    job.updated_at = utc_now()

    device.last_heartbeat_at = utc_now()
    if not device.emergency_stop:
        device.status = "busy" if next_status in {"accepted", "travelling", "in_progress"} else "online"

    db.add(
        RobotJobAudit(
            job_id=job.id,
            device_id=device.id,
            actor_label=f"Device ({device.device_uid})",
            action=f"device_status_{next_status}",
            details=f"{old_status} -> {next_status}. {payload.error_message or payload.device_notes or ''}".strip(),
        )
    )
    db.commit()
    return {"ok": True, "job_code": job.job_code, "status": job.status}


@router.post("/jobs/{job_id}/evidence")
async def robot_upload_evidence(
    job_id: int,
    images: list[UploadFile] = File(...),
    device_notes: str = Form(""),
    device: RobotDevice = Depends(authenticate_robot_device),
    db: Session = Depends(get_db),
):
    """Receive 1 to 3 still images (JPG/PNG <= 3 MB, EXIF stripped) from Raspberry Pi."""
    job = db.get(RobotInspectionJob, job_id)
    if job is None or job.device_id != device.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inspection job not found for device.")

    if device.emergency_stop:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Emergency stop active.")
    if job.status in {"cancelled", "failed"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Job is closed.")
    if not (1 <= len(images) <= 6):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Between 1 and 6 still images must be uploaded per inspection (supporting 360° sets).",
        )

    saved_items: list[tuple[str, str]] = []
    try:
        for file in images:
            rel_name, mime = await process_and_save_image(file, subdir="evidence")
            if rel_name and mime:
                saved_items.append((rel_name, mime))
    except UploadValidationError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "3 MB" in str(exc)
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    if not saved_items:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No valid images uploaded.")

    angle_labels = ["0° North", "90° East", "180° South", "270° West", "360° Panoramic Scan", "Supplementary"]
    for idx, (rel_name, mime) in enumerate(saved_items, start=1):
        angle = angle_labels[idx - 1] if idx - 1 < len(angle_labels) else f"Frame #{idx}"
        db.add(
            RobotEvidenceImage(
                job_id=job.id,
                filename=rel_name,
                mime_type=mime,
                caption=f"Still capture #{idx} ({angle}) from {device.device_uid}",
                is_360=(len(saved_items) > 1),
                view_angle=angle,
                is_simulated=device.is_simulated,
                captured_at=utc_now(),
            )
        )

    job.status = "evidence_uploaded"
    if device_notes.strip():
        job.device_notes = device_notes.strip()[:1000]
    job.updated_at = utc_now()

    device.status = "online"
    device.last_heartbeat_at = utc_now()

    db.add(
        RobotJobAudit(
            job_id=job.id,
            device_id=device.id,
            actor_label=f"Device ({device.device_uid})",
            action="evidence_uploaded",
            details=f"Uploaded {len(saved_items)} EXIF-stripped still frame(s); awaiting human review.",
        )
    )
    db.commit()

    return {
        "ok": True,
        "job_code": job.job_code,
        "status": job.status,
        "uploaded_count": len(saved_items),
    }


@router.post("/patrol/incident")
async def robot_report_patrol_incident(
    hazard_type: str = Form(...),
    location_name: str = Form(...),
    latitude: float | None = Form(None),
    longitude: float | None = Form(None),
    confidence_score: float = Form(0.92),
    detection_summary: str = Form(""),
    image: UploadFile = File(...),
    device: RobotDevice = Depends(authenticate_robot_device),
    db: Session = Depends(get_db),
):
    """Receive ML hazard detection frame from Raspberry Pi on autonomous patrol."""
    if device.emergency_stop:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Emergency stop active.")

    saved_name, _mime = await process_and_save_image(image, subdir="patrol")
    if not saved_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Failed to store incident image.")

    import time
    code = f"INC-{int(time.time()) % 1000000:06d}"

    incident = PatrolIncident(
        incident_code=code,
        device_id=device.id,
        hazard_type=hazard_type,
        hazard_label=hazard_type.replace("_", " ").title(),
        severity="Critical" if hazard_type in {"fire", "emergency"} else "Warning",
        confidence_score=confidence_score,
        latitude=latitude or device.latitude,
        longitude=longitude or device.longitude,
        location_name=location_name,
        image_filename=saved_name,
        detection_summary=detection_summary or f"ML detection: {hazard_type} flagged by {device.name}.",
        status="active_alert",
        created_at=utc_now(),
    )
    db.add(incident)

    device.last_heartbeat_at = utc_now()
    if latitude is not None and longitude is not None:
        device.latitude = latitude
        device.longitude = longitude
    device.current_waypoint = location_name

    db.add(
        RobotJobAudit(
            device_id=device.id,
            actor_label=f"Device ({device.device_uid})",
            action="ml_patrol_incident_reported",
            details=f"Live hazard {hazard_type} reported at {location_name} ({latitude}, {longitude}). Alert created.",
        )
    )
    db.commit()
    db.refresh(incident)

    return {"ok": True, "incident_code": incident.incident_code, "status": incident.status}


