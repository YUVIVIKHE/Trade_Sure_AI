from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import AppError, forbidden
from ..core.permissions import AUDITOR, READ_ONLY
from ..core.security import read_access_token
from ..models import Role, User

bearer = HTTPBearer(auto_error=False)


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                 db: Session = Depends(get_db)) -> User:
    user_id = read_access_token(credentials.credentials) if credentials else None
    user = db.get(User, user_id) if user_id else None
    if not user or not user.is_active:
        raise AppError(401, "NOT_AUTHENTICATED", "Sign in to continue")
    return user


def permissions_of(db: Session, user: User) -> set[str]:
    granted = set(db.get(Role, user.role).permissions)
    return granted & READ_ONLY if user.role == AUDITOR else granted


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
