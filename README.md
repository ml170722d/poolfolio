# Poolfolio

Poolfolio is a locally hosted Django accounting application that answers one question for a pooled
family brokerage account: how much of the account economically belongs to each family member at a
given time?

It does not connect to a broker, place orders, hold assets, or replace broker statements. It records
beneficial ownership inside one real pooled account using an immutable ledger and one unitized
internal Fund for each security.

## Accounting model

The application keeps these concepts separate:

- **Security shares** are actual ETF or stock shares held by the brokerage account.
- **Internal Fund units** are Poolfolio's beneficial-ownership units held by family members.
- **Member cash** belongs directly to a member but remains inside the pooled brokerage system.
- **Fund cash** belongs proportionally to that Fund's internal unit holders.

An internal unit is not a security share and its NAV is not the market price.

### First purchase example

Father allocates EUR 137 to the first Vanguard purchase at EUR 137 per ETF share. A new internal
Fund starts at EUR 1.00 per unit:

| Item | Result |
| --- | ---: |
| Actual ETF shares | 1 |
| Security price | EUR 137.00 |
| Fund NAV | EUR 137.00 |
| Internal units issued to Father | 137 |
| Internal unit NAV | EUR 1.00 |

If the ETF rises to EUR 150.70, the Fund still owns one actual share and Father still owns 137
internal units. The internal unit NAV becomes EUR 150.70 / 137 = EUR 1.10.

### Later contribution example

A Fund worth EUR 15,000 has 10,000 units, so its unit NAV is EUR 1.50. Mother contributes EUR 3,000.
Poolfolio values the Fund immediately before her capital enters and issues 2,000 units at EUR 1.50.
The Fund then has EUR 18,000 of assets and 12,000 units; its unit NAV remains EUR 1.50. Existing
owners receive none of Mother's contribution, and Mother receives none of their earlier gains.

When several members fund one purchase, every allocation uses the same pre-transaction unit NAV.
The purchase form supports manual rows or pro-rata allocation from available member cash.

### NAV formulas

For version 1, settled Fund assets are security market value plus Fund cash:

```text
security market value = actual security shares × latest valid historical price
Fund NAV              = security market value + Fund cash
internal unit NAV     = Fund NAV / internal units outstanding
member Fund value     = member internal units × internal unit NAV
member total value    = member cash + sum(member Fund values)
```

The domain contract reserves receivables and liabilities for a later version. Missing historical
prices stop finalization; today's price is never substituted for an older transaction.

## Ledger behavior

- External deposits increase member cash and contributions, never profit.
- Fund subscriptions move member cash into Fund cash and issue units at pre-subscription NAV.
- Security purchases spend Fund cash and change actual shares, not internal units.
- Security sales produce Fund cash and do not change internal units.
- Fund redemptions burn one member's units and return value to that member's cash.
- External withdrawals reduce member cash and net contributions, not investment performance.
- Retained dividends increase Fund cash and NAV without issuing units.
- Fees and taxes reduce the explicitly selected Fund or member cash balance.
- Stock splits change actual share quantity and price but leave internal units unchanged.
- Switch Investment sells the source, redeems source owners proportionally, subscribes those same
  members into the destination at one NAV, and buys the destination security atomically.
- Corrections append reversals. Finalized ledger events and price snapshots cannot be edited or
  deleted through application code or admin.

All financial operations use `Decimal`, run inside `transaction.atomic()`, and rebuild current
projections from the ledger. PostgreSQL uses native `NUMERIC`; SQLite stores exact fixed-scale text
through a custom Django field to avoid SQLite's 15-significant-digit floating conversion.

See [Accounting domain](docs/ACCOUNTING_DOMAIN.md) and [Architecture](docs/ARCHITECTURE.md).

## Features

- Dashboard with family NAV, cash, market value, profit/loss, member ownership, and Fund detail
- Separate application users and investment members with `ADMIN`, `MEMBER`, and `READ_ONLY` roles
- Member and Fund drill-down pages with historical value, ownership, and unit-NAV charts
- Online security/quote lookup with manual fallback; every update appends a `PriceSnapshot`
- Deposit, withdrawal, purchase, sale, subscription, redemption, dividend, fee, tax, transfer,
  split, and ownership-preserving switch workflows
- Historical reconstruction at arbitrary timestamps
- Current ownership, member statement, Fund ownership, external-flow, ledger, and reconciliation
  reports
