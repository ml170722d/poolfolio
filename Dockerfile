FROM python:3.13.12-slim-trixie

COPY --from=ghcr.io/astral-sh/uv:0.11.6 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

RUN groupadd --system poolfolio && useradd --system --gid poolfolio --home /app poolfolio

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .
RUN chmod +x /app/docker/entrypoint.sh \
    && DJANGO_DEBUG=false DJANGO_SECRET_KEY=build-only-static-key \
    uv run --no-sync python manage.py collectstatic --noinput \
    && chown -R poolfolio:poolfolio /app

USER poolfolio

EXPOSE 8000

ENTRYPOINT ["/app/docker/entrypoint.sh"]
