from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, invalid
from ..core.permissions import DEFAULT_ROLE_PERMISSIONS
from ..core.security import hash_password, new_refresh_token, token_hash, verify_password
from ..models import RefreshToken, Role, User, now, uid
from . import audit

MAX_FAILURES, LOCK_MINUTES = 5, 15
BAD_LOGIN = AppError(401, "INVALID_CREDENTIALS", "Email or password is incorrect")


def seed_roles(db: Session) -> None:
    for name, permissions in DEFAULT_ROLE_PERMISSIONS.items():
        if not db.get(Role, name):
            db.add(Role(name=name, permissions=permissions))
    db.flush()


def check_password_policy(password: str) -> None:
    if len(password) < 12 or password.isalpha() or password.isdigit():
        raise invalid("Passwords need at least 12 characters mixing letters with digits or symbols")


def create_user(db: Session, email: str, full_name: str, password: str, role: str) -> User:
    check_password_policy(password)
    if role not in DEFAULT_ROLE_PERMISSIONS:
        raise invalid(f"role must be one of {list(DEFAULT_ROLE_PERMISSIONS)}")
    email = email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise AppError(409, "CONFLICT", "A user with this email already exists")
    user = User(email=email, full_name=full_name, role=role,
                password_hash=hash_password(password))
    db.add(user)
    db.flush()
    return user


def _issue(db: Session, user: User, family: str) -> str:
    token, digest = new_refresh_token()
    db.add(RefreshToken(user_id=user.id, token_hash=digest, family_id=family,
                        expires_at=now() + timedelta(days=get_settings().refresh_token_days)))
    return token


def login(db: Session, email: str, password: str) -> tuple[User, str]:
    user = db.scalar(select(User).where(User.email == email.strip().lower()).with_for_update())
    ok = verify_password(password, user.password_hash if user else None)
    locked = user and user.locked_until and user.locked_until > now()
    if not user or not user.is_active or locked or not ok:
        if user and not ok and not locked:
            user.failed_logins += 1
            if user.failed_logins >= MAX_FAILURES:
                user.locked_until = now() + timedelta(minutes=LOCK_MINUTES)
                user.failed_logins = 0
        audit.record(db, user, "auth.login_failed", "user", user.id if user else None, email=email[:254])
        db.commit()
        raise BAD_LOGIN
    user.failed_logins, user.locked_until = 0, None
    token = _issue(db, user, uid())
    audit.record(db, user, "auth.login", "user", user.id)
    db.commit()
    return user, token


def revoke_family(db: Session, family: str) -> None:
    db.execute(update(RefreshToken).where(RefreshToken.family_id == family).values(revoked=True))


def rotate(db: Session, token: str | None) -> tuple[User, str]:
    expired = AppError(401, "SESSION_EXPIRED", "Please sign in again")
    if not token:
        raise expired
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash(token))
                    .with_for_update())
    if not row:
        raise expired
    if row.used_at or row.revoked:
        # a replayed token means it was copied: end every session descended from it
        revoke_family(db, row.family_id)
        audit.record(db, None, "auth.refresh_reuse", "user", row.user_id)
        db.commit()
        raise expired
    user = db.get(User, row.user_id)
    if row.expires_at < now() or not user.is_active:
        raise expired
    row.used_at = now()
    new = _issue(db, user, row.family_id)
    db.commit()
    return user, new


def logout(db: Session, token: str | None) -> None:
    if not token:
        return
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash(token)))
    if row:
        revoke_family(db, row.family_id)
        audit.record(db, db.get(User, row.user_id), "auth.logout", "user", row.user_id)
        db.commit()
