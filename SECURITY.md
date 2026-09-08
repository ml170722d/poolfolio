# Security notes

- Poolfolio stores accounting records, not brokerage credentials. Do not add brokerage passwords.
- Keep `.env` outside version control and use independent high-entropy Django and PostgreSQL secrets.
- Put production deployments behind TLS, set secure cookies and SSL redirect, and configure HSTS
  only after HTTPS works on every host.
- Restrict host and CSRF origin settings to the real deployment names.
- Create named users; do not share an administrator login. Deactivate users instead of deleting
  audit actors referenced by financial records.
- Docker's `admin` / `admin` bootstrap is for initial testing only and is forced through a password
  change. Set `DJANGO_CREATE_DEFAULT_ADMIN=false` after provisioning a named administrator.
- Back up the database before upgrades and periodically test restoration.
- Run schema migrations from one trusted release job in multi-replica environments. Review pending
  migrations and back up the database before applying them.
- Future broker integrations should use read-only reporting credentials with the narrowest scope.

Run Django's deployment checks with production-like variables:

```bash
DJANGO_DEBUG=false \
DJANGO_SECRET_KEY="$(uv run python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
DJANGO_ALLOWED_HOSTS=portfolio.example.com \
DJANGO_SECURE_COOKIES=true \
DJANGO_SECURE_SSL_REDIRECT=true \
DJANGO_SECURE_HSTS_SECONDS=31536000 \
uv run python manage.py check --deploy
```
