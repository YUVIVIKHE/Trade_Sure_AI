from datetime import timedelta

from ..core.config import get_settings
from ..models import now


def stale(started_at) -> bool:
    """A job this old was lost with its worker (the hard time limit has passed)."""
    return started_at is not None and now() - started_at > timedelta(
        minutes=get_settings().stale_job_minutes)
