"""
FILE: tests/test_api.py
WHAT: Calls the endpoints and checks the answers.
WHY:  After any change, one command tells you if something broke.
HOW:  Every function starting with test_ is a test. Do the action, then "assert"
      what you expect. Test the failures too (401, 404, 409, 422), not only success.
"""
SITE = {"name": "My site", "url": "https://example.com", "is_public": True}


async def test_first_visit_makes_a_profile(client, headers):
    first = (await client.get("/api/me", headers=headers)).json()
    again = (await client.get("/api/me", headers=headers)).json()
    assert first == again  # one profile, not a new one each time
    assert first["status_slug"] and not first["has_webhook"]


async def test_config_is_public(client):
    assert (await client.get("/api/config")).json()["supabase_url"] == "https://test.supabase.co"


async def test_needs_login(client):
    assert (await client.get("/api/monitors")).status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert (await client.get("/api/monitors", headers=bad)).status_code == 401


async def test_monitor_crud(client, headers, public_dns):
    created = await client.post("/api/monitors", json=SITE, headers=headers)
    assert created.status_code == 201
    monitor_id = created.json()["id"]

    changed = await client.patch(f"/api/monitors/{monitor_id}", json={"name": "New"}, headers=headers)
    assert changed.json()["name"] == "New"
    assert changed.json()["url"] == SITE["url"]  # PATCH leaves the rest alone

    assert len((await client.get("/api/monitors", headers=headers)).json()) == 1
    assert (await client.delete(f"/api/monitors/{monitor_id}", headers=headers)).status_code == 204
    assert (await client.get(f"/api/monitors/{monitor_id}/stats", headers=headers)).status_code == 404


async def test_other_people_cannot_touch_my_monitor(client, headers, public_dns):
    monitor_id = (await client.post("/api/monitors", json=SITE, headers=headers)).json()["id"]
    theirs = {"Authorization": "Bearer token-friend"}
    assert (await client.delete(f"/api/monitors/{monitor_id}", headers=theirs)).status_code == 404


async def test_private_addresses_are_refused(client, headers):
    for url in ("http://localhost", "http://127.0.0.1", "http://169.254.169.254/latest", "http://10.0.0.5"):
        response = await client.post("/api/monitors", json={"name": "x", "url": url}, headers=headers)
        assert response.status_code == 400, url


async def test_status_page_hides_private_monitors_and_urls(client, headers, public_dns):
    await client.post("/api/monitors", json=SITE, headers=headers)
    await client.post("/api/monitors", json={**SITE, "name": "secret", "is_public": False}, headers=headers)
    slug = (await client.get("/api/me", headers=headers)).json()["status_slug"]
    page = (await client.get(f"/api/status/{slug}")).json()
    assert [m["name"] for m in page] == ["My site"]
    assert "url" not in page[0]


async def test_only_discord_webhooks(client, headers):
    response = await client.put("/api/me/webhook", json={"url": "https://evil.com/x"}, headers=headers)
    assert response.status_code == 422