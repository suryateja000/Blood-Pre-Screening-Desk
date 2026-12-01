# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

ARG UID=10001
RUN adduser \
    --disabled-password \
    --gecos "" \
    --home "/home/appuser" \
    --shell "/sbin/nologin" \
    --uid "${UID}" \
    appuser

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

USER appuser
WORKDIR /home/appuser

COPY --chown=appuser:appuser requirements.txt .
RUN python -m pip install --user --no-cache-dir -r requirements.txt

COPY --chown=appuser:appuser . .

CMD ["python", "agent.py", "start"]
