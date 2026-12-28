from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db
from ..core.errors import conflict, invalid, not_found
from ..core.permissions import (ADMIN, AUDITOR, PERMISSIONS, READ_ONLY, WORKSPACE_LABELS)
from ..core.security import hash_password
from ..models import (Approval, AuditLog, AuthSession, Broker, Chunk, Document, KnowledgeDocument,
                      RefreshToken, Role, User, UserRoleGrant)
from ..schemas import (BrokerIn, RoleGrantsUpdate, RolePermissions, ResetRequest, RulesUpdate,
                       UserCreate, UserUpdate)
from ..services import ai, audit, auth, knowledge, reconciliation, reset
from .deps import Page, current_user, permissions_of, require
from .serialize import row

router = APIRouter(tags=["Administration"])
HIDDEN = ("password_hash", "failed_logins")


@router.get("/users")
def users(page: Page = Depends(), user=Depends(require("users:manage")), db: Session = Depends(get_db)):
    def item(u):
        granted = db.scalars(select(UserRoleGrant.role_name).where(
            UserRoleGrant.user_id == u.id).order_by(UserRoleGrant.role_name))
        return {**row(u, *HIDDEN), "granted_roles": list(granted)}
    return page.of(db, select(User).order_by(User.full_name), item)


@router.get("/users/assignable")
def assignable(user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(User).where(User.is_active).order_by(User.full_name))
    operational = {"ADMIN", "TRADE_OPERATIONS", "RECONCILIATION_SPECIALIST",
                   "EXCEPTION_INVESTIGATOR", "SUPERVISOR"}
    rows = [person for person in rows if db.scalar(select(UserRoleGrant.role_name).where(
        UserRoleGrant.user_id == person.id, UserRoleGrant.role_name.in_(operational)).limit(1))]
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
        if body.role:
            auth.reset_legacy_grant(db, user, target)
        else:
            for token in db.scalars(select(RefreshToken).where(RefreshToken.user_id == target.id)):
                token.revoked = True
            db.execute(delete(AuthSession).where(AuthSession.user_id == target.id))
    changes.pop("password", None)
    audit.record(db, user, "user.update", "user", target.id, **changes,
                 password_reset=bool(body.password))
    db.commit()
    return row(target, *HIDDEN)


