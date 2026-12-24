from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db
from ..core.errors import conflict, invalid, not_found
from ..core.permissions import ADMIN, AUDITOR, PERMISSIONS, READ_ONLY
from ..core.security import hash_password
from ..models import (Approval, AuditLog, Broker, Document, KnowledgeDocument, RefreshToken, Role,
                      User)
from ..schemas import BrokerIn, RolePermissions, ResetRequest, RulesUpdate, UserCreate, UserUpdate
from ..services import ai, audit, auth, knowledge, reconciliation, reset
from .deps import Page, current_user, permissions_of, require
from .serialize import row

router = APIRouter(tags=["Administration"])
HIDDEN = ("password_hash", "failed_logins")


@router.get("/users")
def users(page: Page = Depends(), user=Depends(require("users:manage")), db: Session = Depends(get_db)):
    return page.of(db, select(User).order_by(User.full_name), lambda u: row(u, *HIDDEN))


@router.get("/users/assignable")
def assignable(user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(User).where(User.is_active, User.role.in_(["ADMIN", "OPERATIONS"]))
                      .order_by(User.full_name))
    return [{"id": u.id, "full_name": u.full_name, "role": u.role} for u in rows]


@router.post("/users", status_code=201)
def create_user(body: UserCreate, user=Depends(require("users:manage")), db: Session = Depends(get_db)):
    created = auth.create_user(db, body.email, body.full_name, body.password, body.role)
    audit.record(db, user, "user.create", "user", created.id, email=created.email, role=body.role)
    db.commit()
    return row(created, *HIDDEN)


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserUpdate, user=Depends(require("users:manage")),
                db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target:
        raise not_found("User")
    changes = body.model_dump(exclude_none=True)
    if target.id == user.id and (body.is_active is False or (body.role and body.role != target.role)):
        raise invalid("You cannot deactivate yourself or change your own role")
    if body.password:
        auth.check_password_policy(body.password)
        target.password_hash = hash_password(body.password)
        target.locked_until = None
    for name in ("full_name", "role", "is_active"):
        if name in changes:
            setattr(target, name, changes[name])
    if body.password or body.is_active is False or body.role:
        for token in db.scalars(select(RefreshToken).where(RefreshToken.user_id == target.id)):
            token.revoked = True
    changes.pop("password", None)
    audit.record(db, user, "user.update", "user", target.id, **changes,
                 password_reset=bool(body.password))
    db.commit()
    return row(target, *HIDDEN)


@router.get("/roles")
def roles(user=Depends(require("users:manage")), db: Session = Depends(get_db)):
    return {"permissions": PERMISSIONS, "roles": [row(r) for r in db.scalars(select(Role))]}


@router.put("/roles/{name}")
def set_role(name: str, body: RolePermissions, user=Depends(require("users:manage")),
             db: Session = Depends(get_db)):
    role = db.get(Role, name)
    if not role:
        raise not_found("Role")
    if name == ADMIN:
        raise invalid("Administrator permissions are fixed to prevent lock-out")
    wanted = set(body.permissions)
    if wanted - set(PERMISSIONS):
        raise invalid(f"Unknown permissions: {sorted(wanted - set(PERMISSIONS))}")
    if name == AUDITOR and wanted - READ_ONLY:
        raise invalid("Auditors are read-only")
    audit.record(db, user, "role.update", "role", name, before=role.permissions,
                 after=sorted(wanted))
    role.permissions = sorted(wanted)
    db.commit()
    return row(role)


@router.get("/brokers")
def brokers(user=Depends(require("documents:read")), db: Session = Depends(get_db)):
    return [row(b) for b in db.scalars(select(Broker).order_by(Broker.name))]


def _save_broker(db: Session, broker: Broker, body: BrokerIn, user: User, action: str):
    for key, value in body.model_dump().items():
        setattr(broker, key, value)
    db.add(broker)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise conflict("A broker with this name already exists") from exc
    audit.record(db, user, action, "broker", broker.id, **body.model_dump())
    db.commit()
    return row(broker)


@router.post("/brokers", status_code=201)
def create_broker(body: BrokerIn, user=Depends(require("brokers:manage")), db: Session = Depends(get_db)):
    return _save_broker(db, Broker(), body, user, "broker.create")


