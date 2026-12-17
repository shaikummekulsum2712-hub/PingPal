"""
FILE: app/config.py
WHAT: All the settings of the app, read from environment variables or the .env file.
WHY:  Passwords and keys must not be written in code, and your laptop and the server
      need different values. The code stays the same, only .env changes.
HOW:  Make a class from pydantic-settings' BaseSettings. Every attribute is one
      setting with a type and a default. Pydantic fills it from the environment.
"""
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    supabase_url: str                # like https://abcd.supabase.co
    supabase_publishable_key: str    # safe to show in the browser
    log_level: str = "INFO"
    checker_enabled: bool = True  # tests switch the background checker off
    check_timeout_seconds: float = 10

    @field_validator("database_url")
    @classmethod
    def use_async_driver(cls, url: str) -> str:
        """Supabase/Render give postgresql://, but async SQLAlchemy needs +asyncpg."""
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return url.replace(prefix, "postgresql+asyncpg://", 1)
        return url

    @field_validator("supabase_url")
    @classmethod
    def no_trailing_slash(cls, url: str) -> str:
        return url.rstrip("/")


settings = Settings()  # type: ignore[call-arg]  # values come from the environment