"""
FILE: app/main.py
WHAT: The API itself: startup, error handling, logging and every endpoint.
WHY:  This is where a web address is connected to a Python function.
HOW:  app = FastAPI(), then decorate functions: @app.get, @app.post, @app.patch,
      @app.delete. Depends(...) gives a route what it needs (database, user).
      Open /docs while running to try every endpoint.
RUN:  uv run uvicorn app.main:app --reload
"""
import asyncio
import logging
import time
import uuid
from collections.abc import Mapping
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.alerts import send_discord
from app.auth import check_password, current_user, hash_password, make_token, rate_limit
from app.checker import check_monitors, checker_loop
from app.config import settings
from app.database import Base, engine, get_db
from app.models import Check, Incident, Monitor, User
from app.safety import UnsafeURL, ensure_public_url
from app.schemas import (
    CheckOut,
    Credentials,
    IncidentOut,
    Me,
    MonitorCreate,
    MonitorOut,
    MonitorUpdate,
    PublicMonitor,
    Stats,
    Token,
    Webhook,
)
from app.stats import monitor_stats, monitors_with_uptime

MAX_MONITORS = 20

logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s | %(message)s")
logger = logging.getLogger("pingpal")


# ---------- startup and shutdown ----------
@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)  # makes missing tables
        if engine.dialect.name == "postgresql":
            # Stops Supabase's public API from reading the tables
            for table in Base.metadata.tables:
                await connection.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
    task = asyncio.create_task(checker_loop()) if settings.checker_enabled else None
    logger.info("PingPal started")
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    await engine.dispose()


app = FastAPI(title="PingPal", description="Is your website up?", version="1.0", lifespan=lifespan)


# ---------- middleware: runs around every request ----------
@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = uuid.uuid4().hex[:8]
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # The full error goes to the log. The user only gets a safe message.
        logger.exception("[%s] crashed on %s %s", request_id, request.method, request.url.path)
        response = error_response(500, "Something went wrong on our side")
    milliseconds = (time.perf_counter() - started) * 1000
    logger.info("[%s] %s %s -> %s in %.0fms", request_id, request.method,
                request.url.path, response.status_code, milliseconds)
    response.headers["X-Request-ID"] = request_id
    return response


