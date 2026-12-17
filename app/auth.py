"""
FILE: app/auth.py
WHAT: Answers one question: "who is making this request?"
WHY:  Supabase Auth handles sign up, passwords and login tokens for us. The browser
      logs in with Supabase, gets a token, and sends it to our API in the header:
        Authorization: Bearer <token>
      We ask Supabase if that token is real and whose it is.
HOW:  GET <project url>/auth/v1/user with the token. current_user() is a
      dependency: add it to a route and that route needs login.
"""
import logging
import secrets
import time

import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import User

logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


async def fetch_supabase_user(token: str) -> dict | None:
    """Returns the Supabase user behind a token, or None if the token is bad or expired."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{settings.supabase_url}/auth/v1/user",
                headers={"apikey": settings.supabase_publishable_key, "Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError as error:
        logger.error("Could not reach Supabase Auth: %s", type(error).__name__)
        raise HTTPException(503, "Login service is unreachable, try again") from None
    if response.status_code in (401, 403):
        return None
    if response.status_code != 200:
        logger.error("Supabase Auth answered %s", response.status_code)
        raise HTTPException(503, "Login service had a problem, try again")
    return response.json()


async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    unauthorized = HTTPException(401, "Please log in", headers={"WWW-Authenticate": "Bearer"})
    if not credentials:
        raise unauthorized
    account = await fetch_supabase_user(credentials.credentials)
    if not account:
        raise unauthorized

    user = await db.get(User, account["id"])
    if user:
        return user
    # First visit: make our own row for this person's settings
    user = User(id=account["id"], status_slug=secrets.token_hex(4))
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:  # another request from the same person made it a moment ago
        await db.rollback()
        user = await db.get(User, account["id"])
        if not user:
            raise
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