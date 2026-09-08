#!/bin/sh
set -eu

if [ "${DJANGO_RUN_MIGRATIONS:-true}" = "true" ]; then
	uv run --no-sync python manage.py migrate --noinput
fi

if [ "${DJANGO_CREATE_DEFAULT_ADMIN:-false}" = "true" ]; then
	uv run --no-sync python manage.py ensure_default_admin
fi

if [ "$#" -gt 0 ]; then
	exec "$@"
fi

exec uv run --no-sync gunicorn poolfolio.wsgi:application --bind 0.0.0.0:8000 --workers 2 --timeout 60
