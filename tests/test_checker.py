"""
FILE: tests/test_checker.py
WHAT: Tests the checking logic with a fake website.
WHY:  "Site goes down, alert once, site comes back" is the main feature. We can't
      wait for a real site to crash, so we fake its answers.
HOW:  httpx.MockTransport answers requests with whatever you choose, and
      monkeypatch swaps a real function for a fake one during the test.
"""
import asyncio

import httpx
from sqlalchemy import select

from app import checker
from app.database import SessionLocal
from app.models import Incident, Monitor

SITE = {"name": "My site", "url": "https://example.com"}


def fake_client(status: int) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(status)))


async def test_down_then_up(client, headers, public_dns, monkeypatch):
    alerts: list[str] = []

    async def fake_discord(webhook: str, message: str) -> bool:
        alerts.append(message)
        return True

    monkeypatch.setattr(checker, "send_discord", fake_discord)
    await client.put("/api/me/webhook", json={"url": "https://discord.com/api/webhooks/1/abc"}, headers=headers)
    monitor_id = (await client.post("/api/monitors", json=SITE, headers=headers)).json()["id"]

    async def check(status: int):
        monkeypatch.setattr(checker, "new_client", lambda: fake_client(status))
        from app import auth
        auth._recent.clear()  # skip the 10 second limit
        return await client.post(f"/api/monitors/{monitor_id}/check", headers=headers)

    assert (await check(500)).json()["error"] == "HTTP 500"
    assert alerts == []  # one failure is not an outage yet
    await check(500)
    await check(500)
    assert len(alerts) == 1 and "down" in alerts[0]  # alerted once, not three times
    await check(200)
    assert len(alerts) == 2 and "back up" in alerts[1]

    stats = (await client.get(f"/api/monitors/{monitor_id}/stats", headers=headers)).json()
    assert (stats["total_checks"], stats["failed_checks"], stats["uptime_percent"]) == (4, 3, 25.0)
    incidents = (await client.get(f"/api/monitors/{monitor_id}/incidents", headers=headers)).json()
    assert len(incidents) == 1 and incidents[0]["ended_at"]


async def test_redirect_to_private_address_is_blocked():
    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://127.0.0.1/"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(redirect)) as client:
        # 93.184.216.34 is a public IP, so no DNS lookup is needed
        result = await checker.probe(client, "http://93.184.216.34/")
    assert not result.ok
    assert "Private" in result.error


async def test_two_checks_at_once_open_only_one_incident(client, headers, public_dns, monkeypatch):
    """"Check now" can run while the background checker is checking the same monitor."""
    monkeypatch.setattr(checker, "new_client", lambda: fake_client(500))
    monitor_id = (await client.post("/api/monitors", json=SITE, headers=headers)).json()["id"]

    async def one_check():
        async with SessionLocal() as db:
            monitor = await db.get(Monitor, monitor_id)
            await checker.check_monitors(db, [monitor])

    await one_check()  # first failure
    await asyncio.gather(one_check(), one_check())

    async with SessionLocal() as db:
        assert len((await db.scalars(select(Incident))).all()) == 1
        assert (await db.get(Monitor, monitor_id)).fail_count == 3
