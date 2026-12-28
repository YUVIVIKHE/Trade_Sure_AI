from celery import Celery
from sqlalchemy.exc import OperationalError

from ..core.config import get_settings
from ..core.context import correlation_id, setup_logging
from ..core.db import SessionLocal
from ..extraction import ocr
from ..services import batch_jobs, broker_comms, documents, reconciliation

settings = get_settings()
ocr.configure(settings.tesseract_cmd, settings.tessdata_prefix, settings.tessdata_best_dir)
celery = Celery("tradesure", broker=settings.redis_url)
celery.conf.update(
    task_acks_late=True, worker_prefetch_multiplier=1, task_ignore_result=True,
    task_reject_on_worker_lost=True, broker_connection_retry_on_startup=True,
    task_publish_retry_policy={"max_retries": 2},
    broker_transport_options={"socket_connect_timeout": 3},
    task_soft_time_limit=840, task_time_limit=900,
    worker_hijack_root_logger=False,
    beat_schedule={
        "recover-stale-jobs": {
            "task": "app.workers.celery_app.recover_stale_jobs_task",
            "schedule": 300.0,
        },
    },
)
setup_logging()
MAX_RETRIES = 3


@celery.task(bind=True, max_retries=MAX_RETRIES)
def process_document(self, document_id: str, trace: str | None = None):
    correlation_id.set(trace)
    with SessionLocal() as db:
        try:
            documents.process(db, document_id)
        except (OperationalError, OSError) as exc:  # transient: back off and try again
            if self.request.retries < MAX_RETRIES:
                raise self.retry(exc=exc, countdown=5 * 2 ** self.request.retries)
            db.rollback()
            documents.give_up(db, document_id, "Processing kept failing; retry later")
            raise
        except Exception:
            db.rollback()
            documents.give_up(db, document_id, "Unexpected processing error")
            raise


@celery.task
def run_batch(batch_id: str, trace: str | None = None):
    correlation_id.set(trace)
    with SessionLocal() as db:
        reconciliation.run(db, batch_id)


@celery.task(bind=True, max_retries=MAX_RETRIES)
def run_bulk_import_job_task(self, job_id: str, trace: str | None = None):
    correlation_id.set(trace)
    with SessionLocal() as db:
        try:
            batch_jobs.run_job(db, job_id)
        except (OperationalError, OSError) as exc:
            if self.request.retries < MAX_RETRIES:
                raise self.retry(exc=exc, countdown=5 * 2 ** self.request.retries)
            raise


@celery.task(bind=True, max_retries=MAX_RETRIES)
def send_broker_message_task(self, message_id: str, trace: str | None = None):
    correlation_id.set(trace)
    with SessionLocal() as db:
        try:
            broker_comms.dispatch(db, message_id)
        except Exception as exc:
            if getattr(exc, "code", None) == "EMAIL_FAILED" and self.request.retries < MAX_RETRIES:
                raise self.retry(exc=exc, countdown=30 * 2 ** self.request.retries)
            raise


@celery.task
def poll_broker_inbox_task(_unused: str = "", trace: str | None = None):
    correlation_id.set(trace)
    with SessionLocal() as db:
        broker_comms.poll_imap(db)


@celery.task
def recover_stale_jobs_task(_unused: str = "", trace: str | None = None):
    correlation_id.set(trace)
    with SessionLocal() as db:
        batch_jobs.recover_stale_jobs(db)


def enqueue(task, item_id: str = "") -> bool:
    """False when the queue cannot be reached, so the caller can record that."""
    if get_settings().tasks_eager:
        task.apply(args=(item_id, correlation_id.get()))
        return True
    try:
        task.apply_async(args=(item_id, correlation_id.get()))
        return True
    except Exception as exc:
        import logging

        logging.getLogger(__name__).error("could not queue task: %s", type(exc).__name__)
        return False
