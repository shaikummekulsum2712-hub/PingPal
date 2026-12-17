# FILE: Dockerfile
# WHAT: The recipe for building the app into an image.
# WHY:  The server runs exactly what you ran: same Python, same libraries.
# HOW:  FROM a base image, COPY files, RUN install commands, CMD says how to start.
#       Libraries are installed before the code is copied, so Docker reuses that
#       slow step when only your code changed.

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never

RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY app app
COPY frontend frontend

# Don't run as the all-powerful root user
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000
# Hosts like Render tell us the port through $PORT
CMD .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips="*"
