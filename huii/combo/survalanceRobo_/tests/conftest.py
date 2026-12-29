"""Shared isolated test database and upload directory for CampusCare pytest suite."""

import os
from pathlib import Path
import shutil
import pytest

TEST_DIR = Path(__file__).resolve().parent.parent / ".test_scratch"
TEST_DIR.mkdir(parents=True, exist_ok=True)
TEST_DB_PATH = TEST_DIR / "test_campuscare.db"
TEST_UPLOAD_DIR = TEST_DIR / "uploads"

if TEST_DB_PATH.exists():
    TEST_DB_PATH.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["UPLOAD_DIR"] = str(TEST_UPLOAD_DIR)
os.environ["RATE_LIMIT_MAX_REPORTS"] = "5"
os.environ["RATE_LIMIT_WINDOW_MINUTES"] = "15"
os.environ["SIMULATOR_MODE"] = "true"

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from app.config import BASE_DIR, get_settings

get_settings.cache_clear()

import app.database
app.database.engine.dispose()
test_engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
app.database.engine = test_engine
app.database.SessionLocal.configure(bind=test_engine)


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database():
    """Run Alembic migrations once into test SQLite DB and clean up at teardown."""
    TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    (TEST_UPLOAD_DIR / "evidence").mkdir(parents=True, exist_ok=True)
    (TEST_UPLOAD_DIR / "patrol").mkdir(parents=True, exist_ok=True)
    test_engine.dispose()
    alembic_cfg = Config(str(BASE_DIR / "alembic.ini"))
    command.upgrade(alembic_cfg, "head")
    test_engine.dispose()
    app.database.SessionLocal.configure(bind=test_engine)
    yield
    test_engine.dispose()
    shutil.rmtree(TEST_DIR, ignore_errors=True)

