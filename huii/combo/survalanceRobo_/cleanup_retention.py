"""Evidence & report image retention cleanup script (no settings UI per spec)."""

import argparse
from datetime import timedelta
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import Report, RobotEvidenceImage, utc_now
from app.uploads import get_safe_upload_path


def run_cleanup(dry_run: bool = False) -> int:
    settings = get_settings()
    cutoff = utc_now() - timedelta(days=settings.evidence_retention_days)
    removed_files = 0

    with SessionLocal() as db:
        old_reports = list(
            db.scalars(
                select(Report).where(
                    Report.image_filename.is_not(None),
                    Report.created_at < cutoff,
                )
            )
        )
        for rep in old_reports:
            if not rep.image_filename:
                continue
            path = get_safe_upload_path(rep.image_filename)
            if path is not None:
                if dry_run:
                    print(f"[DRY RUN] Would delete report image: {path.name}")
                else:
                    path.unlink(missing_ok=True)
                    rep.image_filename = None
                    rep.image_mime = None
                removed_files += 1

        old_evidence = list(
            db.scalars(
                select(RobotEvidenceImage).where(RobotEvidenceImage.captured_at < cutoff)
            )
        )
        for ev in old_evidence:
            path = get_safe_upload_path(ev.filename)
            if path is not None:
                if dry_run:
                    print(f"[DRY RUN] Would delete robot evidence image: {path.name}")
                else:
                    path.unlink(missing_ok=True)
                removed_files += 1
            if not dry_run:
                db.delete(ev)

        if not dry_run:
            db.commit()

    print(
        f"Retention cleanup complete (retention={settings.evidence_retention_days} days, "
        f"dry_run={dry_run}, files_affected={removed_files})."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Purge CampusCare images older than EVIDENCE_RETENTION_DAYS")
    parser.add_argument("--dry-run", action="store_true", help="List expired files without deleting")
    args = parser.parse_args()
    return run_cleanup(dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())

