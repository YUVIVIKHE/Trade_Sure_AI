"""Persistent observable workflow events. Event details must never contain prompts or reasoning."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import WorkflowEvent, uid


def emit(db: Session, *, stage: str, event_type: str, status: str, message: str,
         dedup_key: str, actor_id: str | None = None, case_id: str | None = None,
         document_id: str | None = None, batch_id: str | None = None,
         related_type: str | None = None, related_id: str | None = None,
         attempt: int | None = None, details: dict | None = None) -> WorkflowEvent:
    """Add an event to the caller's transaction; idempotently return an existing event."""
    found = db.scalar(select(WorkflowEvent).where(WorkflowEvent.dedup_key == dedup_key))
    if found:
        return found
    event = WorkflowEvent(id=uid(), case_id=case_id, document_id=document_id, batch_id=batch_id,
                          actor_id=actor_id, stage=stage, event_type=event_type, status=status,
                          message=message, related_type=related_type, related_id=related_id,
                          attempt=attempt, dedup_key=dedup_key, details=details or {})
    db.add(event)
    return event


def event_dict(event: WorkflowEvent, actor_name: str | None = None) -> dict:
    return {"id": event.id, "case_id": event.case_id, "document_id": event.document_id,
            "batch_id": event.batch_id, "actor_id": event.actor_id,
            "actor_name": actor_name, "stage": event.stage, "event_type": event.event_type,
            "status": event.status, "message": event.message,
            "related_type": event.related_type, "related_id": event.related_id,
            "attempt": event.attempt, "details": event.details, "at": event.at.isoformat()}


def transition(db: Session, dedup_key: str, status: str, message: str | None = None) -> None:
    event = db.scalar(select(WorkflowEvent).where(WorkflowEvent.dedup_key == dedup_key))
    if event:
        event.status = status
        if message:
            event.message = message
