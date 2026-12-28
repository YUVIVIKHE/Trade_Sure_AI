from datetime import timedelta, timezone

from ..core.config import get_settings
from ..models import now


def stale(started_at) -> bool:
    """A job this old was lost with its worker (the hard time limit has passed)."""
    if started_at is None:
        return False
    ts = started_at if started_at.tzinfo is not None else started_at.replace(tzinfo=timezone.utc)
    return now() - ts > timedelta(minutes=get_settings().stale_job_minutes)
