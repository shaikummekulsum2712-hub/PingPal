"""
FILE: app/schemas.py
WHAT: The shape of the data coming IN to the API and going OUT of it.
WHY:  Bad input gets rejected automatically with a 422, and private columns like
      password_hash can never leak, because they are not listed here.
HOW:  One Pydantic class per request or response. Type hints are the rules,
      Field() adds limits, field_validator adds your own checks.
NOTE: models.py = how data is STORED. schemas.py = how data TRAVELS.
"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=30, pattern=r"^[A-Za-z0-9_]+$")
    password: str = Field(min_length=8, max_length=100)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class Me(BaseModel):
    username: str
    has_webhook: bool


class Webhook(BaseModel):
    url: str | None = Field(default=None, max_length=300)

    @field_validator("url")
    @classmethod
    def must_be_discord(cls, url: str | None) -> str | None:
        allowed = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")
        if url and not url.startswith(allowed):
            raise ValueError("Paste a Discord webhook URL")
        return url or None


class MonitorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    url: str = Field(max_length=500, pattern=r"^https?://\S+$")
    interval_seconds: int = Field(default=60, ge=60, le=86400)
    is_public: bool = False


class MonitorUpdate(BaseModel):
    """PATCH: send only what you want to change."""
    name: str | None = Field(default=None, min_length=1, max_length=60)
    url: str | None = Field(default=None, max_length=500, pattern=r"^https?://\S+$")
    interval_seconds: int | None = Field(default=None, ge=60, le=86400)
    is_public: bool | None = None
    is_active: bool | None = None


class MonitorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # can be built from a database row

    id: int
    name: str
    url: str
    interval_seconds: int
    is_active: bool
    is_public: bool
    is_up: bool | None
    last_checked_at: datetime | None
    uptime_24h: float | None = None  # percent


class CheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ok: bool
    status_code: int | None
    response_ms: int | None
    error: str | None
    checked_at: datetime


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reason: str
    started_at: datetime
    ended_at: datetime | None


class Stats(BaseModel):
    total_checks: int
    failed_checks: int
    uptime_percent: float | None
    average_ms: int | None
    slowest_ms: int | None


class PublicMonitor(BaseModel):
    """What strangers see on the status page. No URL on purpose."""
    name: str
    is_up: bool | None
    uptime_24h: float | None
