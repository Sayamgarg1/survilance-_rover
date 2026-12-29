"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    """Central settings object read from environment variables."""

    def __init__(self) -> None:
        self.app_name: str = os.getenv("APP_NAME", "CampusCare")
        self.dev_mode: bool = _as_bool(os.getenv("DEV_MODE"), default=True)
        self.secret_key: str = os.getenv(
            "APP_SECRET_KEY",
            "dev-only-fallback-secret-do-not-use-in-prod-campuscare",
        )
        raw_domains = os.getenv("COLLEGE_EMAIL_DOMAIN", "college.edu")
        parsed_domains = tuple(
            d.strip().lower().lstrip("@")
            for d in raw_domains.split(",")
            if d.strip()
        ) or ("college.edu",)
        self.allowed_email_domains: tuple[str, ...] = parsed_domains
        self.college_email_domain: str = parsed_domains[0]
        self.allowed_domains_display: str = " or ".join(f"@{d}" for d in parsed_domains)
        self.database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'campuscare.db').as_posix()}")

        upload_raw = os.getenv("UPLOAD_DIR", "./storage/uploads")
        upload_path = Path(upload_raw)
        if not upload_path.is_absolute():
            upload_path = (BASE_DIR / upload_path).resolve()
        self.upload_dir: Path = upload_path

        self.evidence_retention_days: int = int(os.getenv("EVIDENCE_RETENTION_DAYS", "90"))
        self.rate_limit_max_reports: int = int(os.getenv("RATE_LIMIT_MAX_REPORTS", "5"))
        self.rate_limit_window_minutes: int = int(os.getenv("RATE_LIMIT_WINDOW_MINUTES", "15"))
        self.duplicate_similarity_threshold: float = float(os.getenv("DUPLICATE_SIMILARITY_THRESHOLD", "0.42"))
        self.simulator_mode: bool = _as_bool(os.getenv("SIMULATOR_MODE"), default=True)

        self.max_upload_bytes: int = 3 * 1024 * 1024  # 3 MB strict limit
        self.session_cookie_name: str = "campuscare_session"
        self.session_ttl_hours: int = 24
        self.otp_ttl_minutes: int = 15


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()

