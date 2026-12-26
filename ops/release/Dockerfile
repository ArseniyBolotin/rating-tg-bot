FROM python:3.12-slim-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends gcc git libpq-dev libc6-dev ca-certificates
WORKDIR /build
COPY requirements.txt .
RUN python -m venv /venv && /venv/bin/python -m pip install --no-cache-dir -r requirements.txt && /venv/bin/python -m pip check

FROM python:3.12-slim-bookworm AS base
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 ca-certificates && rm -rf /var/lib/apt/lists/*
ENV PATH="/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app OPENBLAS_NUM_THREADS=1
COPY --from=build /venv /venv
WORKDIR /app
COPY src src/
COPY migrations migrations/
USER 11001:11001

COPY ops/release/run_bot.py ops/release/healthcheck.py ./
CMD ["python", "run_bot.py"]
