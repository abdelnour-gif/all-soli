"""Password hashing and session tokens (standard library only)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, insert, select

from . import db
from .config import settings

_ITER = 240_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _ITER).hex()
    return f"pbkdf2_sha256${_ITER}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters)).hex()
    return hmac.compare_digest(calc, digest)


def _token_hash(token: str) -> str:
    return hmac.new(settings.secret.encode(), token.encode(), hashlib.sha256).hexdigest()


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with db.tx() as c:
        c.execute(delete(db.sessions).where(db.sessions.c.expires_at < datetime.utcnow()))
        c.execute(insert(db.sessions).values(token_hash=_token_hash(token), user_id=user_id,
                                             expires_at=datetime.utcnow() + timedelta(days=settings.session_days)))
    return token


def user_for_token(token: str | None):
    if not token:
        return None
    with db.tx() as c:
        row = c.execute(
            select(db.users).join(db.sessions, db.sessions.c.user_id == db.users.c.id)
            .where(db.sessions.c.token_hash == _token_hash(token), db.sessions.c.expires_at > datetime.utcnow())
        ).mappings().first()
    return dict(row) if row else None


def end_session(token: str) -> None:
    with db.tx() as c:
        c.execute(delete(db.sessions).where(db.sessions.c.token_hash == _token_hash(token)))
