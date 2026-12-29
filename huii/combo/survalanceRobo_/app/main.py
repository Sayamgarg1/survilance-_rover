"""FastAPI application entrypoint for CampusCare."""

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import get_settings
from app.database import SessionLocal
from app.routes import admin, auth, pages, reports, robot_api
from app.security import get_current_user_and_session
from app.templating import render_page

settings = get_settings()
STATIC_DIR = Path(__file__).resolve().parent / "static"
ROVER_SITE_DIR = (Path(__file__).resolve().parent.parent.parent / "New folder (2)").resolve()
if not ROVER_SITE_DIR.exists():
    ROVER_SITE_DIR = (Path(__file__).resolve().parent.parent / "New folder (2)").resolve()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ensure private upload directories exist outside the web root."""
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    (settings.upload_dir / "evidence").mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

if ROVER_SITE_DIR.exists():
    app.mount("/rover-3d", StaticFiles(directory=str(ROVER_SITE_DIR), html=True), name="rover_3d")
    app.mount("/new-folder-2", StaticFiles(directory=str(ROVER_SITE_DIR), html=True), name="new_folder_2")

DETECTION_CAPTURES_DIR = (Path(__file__).resolve().parent.parent.parent.parent / "detection" / "captures").resolve()
if not DETECTION_CAPTURES_DIR.exists():
    DETECTION_CAPTURES_DIR = Path("/home/sayamgarg/Desktop/huii/detection/captures")
if DETECTION_CAPTURES_DIR.exists():
    app.mount("/rover-captures", StaticFiles(directory=str(DETECTION_CAPTURES_DIR)), name="rover_captures")
    app.mount("/captures", StaticFiles(directory=str(DETECTION_CAPTURES_DIR)), name="captures")

app.include_router(pages.router)
app.include_router(auth.router)
app.include_router(reports.router)
app.include_router(admin.router)
app.include_router(robot_api.router)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    accept = request.headers.get("accept", "")
    is_api = request.url.path.startswith("/api/") or (
        "application/json" in accept and "text/html" not in accept
    )
    if is_api:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    if exc.status_code == 401 and "text/html" in accept:
        login_url = "/admin/login" if request.url.path.startswith("/admin") else "/login"
        return RedirectResponse(url=login_url, status_code=303)

    with SessionLocal() as db:
        current_user, session = get_current_user_and_session(request, db)

    return render_page(
        request,
        "error.html",
        current_user=current_user,
        session=session,
        status_code=exc.status_code,
        context={
            "status_code": exc.status_code,
            "message": exc.detail or "An error occurred.",
        },
    )


@app.get("/health")
def health_check():
    """Minimal non-sensitive liveness check."""
    return {"status": "ok", "app": settings.app_name}
