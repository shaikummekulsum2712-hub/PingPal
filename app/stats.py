"""
FILE: app/stats.py
WHAT: Questions we ask the database: uptime, average speed, and so on.
WHY:  The database can count millions of rows far faster than a Python loop, so we
      ask for the answer and not for all the rows.
HOW:  select() with func.count / func.avg / func.max, plus join and group_by.
      See sql/queries.sql for the same thing written in plain SQL.
"""
from datetime import timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Check, Monitor, now
from app.schemas import Stats


def percent(good: int, total: int) -> float | None:
    return round(good * 100 / total, 2) if total else None


async def monitor_stats(db: AsyncSession, monitor_id: int, hours: int) -> Stats:
    failed = func.sum(case((Check.ok.is_(False), 1), else_=0))
    total, failed_count, average, slowest = (await db.execute(
        select(func.count(Check.id), failed, func.avg(Check.response_ms), func.max(Check.response_ms))
        .where(Check.monitor_id == monitor_id, Check.checked_at >= now() - timedelta(hours=hours))
    )).one()
    failed_count = int(failed_count or 0)
    return Stats(
        total_checks=total,
        failed_checks=failed_count,
        uptime_percent=percent(total - failed_count, total),
        average_ms=round(average) if average is not None else None,
        slowest_ms=slowest,
    )


async def monitors_with_uptime(db: AsyncSession, *conditions) -> list[tuple[Monitor, float | None]]:
    """One query for all monitors and their 24h uptime (not one query per monitor)."""
    good = func.sum(case((Check.ok.is_(True), 1), else_=0))
    recent = (Check.monitor_id == Monitor.id) & (Check.checked_at >= now() - timedelta(hours=24))
    rows = await db.execute(
        select(Monitor, func.count(Check.id), good)
        .outerjoin(Check, recent)  # outer join keeps monitors that have no checks yet
        .where(*conditions)
        .group_by(Monitor.id)
        .order_by(Monitor.id)
    )
    return [(monitor, percent(int(ok or 0), total)) for monitor, total, ok in rows.all()]
