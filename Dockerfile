# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY sql ./sql

RUN useradd --system --uid 10001 --no-create-home appuser
USER appuser

EXPOSE 8000

# Binds to $PORT on Railway, otherwise API_PORT (default 8000).
CMD ["python", "-m", "app"]
