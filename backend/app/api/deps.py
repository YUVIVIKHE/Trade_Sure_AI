from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import AppError, forbidden
from ..core.permissions import ADMIN, AUDITOR, READ_ONLY, workspace_permissions
from ..core.security import read_access_claims
from ..models import AuthSession, User, UserRoleGrant

bearer = HTTPBearer(auto_error=False)


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                 db: Session = Depends(get_db)) -> User:
    claims = read_access_claims(credentials.credentials) if credentials else None
    user_id = claims.get("sub") if claims else None
    user = db.get(User, user_id) if user_id else None
    if not user or not user.is_active:
        raise AppError(401, "NOT_AUTHENTICATED", "Sign in to continue")
    session_id = claims.get("sid") if claims else None
    session = db.get(AuthSession, session_id) if session_id else None
    if not session or session.user_id != user.id:
        raise AppError(401, "SESSION_EXPIRED", "Refresh your session or sign in again")
    if session.active_role and (
            not db.get(UserRoleGrant, (user.id, session.active_role)) or
            (session.active_role == ADMIN and user.role != "ADMIN")):
        session.active_role = None
        db.commit()
    user.active_role = session.active_role
    user.active_session_id = session.family_id
    return user


def permissions_of(db: Session, user: User) -> set[str]:
    active_role = getattr(user, "active_role", None)
    if not active_role or not db.get(UserRoleGrant, (user.id, active_role)):
        return set()
    if active_role == ADMIN and user.role != "ADMIN":
        return set()
    granted = workspace_permissions(db, active_role)
    return granted & READ_ONLY if active_role == AUDITOR else granted


def require(permission: str):
    def check(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        if permission not in permissions_of(db, user):
            raise forbidden()
        return user

    return check


class Page:
    def __init__(self, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200)):
        self.page, self.size = page, page_size

    def of(self, db: Session, query, serialize) -> dict:
        total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
        rows = db.scalars(query.offset((self.page - 1) * self.size).limit(self.size)).all()
        return {"items": [serialize(r) for r in rows], "total": total, "page": self.page,
                "page_size": self.size}
