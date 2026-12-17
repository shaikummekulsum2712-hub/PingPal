"""
FILE: tests/conftest.py
WHAT: Shared setup for all tests: a throwaway database and a fake web browser.
WHY:  Tests must never touch your real database or the real internet.
HOW:  pytest loads conftest.py automatically. A @pytest.fixture is a helper that a
      test receives just by naming it as an argument. Env variables are set BEFORE
      importing the app, because settings are read at import time.
"""
import os

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite+aiosqlite:///./test.db")
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-123"
os.environ["CHECKER_ENABLED"] = "false"

import pytest
from httpx import ASGITransport, AsyncClient

from app import auth, main, safety
from app.database import Base, engine


@pytest.fixture(autouse=True)
async def fresh_database():
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    auth._recent.clear()  # forget rate limits from the last test
    yield
    await engine.dispose()


@pytest.fixture
def public_dns(monkeypatch):
    """Pretend every URL is safe, so tests work without internet."""
    async def allow(url: str) -> None:
        return None

    monkeypatch.setattr(main, "ensure_public_url", allow)
    monkeypatch.setattr("app.checker.ensure_public_url", allow)
    return safety


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def headers(client):
    """A logged in user."""
    response = await client.post("/api/auth/signup", json={"username": "umme", "password": "password123"})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
