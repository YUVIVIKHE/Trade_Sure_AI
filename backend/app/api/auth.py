import time
from collections import defaultdict

import redis
from fastapi import APIRouter, Cookie, Depends, Header, Request, Response
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db
from ..core.errors import AppError
from ..core.security import access_token
from ..core.errors import forbidden
from ..models import AuthSession
from ..schemas import Login, WorkspaceSelect
from ..services import auth
from ..services import audit
from .deps import current_user, permissions_of

router = APIRouter(prefix="/auth", tags=["Authentication"])
COOKIE, PATH = "tradesure_refresh", "/api/v1/auth"
_memory: dict[str, int] = defaultdict(int)


def rate_limit(request: Request) -> None:
    window = f"login:{request.client.host if request.client else '?'}:{int(time.time() // 60)}"
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=1,
                                      socket_connect_timeout=1)
        count = client.incr(window)
        client.expire(window, 120)
    except redis.RedisError:  # still limit per process if Redis is down
        _memory[window] += 1
        count = _memory[window]
    if count > get_settings().login_rate_limit_per_minute:
        raise AppError(429, "RATE_LIMITED", "Too many sign-in attempts. Wait a minute.")


def csrf_header(x_requested_with: str | None = Header(default=None)) -> None:
    """A custom header forces a CORS preflight, so other sites cannot use the cookie."""
    if x_requested_with != "tradesure":
        raise AppError(403, "CSRF", "Missing request verification header")


def profile(db: Session, user) -> dict:
    from ..core.permissions import WORKSPACE_LABELS

    granted = auth.grants(db, user)
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role,
            "active_role": getattr(user, "active_role", None),
            "roles": [{"name": name, "label": WORKSPACE_LABELS[name]} for name in granted],
            "permissions": sorted(permissions_of(db, user))}


def _session(db: Session, response: Response, user, refresh: str, session_id: str) -> dict:
    s = get_settings()
    response.set_cookie(COOKIE, refresh, httponly=True, secure=s.cookie_secure, samesite="strict",
                        path=PATH, max_age=s.refresh_token_days * 86400)
    return {"access_token": access_token(user.id, session_id), "token_type": "bearer",
            "expires_in": s.access_token_minutes * 60, "user": profile(db, user)}


@router.post("/login", dependencies=[Depends(rate_limit)])
def login(body: Login, response: Response, db: Session = Depends(get_db)):
    user, refresh, session_id = auth.login(db, body.email, body.password)
    return _session(db, response, user, refresh, session_id)


@router.post("/refresh", dependencies=[Depends(csrf_header)])
def refresh(response: Response, tradesure_refresh: str | None = Cookie(default=None),
            db: Session = Depends(get_db)):
    user, token, session_id = auth.rotate(db, tradesure_refresh)
    return _session(db, response, user, token, session_id)


@router.post("/logout", status_code=204, dependencies=[Depends(csrf_header)])
def logout(response: Response, tradesure_refresh: str | None = Cookie(default=None),
           db: Session = Depends(get_db)):
    auth.logout(db, tradesure_refresh)
    response.delete_cookie(COOKIE, path=PATH)


@router.get("/me")
def me(user=Depends(current_user), db: Session = Depends(get_db)):
    return profile(db, user)


@router.get("/roles")
def available_roles(user=Depends(current_user), db: Session = Depends(get_db)):
    return {"roles": profile(db, user)["roles"], "active_role": user.active_role}


@router.post("/select-role")
def select_role(body: WorkspaceSelect, user=Depends(current_user), db: Session = Depends(get_db)):
    from ..core.permissions import WORKSPACE_LABELS

    if not auth.can_select(db, user, body.role):
        raise forbidden("This workspace role is not granted to your identity")
    session = db.get(AuthSession, user.active_session_id)
    if not session or session.user_id != user.id:
        raise AppError(401, "SESSION_EXPIRED", "Sign in again to select a workspace")
    previous = session.active_role
    session.active_role = body.role
    user.active_role = body.role
    audit.record(db, user, "auth.role_selected", "auth_session", session.family_id,
                 previous=previous, selected=body.role)
    db.commit()
    return {"access_token": access_token(user.id, session.family_id), "token_type": "bearer",
            "expires_in": get_settings().access_token_minutes * 60,
            "user": profile(db, user), "workspace": WORKSPACE_LABELS[body.role]}
