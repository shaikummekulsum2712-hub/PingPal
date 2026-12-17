"""
FILE: tests/test_api.py
WHAT: Calls the endpoints and checks the answers.
WHY:  After any change, one command tells you if something broke.
HOW:  Every function starting with test_ is a test. Do the action, then "assert"
      what you expect. Test the failures too (401, 404, 409, 422), not only success.
"""
SITE = {"name": "My site", "url": "https://example.com", "is_public": True}


async def test_signup_login_and_errors(client, headers):
    body = {"username": "umme", "password": "password123"}
    assert (await client.post("/api/auth/signup", json=body)).status_code == 409
    assert (await client.post("/api/auth/login", json=body)).status_code == 200
    wrong = await client.post("/api/auth/login", json={**body, "password": "nope-nope"})
    assert wrong.status_code == 401
    assert wrong.json() == {"error": "Wrong username or password"}
    assert (await client.post("/api/auth/signup", json={"username": "a", "password": "1"})).status_code == 422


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
    signup = await client.post("/api/auth/signup", json={"username": "friend", "password": "password123"})
    theirs = {"Authorization": f"Bearer {signup.json()['access_token']}"}
    assert (await client.delete(f"/api/monitors/{monitor_id}", headers=theirs)).status_code == 404


async def test_private_addresses_are_refused(client, headers):
    for url in ("http://localhost", "http://127.0.0.1", "http://169.254.169.254/latest", "http://10.0.0.5"):
        response = await client.post("/api/monitors", json={"name": "x", "url": url}, headers=headers)
        assert response.status_code == 400, url


async def test_status_page_hides_private_monitors_and_urls(client, headers, public_dns):
    await client.post("/api/monitors", json=SITE, headers=headers)
    await client.post("/api/monitors", json={**SITE, "name": "secret", "is_public": False}, headers=headers)
    page = (await client.get("/api/status/umme")).json()
    assert [m["name"] for m in page] == ["My site"]
    assert "url" not in page[0]


async def test_only_discord_webhooks(client, headers):
    response = await client.put("/api/me/webhook", json={"url": "https://evil.com/x"}, headers=headers)
    assert response.status_code == 422