# ---------- every error has the same shape: {"error": "..."} ----------
def error_response(status: int, message: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status, headers=headers)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, error: StarletteHTTPException):
    return error_response(error.status_code, str(error.detail), error.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    first = error.errors()[0]
    field = ".".join(str(part) for part in first["loc"][1:])
    return error_response(422, f"{field}: {first['msg']}")


# ---------- health ----------
@app.get("/health")
async def health(db: AsyncSession = Depends(get_db)):
    await db.execute(text("SELECT 1"))  # proves the database is reachable too
    return {"status": "ok"}


# ---------- accounts ----------
def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@app.post("/api/auth/signup", response_model=Token, status_code=201)
async def signup(body: Credentials, request: Request, db: AsyncSession = Depends(get_db)):
    rate_limit(f"signup:{client_ip(request)}", 10, 3600)
    user = User(username=body.username.lower(), password_hash=hash_password(body.password))
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:  # the unique constraint said no
        raise HTTPException(409, "That username is taken") from None
    return Token(access_token=make_token(user.id))


@app.post("/api/auth/login", response_model=Token)
async def login(body: Credentials, db: AsyncSession = Depends(get_db)):
    username = body.username.lower()
    rate_limit(f"login:{username}", 8, 300)
    user = await db.scalar(select(User).where(User.username == username))
    if not user or not check_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong username or password")
    return Token(access_token=make_token(user.id))


@app.get("/api/me", response_model=Me)
async def me(user: User = Depends(current_user)):
    return Me(username=user.username, has_webhook=bool(user.discord_webhook))


@app.put("/api/me/webhook", response_model=Me)  # PUT = "set it to this", safe to repeat
async def set_webhook(body: Webhook, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    user.discord_webhook = body.url
    await db.commit()
    return Me(username=user.username, has_webhook=bool(user.discord_webhook))


@app.post("/api/me/webhook/test")
async def test_webhook(user: User = Depends(current_user)):
    if not user.discord_webhook:
        raise HTTPException(400, "Save a webhook first")
    rate_limit(f"test:{user.id}", 3, 60)
    if not await send_discord(user.discord_webhook, "👋 PingPal alerts will show up here."):
        raise HTTPException(502, "Discord did not accept the message")  # 502 = the other side failed
    return {"sent": True}


# ---------- monitors ----------
async def own_monitor(
    monitor_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Monitor:
    """A dependency: find the monitor, but only if it belongs to the logged in user."""
    monitor = await db.get(Monitor, monitor_id)
    if not monitor or monitor.user_id != user.id:
        raise HTTPException(404, "Monitor not found")  # 404, so others can't tell it exists
    return monitor


async def refuse_unsafe(url: str) -> None:
    try:
        await ensure_public_url(url)
    except UnsafeURL as error:
        raise HTTPException(400, str(error)) from None


@app.post("/api/monitors", response_model=MonitorOut, status_code=201)
async def create_monitor(body: MonitorCreate, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    count = await db.scalar(select(func.count()).select_from(Monitor).where(Monitor.user_id == user.id))
    if (count or 0) >= MAX_MONITORS:
        raise HTTPException(400, f"You can have up to {MAX_MONITORS} monitors")
    await refuse_unsafe(body.url)
    monitor = Monitor(**body.model_dump(), user_id=user.id)
    db.add(monitor)
    await db.commit()
    return monitor


@app.get("/api/monitors", response_model=list[MonitorOut])
async def list_monitors(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return [
        MonitorOut.model_validate(monitor).model_copy(update={"uptime_24h": uptime})
        for monitor, uptime in await monitors_with_uptime(db, Monitor.user_id == user.id)
    ]


@app.patch("/api/monitors/{monitor_id}", response_model=MonitorOut)
async def update_monitor(
    body: MonitorUpdate, monitor: Monitor = Depends(own_monitor), db: AsyncSession = Depends(get_db)
):
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "url" in changes:
        await refuse_unsafe(changes["url"])
    for field, value in changes.items():
        setattr(monitor, field, value)
    await db.commit()
    return monitor


@app.delete("/api/monitors/{monitor_id}", status_code=204)
async def delete_monitor(monitor: Monitor = Depends(own_monitor), db: AsyncSession = Depends(get_db)):
    await db.delete(monitor)  # the database removes its checks and incidents too
    await db.commit()


@app.post("/api/monitors/{monitor_id}/check", response_model=CheckOut)
async def check_now(monitor: Monitor = Depends(own_monitor), db: AsyncSession = Depends(get_db)):
    rate_limit(f"check:{monitor.id}", 1, 10)
    await check_monitors(db, [monitor])
    return await db.scalar(select(Check).where(Check.monitor_id == monitor.id).order_by(Check.id.desc()).limit(1))


@app.get("/api/monitors/{monitor_id}/checks", response_model=list[CheckOut])
async def history(
    limit: int = Query(50, ge=1, le=500),
    monitor: Monitor = Depends(own_monitor),
    db: AsyncSession = Depends(get_db),
):
    query = select(Check).where(Check.monitor_id == monitor.id).order_by(Check.checked_at.desc()).limit(limit)
    return (await db.scalars(query)).all()


@app.get("/api/monitors/{monitor_id}/stats", response_model=Stats)
async def stats(
    hours: int = Query(24, ge=1, le=720),
    monitor: Monitor = Depends(own_monitor),
    db: AsyncSession = Depends(get_db),
):
    return await monitor_stats(db, monitor.id, hours)


@app.get("/api/monitors/{monitor_id}/incidents", response_model=list[IncidentOut])
async def incidents(monitor: Monitor = Depends(own_monitor), db: AsyncSession = Depends(get_db)):
    query = select(Incident).where(Incident.monitor_id == monitor.id).order_by(Incident.started_at.desc()).limit(20)
    return (await db.scalars(query)).all()


# ---------- public status page (no login) ----------
@app.get("/api/status/{username}", response_model=list[PublicMonitor])
async def public_status(username: str, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.username == username.lower()))
    if not user:
        raise HTTPException(404, "No such status page")
    rows = await monitors_with_uptime(db, Monitor.user_id == user.id, Monitor.is_public.is_(True))
    return [PublicMonitor(name=m.name, is_up=m.is_up, uptime_24h=uptime) for m, uptime in rows]


# ---------- the website (keep last, so the routes above win) ----------
app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "frontend", html=True), name="web")