@router.put("/users/{user_id}/role-grants")
def set_user_grants(user_id: str, body: RoleGrantsUpdate,
                    user=Depends(require("users:manage")), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target:
        raise not_found("User")
    granted = auth.set_workspace_grants(db, user, target, body.roles)
    audit.record(db, user, "user.role_grants", "user", target.id,
                 roles=granted, target_legacy_role=target.role)
    db.commit()
    return {"user_id": target.id, "roles": granted}


@router.get("/roles")
def roles(user=Depends(require("users:manage")), db: Session = Depends(get_db)):
    return {"permissions": PERMISSIONS, "roles": [row(r) for r in db.scalars(select(Role))],
            "workspaces": [{"name": name, "label": label,
                            "base_role": {"ADMIN": "ADMIN", "AUDITOR": "AUDITOR",
                                          "SUPERVISOR": "APPROVER"}.get(name, "OPERATIONS")}
                           for name, label in WORKSPACE_LABELS.items()]}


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
            "ai_provider": s.ai_provider, "ai_agent_mode": s.ai_agent_mode,
            "email_mode": s.email_mode,
            "email_configured": bool(s.smtp_host and s.smtp_from),
            "imap_configured": bool(s.imap_host and s.imap_username),
            "max_upload_mb": s.max_upload_mb,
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
def knowledge_list(category: str | None = None, status: str | None = None,
                   search: str = "", user=Depends(require("exceptions:read")),
                   db: Session = Depends(get_db)):
    permissions = permissions_of(db, user)
    query = select(KnowledgeDocument).order_by(KnowledgeDocument.title, KnowledgeDocument.version.desc())
    if not permissions.intersection({"knowledge:manage", "knowledge:approve"}):
        query = query.where(KnowledgeDocument.status == "APPROVED",
                            KnowledgeDocument.approval_status == "APPROVED")
    elif status:
        query = query.where(KnowledgeDocument.status == status)
    if category:
        query = query.where(KnowledgeDocument.category == category)
    if search.strip():
        query = query.where(KnowledgeDocument.title.ilike(f"%{search.strip()}%"))
    return [knowledge.serialize_document(db, d) for d in db.scalars(query.limit(500)).all()]


@router.get("/knowledge/embedding-status")
def knowledge_embedding_status(user=Depends(require("exceptions:read"))):
    return knowledge.embedding_status()


@router.get("/knowledge/search")
def knowledge_search(q: str, limit: int = 8, category: str | None = None,
                    issuer: str | None = None, source: str | None = None,
                    version: int | None = None, historical: bool = False,
                    user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    result = knowledge.search(db, q, limit, actor=user, category=category, issuer=issuer,
                              source=source, version=version, historical=historical)
    db.commit()
    return result


@router.get("/knowledge/{document_id}/versions")
def knowledge_versions(document_id: str, user=Depends(require("exceptions:read")),
                       db: Session = Depends(get_db)):
    versions = knowledge.versions(db, document_id)
    permissions = permissions_of(db, user)
    if not permissions.intersection({"knowledge:manage", "knowledge:approve"}):
        versions = [item for item in versions if item.status == "APPROVED"]
    return [knowledge.serialize_document(db, item) for item in versions]


@router.get("/knowledge/{document_id}")
def knowledge_detail(document_id: str, user=Depends(require("exceptions:read")),
                     db: Session = Depends(get_db)):
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise not_found("Knowledge document")
    permissions = permissions_of(db, user)
    if document.status != "APPROVED" and not permissions.intersection({"knowledge:manage", "knowledge:approve"}):
        from ..core.errors import forbidden
        raise forbidden()
    item = knowledge.serialize_document(db, document)
    item["chunks"] = [{"id": chunk.id, "position": chunk.position,
                       "source_location": chunk.source_location, "heading": chunk.heading,
                       "content_hash": chunk.content_hash, "text": chunk.text}
                      for chunk in db.scalars(select(Chunk).where(
                          Chunk.knowledge_document_id == document.id).order_by(Chunk.position))]
    return item


@router.post("/knowledge", status_code=201)
def knowledge_add(title: str = Form(..., max_length=200), category: str = Form(...),
                  description: str = Form("", max_length=4000),
                  issuer: str = Form("Fictional demonstration source", max_length=200),
                  source_reference: str = Form("", max_length=500),
                  effective_from: date | None = Form(None), effective_to: date | None = Form(None),
                  family_id: str | None = Form(None), document_code: str = Form("", max_length=80),
                  conflict_group: str = Form("", max_length=80),
                  submit_for_review: bool = Form(True),
                  file: UploadFile = File(...), user=Depends(require("knowledge:manage")),
                  db: Session = Depends(get_db)):
    data = file.file.read(5 * 1024 * 1024 + 1)
    document = knowledge.add(db, user, title, category, file.filename, data,
        description=description, issuer=issuer, source_reference=source_reference,
        effective_from=effective_from, effective_to=effective_to, family_id=family_id,
        document_code=document_code, conflict_group=conflict_group,
        submit_for_review=submit_for_review)
    return knowledge.serialize_document(db, document)


@router.post("/knowledge/{document_id}/approve")
def knowledge_approve(document_id: str, user=Depends(require("knowledge:approve")),
                      db: Session = Depends(get_db)):
    return knowledge.serialize_document(db, knowledge.approve(db, user, document_id))


@router.post("/knowledge/{document_id}/submit-for-review")
def knowledge_submit_for_review(document_id: str, user=Depends(require("knowledge:manage")),
                                db: Session = Depends(get_db)):
    return knowledge.serialize_document(db, knowledge.submit_for_review(db, user, document_id))


@router.post("/knowledge/{document_id}/archive")
def knowledge_archive(document_id: str, user=Depends(require("knowledge:manage")),
                      db: Session = Depends(get_db)):
    return knowledge.serialize_document(db, knowledge.archive(db, user, document_id))


@router.post("/knowledge/{document_id}/reprocess")
def knowledge_reprocess(document_id: str, user=Depends(require("knowledge:manage")),
                        db: Session = Depends(get_db)):
    return knowledge.serialize_document(db, knowledge.reprocess(db, user, document_id))


@router.post("/knowledge/{document_id}/reindex")
def knowledge_reindex(document_id: str, user=Depends(require("knowledge:manage")),
                      db: Session = Depends(get_db)):
    return knowledge.serialize_document(db, knowledge.reindex(db, user, document_id))


@router.delete("/knowledge/{document_id}", status_code=204)
def knowledge_delete(document_id: str, user=Depends(require("knowledge:manage")),
                     db: Session = Depends(get_db)):
    knowledge.archive(db, user, document_id)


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
