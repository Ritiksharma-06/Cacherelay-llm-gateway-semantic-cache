FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.lock .
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.lock \
    && python -m pip check
COPY alembic.ini .
COPY migrations/ migrations/
COPY app/ app/
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--limit-concurrency", "128", "--timeout-graceful-shutdown", "10"]
