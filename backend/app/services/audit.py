from sqlalchemy.orm import Session

from ..core.context import client_ip, correlation_id
from ..models import AuditLog, User


def record(db: Session, user: User | None, action: str, entity: str,
           entity_id: str | None = None, **details) -> None:
    """Added to the caller's transaction, so the change and its trail commit together."""
    db.add(AuditLog(user_id=user.id if user else None, user_email=user.email if user else None,
                    action=action, entity=entity, entity_id=entity_id, details=details,
                    correlation_id=correlation_id.get(), ip=client_ip.get()))