@router.put("/brokers/{broker_id}")
def update_broker(broker_id: str, body: BrokerIn, user=Depends(require("brokers:manage")),
                  db: Session = Depends(get_db)):
    broker = db.get(Broker, broker_id)
    if not broker:
        raise not_found("Broker")
    return _save_broker(db, broker, body, user, "broker.update")


@router.get("/settings")
def settings(user=Depends(current_user), db: Session = Depends(get_db)):
    s = get_settings()
    rules = reconciliation.active_rules(db)
    db.commit()
    return {"rules": row(rules), "ai_configured": ai.available(),
            "email_configured": bool(s.smtp_host and s.smtp_from), "max_upload_mb": s.max_upload_mb,
            "ocr_confidence_threshold": s.ocr_confidence_threshold,
            "can_manage_rules": "rules:manage" in permissions_of(db, user),
            "can_reset_data": reset.allowed(user)}


@router.post("/settings/clear-data")
def clear_data(body: ResetRequest, user=Depends(require("users:manage")),
               db: Session = Depends(get_db)):
    """Permanently removes documents, trades, runs and everything made from them."""
    return reset.clear_data(db, user)


@router.put("/settings/rules")
def set_rules(body: RulesUpdate, user=Depends(require("rules:manage")), db: Session = Depends(get_db)):
    return row(reconciliation.save_rules(db, user, body.config, body.note))


@router.get("/knowledge")
def knowledge_list(user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    return [row(d) for d in db.scalars(select(KnowledgeDocument)
                                       .order_by(KnowledgeDocument.created_at.desc()))]


@router.post("/knowledge", status_code=201)
def knowledge_add(title: str = Form(..., max_length=200), category: str = Form(...),
                  file: UploadFile = File(...), user=Depends(require("knowledge:manage")),
                  db: Session = Depends(get_db)):
    data = file.file.read(5 * 1024 * 1024 + 1)
    return row(knowledge.add(db, user, title, category, file.filename, data))


@router.delete("/knowledge/{document_id}", status_code=204)
def knowledge_delete(document_id: str, user=Depends(require("knowledge:manage")),
                     db: Session = Depends(get_db)):
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise not_found("Document")
    audit.record(db, user, "knowledge.delete", "knowledge", document_id, title=document.title)
    db.delete(document)
    db.commit()


@router.get("/audit-logs")
def audit_logs(action: str = "", entity: str | None = None, entity_id: str | None = None,
               user_email: str = "", since: datetime | None = None, until: datetime | None = None,
               page: Page = Depends(), user=Depends(require("audit:read")),
               db: Session = Depends(get_db)):
    query = select(AuditLog).order_by(AuditLog.id.desc())
    if action:
        query = query.where(AuditLog.action.startswith(action, autoescape=True))
    if entity:
        query = query.where(AuditLog.entity == entity)
    if entity_id:
        query = query.where(AuditLog.entity_id == entity_id)
    if user_email:
        query = query.where(AuditLog.user_email.icontains(user_email, autoescape=True))
    if since:
        query = query.where(AuditLog.at >= since)
    if until:
        query = query.where(AuditLog.at <= until)
    return page.of(db, query, row)


@router.get("/dashboard/activity")
def activity(user=Depends(require("reports:read")), db: Session = Depends(get_db)):
    """Recent items for the dashboard, limited to what this person may see."""
    granted = permissions_of(db, user)
    out = {"uploads": [], "approvals_pending": 0, "activity": []}
    if "documents:read" in granted:
        out["uploads"] = [row(d, "storage_key") for d in db.scalars(
            select(Document).order_by(Document.uploaded_at.desc()).limit(5))]
    if "exceptions:read" in granted:
        out["approvals_pending"] = len(db.scalars(
            select(Approval.id).where(Approval.status == "PENDING")).all())
    if "audit:read" in granted:
        query = select(AuditLog)
    else:
        query = select(AuditLog).where(AuditLog.user_id == user.id)
    out["activity"] = [row(a) for a in db.scalars(query.order_by(AuditLog.id.desc()).limit(8))]
    return out
