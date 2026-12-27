from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, invalid
from ..core.permissions import DEFAULT_ROLE_PERMISSIONS
from ..core.security import hash_password, new_refresh_token, token_hash, verify_password
from ..models import AuthSession, RefreshToken, Role, User, UserRoleGrant, now, uid
from ..core.permissions import (ADMIN, AUDITOR, EXCEPTION_INVESTIGATOR,
                                RECONCILIATION_SPECIALIST, SUPERVISOR, TRADE_OPERATIONS,
                                WORKSPACES)
from . import audit

MAX_FAILURES, LOCK_MINUTES = 5, 15
BAD_LOGIN = AppError(401, "INVALID_CREDENTIALS", "Email or password is incorrect")


def seed_roles(db: Session) -> None:
    for name, permissions in DEFAULT_ROLE_PERMISSIONS.items():
        if not db.get(Role, name):
            db.add(Role(name=name, permissions=permissions))
    db.flush()


def check_password_policy(password: str) -> None:
    if (len(password) < 12 or not any(c.isalpha() for c in password)
            or not any(not c.isalpha() for c in password)):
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
    workspace = {"ADMIN": ADMIN, "OPERATIONS": TRADE_OPERATIONS,
                 "APPROVER": SUPERVISOR, "AUDITOR": AUDITOR}[role]
    db.add(UserRoleGrant(user_id=user.id, role_name=workspace, granted_by=None))
    return user


def grants(db: Session, user: User) -> list[str]:
    return list(db.scalars(select(UserRoleGrant.role_name).where(
        UserRoleGrant.user_id == user.id).order_by(UserRoleGrant.role_name)))


def can_select(db: Session, user: User, role_name: str) -> bool:
    if role_name not in WORKSPACES:
        return False
    if role_name == ADMIN and user.role != "ADMIN":
        return False
    return db.get(UserRoleGrant, (user.id, role_name)) is not None


def default_workspace(role: str) -> str:
    return {"ADMIN": ADMIN, "OPERATIONS": TRADE_OPERATIONS,
            "APPROVER": SUPERVISOR, "AUDITOR": AUDITOR}[role]


def set_workspace_grants(db: Session, actor: User, target: User, workspaces: list[str]) -> list[str]:
    from ..core.errors import forbidden

    if actor.id == target.id:
        raise forbidden("You cannot grant or revoke workspaces for your own identity")
    if len(set(workspaces)) != len(workspaces) or any(r not in WORKSPACES or r == ADMIN
                                                     for r in workspaces):
        raise invalid("Choose unique operational workspace roles; administrator access is separate")
    wanted = set(workspaces)
    if target.role == "ADMIN":
        wanted.add(ADMIN)
    db.execute(delete(UserRoleGrant).where(UserRoleGrant.user_id == target.id))
    for role_name in sorted(wanted):
        db.add(UserRoleGrant(user_id=target.id, role_name=role_name, granted_by=actor.id))
    return sorted(wanted)


def reset_legacy_grant(db: Session, actor: User, target: User) -> None:
    db.execute(delete(UserRoleGrant).where(UserRoleGrant.user_id == target.id))
    workspace = default_workspace(target.role)
    db.add(UserRoleGrant(user_id=target.id, role_name=workspace, granted_by=actor.id))
    db.execute(update(RefreshToken).where(RefreshToken.user_id == target.id).values(revoked=True))
    db.execute(delete(AuthSession).where(AuthSession.user_id == target.id))


def _issue(db: Session, user: User, family: str) -> str:
    token, digest = new_refresh_token()
    db.add(RefreshToken(user_id=user.id, token_hash=digest, family_id=family,
                        expires_at=now() + timedelta(days=get_settings().refresh_token_days)))
    return token


def login(db: Session, email: str, password: str) -> tuple[User, str, str]:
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
    family = uid()
    token = _issue(db, user, family)
    workspace = default_workspace(user.role)
    if not can_select(db, user, workspace):
        workspace = next(iter(grants(db, user)), None)
    db.add(AuthSession(family_id=family, user_id=user.id, active_role=workspace))
    user.active_role = workspace
    user.active_session_id = family
    audit.record(db, user, "auth.login", "user", user.id)
    db.commit()
    return user, token, family


def revoke_family(db: Session, family: str) -> None:
    db.execute(update(RefreshToken).where(RefreshToken.family_id == family).values(revoked=True))


def rotate(db: Session, token: str | None) -> tuple[User, str, str]:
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
    session = db.get(AuthSession, row.family_id)
    if not session or session.user_id != user.id:
        raise expired
    if session.active_role and not can_select(db, user, session.active_role):
        session.active_role = None
    user.active_role = session.active_role
    user.active_session_id = session.family_id
    row.used_at = now()
    new = _issue(db, user, row.family_id)
    db.commit()
    return user, new, row.family_id


def logout(db: Session, token: str | None) -> None:
    if not token:
        return
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash(token)))
    if row:
        revoke_family(db, row.family_id)
        session = db.get(AuthSession, row.family_id)
        if session:
            db.delete(session)
        audit.record(db, db.get(User, row.user_id), "auth.logout", "user", row.user_id)
        db.commit()
