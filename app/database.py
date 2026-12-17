"""
FILE: app/database.py
WHAT: Opens the connection to PostgreSQL and hands out sessions.
WHY:  Every request needs to talk to the database. Creating the engine once and
      reusing its pool of connections is much faster than reconnecting each time.
HOW:  create_async_engine(url) -> async_sessionmaker(engine) -> a get_db() function
      that "yields" a session. FastAPI calls it for you (dependency injection).
"""
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

# statement_cache_size=0 is needed for Supabase's connection pooler
connect_args = {"statement_cache_size": 0} if "asyncpg" in settings.database_url else {}

engine = create_async_engine(settings.database_url, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    """Every table class inherits from this."""


async def get_db() -> AsyncIterator[AsyncSession]:
    # "async with" closes the session even if the request crashes
    async with SessionLocal() as session:
        yield session
