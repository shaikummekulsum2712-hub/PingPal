<!--
FILE: README.md
WHAT: The front page of the project.
WHY:  Someone else (or a recruiter) should understand and run it without asking you.
HOW:  Say what it does, how to run, test, deploy and call it.
-->
# PingPal

An uptime monitor. Add your website or API, PingPal checks it on a schedule, keeps the history,
sends a Discord alert when it goes down or comes back, and gives you a public status page.

**Stack:** FastAPI, PostgreSQL, SQLAlchemy (async), httpx, JWT, Docker, uv, pytest.

## How it works
    every 10s: find due monitors -> visit them all at once -> save checks
               2 failures in a row -> open incident + alert
               first success after -> close incident + alert

## Run it
Option A, everything in Docker (needs Docker Desktop):

    docker compose up --build

Option B, Python on your machine, database in Docker:

    pip install uv
    docker compose up -d db
    uv sync
    uv run uvicorn app.main:app --reload

No Docker at all? Put your Supabase string in `.env` and run the last two commands.

Open http://localhost:8000 (website) or http://localhost:8000/docs (try the API).

## Test
    uv run pytest
    uv run ruff check .
    uv run mypy app

## Deploy (Render + Supabase)
1. Supabase: **Connect** > copy the **Session pooler** string (`postgresql://...`).
2. Push this folder to a new GitHub repo. Check `.env` is NOT in it.
3. Render: **New > Web Service** > your repo > Language **Docker** > plan **Free**.
4. Environment variables: `DATABASE_URL` (from step 1) and `SECRET_KEY` (a long random string).
5. Health check path: `/health`. Deploy.
6. A free server sleeps when unused, and then nothing gets checked. Add a monitor on
   uptimerobot.com that opens `https://YOUR-APP.onrender.com/health` every 10 minutes.

## API
| Method | Path | What it does |
|---|---|---|
| POST | /api/auth/signup, /api/auth/login | get a token |
| GET | /api/me | who am I |
| PUT | /api/me/webhook | set the Discord webhook |
| POST | /api/me/webhook/test | send a test alert |
| GET, POST | /api/monitors | list, add |
| PATCH, DELETE | /api/monitors/{id} | change, remove |
| POST | /api/monitors/{id}/check | check right now |
| GET | /api/monitors/{id}/checks, /stats, /incidents | history |
| GET | /api/status/{username} | public status page |

    curl -X POST http://localhost:8000/api/auth/signup \
         -H "Content-Type: application/json" \
         -d '{"username":"umme","password":"password123"}'

    curl http://localhost:8000/api/monitors -H "Authorization: Bearer YOUR_TOKEN"

## Read the code in this order
`config.py` > `database.py` > `models.py` > `schemas.py` > `auth.py` > `main.py` >
`checker.py` > `safety.py` > `stats.py` > `tests/`

## Limits
- Run one copy only: the checker and rate limits live in memory.
- The safety check looks up the address before visiting. A hostile DNS server could answer
  differently the second time (DNS rebinding).
- No password reset.
