"""Public landing route."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from app.models import User, UserSession
from app.security import get_current_user_and_session
from app.templating import render_page

router = APIRouter()


@router.get("/")
def home(
    request: Request,
    auth: tuple[User | None, UserSession | None] = Depends(get_current_user_and_session),
):
    """Render CampusCare landing page."""
    current_user, session = auth
    return render_page(
        request,
        "index.html",
        current_user=current_user,
        session=session,
    )


@router.get("/rover")
@router.get("/rover-model")
def rover_redirect():
    """Redirect to the Autonomous Rover 3D interactive showcase."""
    return RedirectResponse(url="/rover-3d/", status_code=307)
