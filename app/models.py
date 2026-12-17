"""
FILE: app/models.py
WHAT: The database tables, written as Python classes.
WHY:  This is the shape of your data:
        profiles 1 --- many  monitors  1 --- many  checks
                                     1 --- many  incidents
HOW:  One class per table. mapped_column() is one column. ForeignKey links a row to
      its parent, and ondelete="CASCADE" removes the children with the parent.
      An Index makes a common search fast.
"""
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def now() -> datetime:
    return datetime.now(UTC)


def aware(moment: datetime) -> datetime:
    """SQLite (used in tests) forgets the timezone. Postgres keeps it."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class User(Base):
    """Our settings for a person. Email and password live in Supabase, not here."""
    __tablename__ = "profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # the Supabase user id
    status_slug: Mapped[str] = mapped_column(String(16), unique=True)  # public status page address
    discord_webhook: Mapped[str | None] = mapped_column(String(300))


class Monitor(Base):
    """One website or API that a user wants watched."""
    __tablename__ = "monitors"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    url: Mapped[str] = mapped_column(String(500))
    interval_seconds: Mapped[int] = mapped_column(default=60)
    is_active: Mapped[bool] = mapped_column(default=True)
    is_public: Mapped[bool] = mapped_column(default=False)  # shown on the status page
    is_up: Mapped[bool | None]                              # None = not checked yet
    fail_count: Mapped[int] = mapped_column(default=0)      # failures in a row
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Check(Base):
    """One visit to a URL."""
    __tablename__ = "checks"
    # History and stats always filter by monitor and time, so index that pair
    __table_args__ = (Index("ix_checks_monitor_time", "monitor_id", "checked_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    monitor_id: Mapped[int] = mapped_column(ForeignKey("monitors.id", ondelete="CASCADE"))
    ok: Mapped[bool]
    status_code: Mapped[int | None]
    response_ms: Mapped[int | None]
    error: Mapped[str | None] = mapped_column(String(200))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Incident(Base):
    """A stretch of downtime. ended_at is empty while it is still down."""
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    monitor_id: Mapped[int] = mapped_column(ForeignKey("monitors.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))