"""
FILE: app/checker.py
WHAT: The heart of the app. Visits every due URL, saves the result, and opens or
      closes incidents.
WHY:  Checking 50 sites one after another could take minutes. With async we start
      them all and wait for them together.
HOW:  1. ask the database which monitors are due
      2. asyncio.gather() runs one probe() per monitor at the same time
      3. save the results one by one (one database session is not for parallel use)
      A loop started in main.py repeats this every few seconds.
"""
import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urljoin

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts import send_discord
from app.config import settings
from app.database import SessionLocal
from app.models import Check, Incident, Monitor, User, aware, now
from app.safety import UnsafeURL, ensure_public_url

logger = logging.getLogger(__name__)

LOOP_SECONDS = 10
AT_ONCE = 20          # most requests running at the same time
FAILS_BEFORE_DOWN = 2  # one blip is not an outage
KEEP_DAYS = 30

# The background loop and "Check now" can finish together. They take turns saving.
save_lock = asyncio.Lock()


@dataclass
class Result:
    """What happened when we visited a URL."""
    ok: bool
    status_code: int | None = None
    response_ms: int | None = None
    error: str | None = None


async def probe(client: httpx.AsyncClient, url: str) -> Result:
    """Visit one URL. It never raises: every problem becomes a Result."""
    started = time.perf_counter()
    try:
        for _ in range(4):  # the page itself plus up to 3 redirects
            await ensure_public_url(url)  # check EVERY hop, a redirect can point inside
            # stream() reads only the status and headers, not a huge page body
            async with client.stream("GET", url) as response:
                location = response.headers.get("location")
                status = response.status_code
            if 300 <= status < 400 and location:
                url = urljoin(url, location)
                continue
            elapsed = int((time.perf_counter() - started) * 1000)
            error = None if status < 400 else f"HTTP {status}"
            return Result(status < 400, status, elapsed, error)
        return Result(False, error="Too many redirects")
    except UnsafeURL as error:
        return Result(False, error=str(error))
    except httpx.TimeoutException:
        return Result(False, error="Timed out")
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        return Result(False, error=f"Could not connect ({type(error).__name__})")


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=settings.check_timeout_seconds,
        follow_redirects=False,  # we follow them ourselves, after checking
        trust_env=False,
        headers={"User-Agent": "PingPal/1.0"},
    )


async def save_result(db: AsyncSession, monitor: Monitor, result: Result) -> str | None:
    """Stores one check. Returns an alert message if the site went down or came back."""
    moment = now()
    db.add(Check(monitor_id=monitor.id, checked_at=moment, **vars(result)))
    monitor.last_checked_at = moment
    monitor.fail_count = 0 if result.ok else monitor.fail_count + 1

    open_incident = await db.scalar(
        select(Incident).where(Incident.monitor_id == monitor.id, Incident.ended_at.is_(None))
    )

    if result.ok:
        monitor.is_up = True
        if open_incident:
            open_incident.ended_at = moment
            minutes = round((moment - aware(open_incident.started_at)).total_seconds() / 60)
            return f"✅ {monitor.name} is back up (was down about {minutes} min)"
    elif monitor.fail_count >= FAILS_BEFORE_DOWN:
        monitor.is_up = False
        if not open_incident:
            db.add(Incident(monitor_id=monitor.id, reason=result.error or "Failed", started_at=moment))
            return f"🔴 {monitor.name} is down: {result.error}"
    return None


async def check_monitors(db: AsyncSession, monitors: list[Monitor]) -> None:
    """Check the given monitors all at once, then save and alert."""
    limit = asyncio.Semaphore(AT_ONCE)

    async with new_client() as client:
        async def limited(url: str) -> Result:
            async with limit:
                return await probe(client, url)

        results = await asyncio.gather(*(limited(m.url) for m in monitors))

    alerts: list[tuple[str, str]] = []
    async with save_lock:
        for checked, result in zip(monitors, results, strict=True):
            # Read the row again: it may have changed (or been deleted) while we were waiting
            monitor = await db.get(Monitor, checked.id, populate_existing=True)
            if not monitor:
                continue
            message = await save_result(db, monitor, result)
            if not result.ok:
                logger.info("Check failed for monitor %s: %s", monitor.id, result.error)
            if message:
                user = await db.get(User, monitor.user_id)
                if user and user.discord_webhook:
                    alerts.append((user.discord_webhook, message))
        await db.commit()  # save first, so an alert problem can't lose data

    await asyncio.gather(*(send_discord(webhook, message) for webhook, message in alerts))


async def due_monitors(db: AsyncSession) -> list[Monitor]:
    active = (await db.scalars(select(Monitor).where(Monitor.is_active.is_(True)))).all()
    moment = now()
    return [
        m for m in active
        if m.last_checked_at is None
        or moment - aware(m.last_checked_at) >= timedelta(seconds=m.interval_seconds - 2)
    ]


async def checker_loop() -> None:
    cleaned_at = 0.0
    while True:
        try:
            async with SessionLocal() as db:
                monitors = await due_monitors(db)
                if monitors:
                    await check_monitors(db, monitors)
                if time.monotonic() - cleaned_at > 3600:  # once an hour, drop old rows
                    await db.execute(delete(Check).where(Check.checked_at < now() - timedelta(days=KEEP_DAYS)))
                    await db.commit()
                    cleaned_at = time.monotonic()
        except Exception:
            logger.exception("Checker round failed")  # log it and keep going
        await asyncio.sleep(LOOP_SECONDS)
