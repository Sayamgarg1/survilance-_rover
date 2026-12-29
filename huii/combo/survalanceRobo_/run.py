"""One-command launcher for CampusCare: applies DB migrations and starts Uvicorn."""

from alembic import command
from alembic.config import Config
import uvicorn

from app.config import BASE_DIR, get_settings


def main() -> None:
    settings = get_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)

    alembic_cfg = Config(str(BASE_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
    command.upgrade(alembic_cfg, "head")

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()