- Manual broker reconciliation with tolerance and no automatic adjustment
- CSV exports and atomic manual CSV import
- Ledger projection rebuild and accounting invariant commands
- SQLite development and PostgreSQL production configuration

## Local installation with uv

Prerequisites: `uv` and Python 3.13. The project has no Node.js build.

```bash
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

Open <http://127.0.0.1:8000/> and sign in with the superuser. Local development defaults to SQLite,
`DEBUG=true`, and `db.sqlite3`. The database and `.env` are ignored by Git.

### Database tables

Poolfolio does not use handwritten SQL to set up its tables. Django models define the schema and
versioned Python migrations in `apps/*/migrations/` create or update it when this runs:

```bash
uv run python manage.py migrate
```

PostgreSQL or SQLite provides the database engine; Django creates the application tables, indexes,
foreign keys, constraints, and its `django_migrations` history table. Never run `makemigrations` in
production and never create Poolfolio tables manually. See
[Deployment and database schema management](docs/DEPLOYMENT.md) for local, Compose, managed
PostgreSQL, and multi-replica procedures.

Run the sample data command only against an empty ledger:

```bash
uv run python manage.py load_demo_data
```

## First family portfolio

1. Sign in as the superuser.
2. Open **Members** and add Father, Mother, Brother, and Me.
3. Open **Securities** from the Prices page and enter a ticker, an ISIN, or both. Poolfolio looks up
  the name, EUR exchange listing, type, currency, and current price online.
4. Open **Transactions**, choose **Deposit money**, select Father, and enter the real deposit date.
5. Choose **Buy investment**. Select the security, enter actual shares, and choose the member whose
  cash funded it. The latest tracked price and cent-settled amount are filled automatically and can
  be corrected to the broker's execution details.
6. For the first Fund, Poolfolio starts internal unit NAV at exactly EUR 1.00.
7. For later purchases, supply a historical valuation when no price exists at that timestamp.

Use **Transfer cash into Fund** when capital should enter an existing Fund without an immediate
security purchase. Use **Sell investment** first when a Fund needs cash, then **Redeem Fund units**
to return an owner's value to general member cash. Only after that can **Withdraw money** move cash
outside the family brokerage system.

Dividends default to Fund cash. Reinvest them with a Fund-cash security purchase; that changes
shares but issues no units. Enter gross dividend and withholding tax separately in the dividend
form so both remain visible in the ledger.

The purchase form keeps specialist controls folded under **Advanced options**:

- **Historical valuation price** is normally blank. Use it only for a backdated purchase into an
  existing Fund when the fair value immediately before the new capital entered differs from the
  trade price.
- **Allocate pro-rata** automatically splits funding among all members according to their available
  cash. Leave it off when you know who paid, which is the normal and more auditable choice.
- **Use Fund cash** buys more shares using value already inside the Fund and issues no new units.

Cash amounts and fees are entered and settled to euro cents. Prices accept three decimals and share
quantities accept six decimals in the UI; the ledger retains higher internal precision for unit and
historical calculations.

## Users and roles

Docker creates a temporary administrator when the configured username does not already exist:

```text
Username: admin
Password: admin
```

The first login is restricted to the password-change page. After a valid replacement is saved, the
temporary password no longer works. Container restarts never reset an existing user's password.

An administrator can open **Settings > Application users** and create normal users with these roles:

- `ADMIN`: manage reference data, users, prices, ledger operations, reversals, and reconciliation.
- `MEMBER`: view the family portfolio and their linked investment member.
- `READ_ONLY`: view all accounting data and reports.

Version 1 does not persist proposed transactions from members. Only administrators can finalize
financial events.

## Reports and CSV

The Reports page provides all browser reports and exports for members, transactions, current Fund
ownership, current portfolio, and price history. CSV values use exact decimal text, not display
rounding. CSV is useful for analysis and supplemental archives; it is not a substitute for a full
database backup.

The manual importer format and supported event types are documented in
[Manual CSV import](docs/CSV_IMPORT.md). Imports are all-or-nothing and require unique external
references. Ambiguous multi-owner broker trades must be entered through the purchase or switch UI.

## Accounting maintenance

Rebuild every cached member cash, Fund cash, security position, and unit holding from immutable
events:

```bash
uv run python manage.py rebuild_portfolio
```

Validate ownership totals, NAV totals, non-negative balances, represented cash, and every projection:

```bash
uv run python manage.py check_accounting
```

Run tests and source checks:

```bash
uv run pytest
uv run ruff check poolfolio apps
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
```

## Docker with PostgreSQL

Create local secrets and start the app:

```bash
cp .env.example .env
uv run python -c 'import secrets; print(secrets.token_urlsafe(50))'
# Put that value in DJANGO_SECRET_KEY and replace POSTGRES_PASSWORD in .env.
docker compose up --build -d
```

Open <http://localhost:8000/> and sign in with `admin` / `admin`; Poolfolio immediately requires a
new password. The app container applies migrations and idempotently checks for the default account
on startup.

Compose sets `DJANGO_RUN_MIGRATIONS=true`, which is suitable for its single app container. In a
multi-replica environment, set it to `false` and run one migration release job before starting the
web replicas. Full commands and database-role requirements are in
[Deployment and database schema management](docs/DEPLOYMENT.md).

For a non-test deployment, disable the known bootstrap credential after creating a named
administrator:

```dotenv
DJANGO_CREATE_DEFAULT_ADMIN=false
```

Alternatively, set `DJANGO_DEFAULT_ADMIN_USERNAME` and `DJANGO_DEFAULT_ADMIN_PASSWORD` to unique
temporary values before the first startup. PostgreSQL data lives in the named
`poolfolio_postgres_data` volume and survives container replacement and restarts.

PostgreSQL reads `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` only while initializing an
empty volume. Changing them in `.env` does not reconfigure an existing database. Keep them stable or
deliberately reset the test volume after backing up anything important.

### Fresh Docker runs

Normal `docker compose stop`, `docker compose down`, or `Ctrl+C` preserves PostgreSQL data. To stop
the project and remove its containers, network, database volume, and locally built app image, run:

```bash
docker compose down --volumes --remove-orphans --rmi local
```

The next `docker compose up --build` starts with an empty database and recreates the temporary
`admin` / `admin` login. This is destructive: all members, prices, transactions, and users are
deleted.

For a test session that always performs that cleanup when it exits, use the wrapper instead of
`docker compose up`:

```bash
sh docker/run-fresh.sh
```

Press `Ctrl+C` when finished. The wrapper's exit trap runs the cleanup command even when Compose is
interrupted. It does not remove global Docker build cache or unrelated projects.

For an HTTPS production deployment, place the app behind a trusted TLS reverse proxy and set:

```dotenv
DJANGO_ALLOWED_HOSTS=portfolio.example.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://portfolio.example.com
DJANGO_SECURE_COOKIES=true
DJANGO_SECURE_SSL_REDIRECT=true
DJANGO_SECURE_HSTS_SECONDS=31536000
```

Do not enable HSTS until HTTPS is proven on the final host. Review [Security notes](SECURITY.md).

## Backups

### PostgreSQL

Create a compressed database backup without stopping the application:

```bash
mkdir -p backups
docker compose exec -T db pg_dump -U poolfolio -d poolfolio -Fc > backups/poolfolio-$(date +%F).dump
```

Test restoration into a separate database or environment regularly. A destructive restore should be
performed only after stopping the app and preserving the current database:

```bash
docker compose stop app
cat backups/poolfolio-YYYY-MM-DD.dump | docker compose exec -T db pg_restore \
  -U poolfolio -d poolfolio --clean --if-exists
docker compose start app
```

Adjust database names/users if `.env` differs. Also back up `.env` securely and separately; never
commit it.

### SQLite

Stop `runserver`, then use SQLite's online backup command:

```bash
mkdir -p backups
sqlite3 db.sqlite3 ".backup 'backups/poolfolio-$(date +%F).sqlite3'"
```

Keep multiple dated, encrypted, off-machine copies for long-term family records.

## Limitations

- Version 1 supports EUR as the accounting and security currency.
- Security metadata and current quotes use no-key OpenFIGI and Yahoo Finance endpoints. Availability
  and delay are controlled by those services; verify execution prices against the broker. Manual and
  CSV price entry remain available, and no brokerage credentials are stored.
- Interactive Brokers Flex import is an interface placeholder, not an implemented integration.
- Settled Fund cash is modeled; explicit receivable/liability subledgers are reserved for later.
- A Fund-level fee needs available Fund cash. Sell assets or fund the sleeve before posting it.
- XIRR is not included. Profit/loss is current value plus external withdrawals minus deposits.
- Tax reports are accounting summaries, not jurisdiction-specific tax advice.
- The browser UI loads Bootstrap, Chart.js, fonts, and icons from public CDNs.

Poolfolio favors mathematical correctness, an inspectable audit trail, reproducible replay, and
explicit allocations over inferred convenience.
