import hashlib
import secrets
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from ..models import now, uid
from .config import get_settings

_hasher = PasswordHasher()
_DUMMY = _hasher.hash("timing-equaliser-not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        # verify something even for unknown users so response time leaks nothing
        return _hasher.verify(password_hash or _DUMMY, password) and password_hash is not None
    except (VerificationError, ValueError):
        return False


def access_token(user_id: str) -> str:
    s = get_settings()
    issued = now()
    return jwt.encode({"sub": user_id, "iat": issued, "jti": uid(), "typ": "access",
                       "exp": issued + timedelta(minutes=s.access_token_minutes)},
                      s.secret_key, algorithm="HS256")


def read_access_token(token: str) -> str | None:
    try:
        claims = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"],
                            options={"require": ["exp", "sub", "typ"]})
    except jwt.PyJWTError:
        return None
    return claims["sub"] if claims["typ"] == "access" else None


def new_refresh_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(48)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
