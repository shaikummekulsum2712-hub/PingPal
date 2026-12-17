"""
FILE: app/auth.py
WHAT: Password hashing, login tokens, and "who is making this request?".
WHY:  We never store real passwords. After login the user gets a signed token (JWT)
      and sends it with each request in the header:  Authorization: Bearer <token>
HOW:  hashlib.scrypt for passwords. jwt.encode / jwt.decode for tokens.
      current_user() is a dependency: add it to a route and that route needs login.
"""
import hashlib
import secrets
import time
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import User

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)  # random, so equal passwords look different
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    attempt = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return secrets.compare_digest(attempt.hex(), digest)


def make_token(user_id: int) -> str:
    expires = datetime.now(UTC) + timedelta(hours=settings.token_hours)
    return jwt.encode({"sub": str(user_id), "exp": expires}, settings.secret_key, algorithm="HS256")


async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    unauthorized = HTTPException(401, "Please log in", headers={"WWW-Authenticate": "Bearer"})
    if not credentials:
        raise unauthorized
    try:
        # decode() also rejects a changed or expired token
        payload = jwt.decode(credentials.credentials, settings.secret_key, algorithms=["HS256"])
        user = await db.get(User, int(payload["sub"]))
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise unauthorized from None
    if not user:
        raise unauthorized
    return user


# ---------- rate limiting (kept in memory, resets on restart) ----------
_recent: dict[str, list[float]] = {}


def rate_limit(key: str, max_times: int, seconds: int) -> None:
    """Raises 429 if "key" did something more than max_times in the last "seconds"."""
    cutoff = time.monotonic() - seconds
    hits = [t for t in _recent.get(key, []) if t > cutoff]
    if len(hits) >= max_times:
        raise HTTPException(429, "Too many tries. Wait a bit.")
    _recent[key] = [*hits, time.monotonic()]
