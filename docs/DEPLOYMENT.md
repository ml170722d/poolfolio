# Deployment and database schema management

## Who creates the tables?

Django creates and updates Poolfolio's database tables. The schema is defined in Django models and
versioned Python migration files under `apps/*/migrations/`.

The responsibilities are split as follows:

| Component | Responsibility |
| --- | --- |
| PostgreSQL or SQLite | Provides the database engine and durable storage |
| Infrastructure or database administrator | Creates the PostgreSQL server, database, login role, and credentials |
| Django `manage.py migrate` | Creates and alters application tables, indexes, foreign keys, and constraints |
| Django `django_migrations` table | Records exactly which migrations have run in that database |
| Poolfolio services | Insert immutable ledger facts and rebuildable projections after the schema exists |

Do not manually create Poolfolio tables. Do not run `makemigrations` in staging or production.
Migration files are source code: generate and review them during development, commit them, and run
the committed migrations once in each environment.

Useful inspection commands:

```bash
uv run python manage.py showmigrations
uv run python manage.py showmigrations --plan
uv run python manage.py migrate --plan
uv run python manage.py sqlmigrate accounts 0002
```

An `[X]` in `showmigrations` means that migration is recorded as applied in the current database.

## Local SQLite

Without `DATABASE_URL`, Poolfolio uses `db.sqlite3` in the project root.

```bash
uv sync --frozen
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

Apply `migrate` whenever you pull code containing new migration files. SQLite creates the database
file and Django creates its tables. Back up `db.sqlite3` before schema upgrades involving real data.

## Docker Compose PostgreSQL

The PostgreSQL image initializes an empty `postgres_data` volume from these variables:

```dotenv
POSTGRES_DB=poolfolio
POSTGRES_USER=poolfolio
POSTGRES_PASSWORD=replace-with-a-strong-database-password
```

The app then starts in this order:

1. Compose waits for PostgreSQL's health check.
2. `docker/entrypoint.sh` runs `python manage.py migrate --noinput` when
   `DJANGO_RUN_MIGRATIONS=true`.
3. It creates the optional temporary administrator when `DJANGO_CREATE_DEFAULT_ADMIN=true`.
4. It starts Gunicorn.

This automatic migration mode is appropriate for the single app container in the included Compose
file.

Important: PostgreSQL reads `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` only when the
data directory is empty. Editing `.env` later does not rename the existing role, database, or
password. Keep those values stable for a persistent volume. To deliberately discard a test database
and initialize it from the new values, use:

```bash
docker compose down --volumes --remove-orphans --rmi local
docker compose up --build
```

That command permanently deletes all Poolfolio data in the Compose database volume.

Inspect migrations inside Docker with:

```bash
docker compose exec app uv run --no-sync python manage.py showmigrations
docker compose exec app uv run --no-sync python manage.py migrate --plan
```

## Staging or production PostgreSQL

For a managed PostgreSQL service, create an empty database and a role that can connect and own or
alter Poolfolio's schema. Set a URL such as:

```dotenv
DATABASE_URL=postgresql://poolfolio:strong-password@db.example.net:5432/poolfolio
```

The simple deployment model uses the same role for migrations and application traffic. It does not
need PostgreSQL superuser privileges, but it must own the Poolfolio tables so future migrations can
alter them. A separate migration owner and runtime role is possible, but its grants and ownership
transfers must be managed by the platform team.

Before each release:

1. Back up the database and verify the backup file is non-empty.
2. Deploy the exact image or source revision whose migration files were tested.
3. Review pending work with `python manage.py migrate --plan`.
4. Run `python manage.py migrate --noinput` exactly once.
5. Start or roll out the application processes.
6. Run `python manage.py check` and `python manage.py check_accounting`.

For a VM or process deployment:

```bash
uv sync --frozen --no-dev
uv run python manage.py migrate --noinput
uv run python manage.py check
uv run gunicorn poolfolio.wsgi:application --bind 0.0.0.0:8000
```

## Multiple app replicas

Do not let every replica race to migrate the same database. Set this on web replicas:

```dotenv
DJANGO_RUN_MIGRATIONS=false
DJANGO_CREATE_DEFAULT_ADMIN=false
```

Run one migration release job before rolling out the replicas. With the included Compose image:

```bash
docker compose run --rm \
  -e DJANGO_RUN_MIGRATIONS=false \
  -e DJANGO_CREATE_DEFAULT_ADMIN=false \
  app uv run --no-sync python manage.py migrate --noinput
```

The Docker entrypoint accepts an explicit command, so the same image can be used for a Kubernetes
Job, an ECS task, a platform release command, or a CI/CD migration step. Web containers then start
with automatic migrations disabled.

## Developing schema changes

When a model change is intentional:

```bash
uv run python manage.py makemigrations
uv run python manage.py migrate
uv run python manage.py makemigrations --check --dry-run
uv run pytest
```

Review the generated migration before committing it. Data migrations should be deterministic and
should not call live market-data services. Never edit a migration that has already run in a shared
environment; create a new migration instead.

## Upgrades, rollback, and projections

- Back up before applying a release with schema changes.
- Roll application code and schema forward together whenever possible.
- Do not blindly migrate backward: some migrations or data transformations are irreversible.
- Test rollback against a restored backup before relying on it in production.
- The immutable ledger is authoritative. Run `rebuild_portfolio` after a release only when release
  notes call for it or `check_accounting` reports a projection mismatch.

```bash
uv run python manage.py rebuild_portfolio
uv run python manage.py check_accounting
```

`rebuild_portfolio` deletes and recreates only derived balance/holding projections. It does not
delete ledger events, prices, members, Funds, users, or reconciliation history.

## Environment checklist

| Setting | Development | Single-container Compose | Multi-replica production |
| --- | --- | --- | --- |
| `DATABASE_URL` | Omit for SQLite | Constructed by Compose | Required; point to managed PostgreSQL |
| `DJANGO_DEBUG` | `true` | `false` | `false` |
| `DJANGO_RUN_MIGRATIONS` | Run manually | `true` | `false`; use one release job |
| `DJANGO_CREATE_DEFAULT_ADMIN` | Usually omitted | `true` for initial testing | `false` |
| `DJANGO_SECRET_KEY` | Development value allowed | Strong unique value | Secret manager value |
| Secure cookies / HTTPS | Usually off | Off only for localhost | On behind TLS |
