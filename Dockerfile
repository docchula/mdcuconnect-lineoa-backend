FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# === Build wheels (mysqlclient needs compilers) ===
FROM base AS builder
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential default-libmysqlclient-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip wheel --wheel-dir /wheels -r requirements.txt

# === Runner (no compilers, smaller image) ===
FROM base AS runner
RUN apt-get update && apt-get install -y --no-install-recommends libmariadb3 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-index /wheels/* && rm -rf /wheels

RUN addgroup --system --gid 1001 app && \
    adduser --system --uid 1001 --ingroup app app

WORKDIR /app
COPY --chown=app:app . .

# Collect static files for Django admin (served by whitenoise)
RUN SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput

USER app

EXPOSE 8000

# Run migrations, then start the web server
CMD ["sh", "-c", "python manage.py migrate --noinput && gunicorn website.wsgi:application --bind 0.0.0.0:8000 --workers 3 --access-logfile -"]
