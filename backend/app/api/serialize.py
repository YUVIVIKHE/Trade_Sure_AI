from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import User


def plain(value):
    """Decimals go out as strings so no client turns money into binary floats."""
    if isinstance(value, Decimal):
        text = format(value, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def row(obj, *exclude) -> dict:
    return {c.key: plain(getattr(obj, c.key)) for c in obj.__table__.columns if c.key not in exclude}


def names(db: Session) -> dict[str, str]:
    return dict(db.execute(select(User.id, User.full_name)).all())
