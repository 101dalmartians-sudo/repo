# Aspire Academy Portal

Aspire Academy Portal is a Django-based school portal scaffold with user registration, admin approval, student and teacher dashboards, assignment uploads, grade tracking, notifications, and calendar support.

## Features

- Student, teacher, and admin user signup workflows
- Admin approval workflow with a 10-admin limit (first five admins are auto-approved)
- Student and teacher dashboards
- Private, permission-gated leadership resources for approved portal administrators
- Assignment upload notifications
- Grade entry and Cambridge letter grade calculation
- Basic Celery/Redis-ready configuration
- GitHub Actions CI for migration and test verification

## Local setup

Before running migrations, verify that `DATABASE_URL` and `DATABASE_NAME` point
only to your isolated local database. The ordinary `migrate` command has no
staging or production target guard.

Windows PowerShell:

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Unix / macOS:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

## Environment

Copy `.env.example` to `.env` and update values for your environment.
Django reads these values from process environment variables; it does not load
`.env` automatically. If `DATABASE_URL` is set, it must be a valid supported
database URL; invalid configuration stops startup instead of falling back to
SQLite.

Example variables:

```env
DJANGO_SECRET_KEY=replace-me
DJANGO_DEBUG=True
DJANGO_EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
DEFAULT_FROM_EMAIL=noreply@aspireacademy.local
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/0
CELERY_TASK_ALWAYS_EAGER=True
```

## Testing

Run Django tests locally:

```bash
python manage.py test
```

## Leadership Resources access

Run `python manage.py migrate` to create the leadership resource table. Users
with approved `AdminProfile` records can view resources in the portal and
publish documents and messages. Editing and deletion are available only in
Django Admin. Uploaded documents are limited to valid PDF and DOCX files of at
most 10 MB and are served only through the authenticated document view; public
media serving blocks the leadership document storage directory. Replaced or
deleted document files are removed after the database change commits, unless
another leadership resource still references the same stored file.
Approved Directors have read-only access to resources individually classified
as non-financial and reviewed by an approved Administrator in Django Admin.
Unreviewed, archived, Finance-category and changed resources remain unavailable.
Reviews store the reviewer, time and a content digest; normal changes invalidate
the review and the digest is checked when listing or opening a resource.
Administrators must review the entire content before release: classification
cannot prove that a document contains no financial information. Existing
resources are not automatically released.
The Director reports workspace shows published student identifiers and teacher
commentary, but not grades, attendance or approval notes. The teacher workspace
shows approved teachers' names, departments and contact details; authoritative
class allocations are not currently available. Calendar access remains limited
to school-wide events.
Assignment attachments are also served through their authorized view rather
than the public media URL. Production storage and proxy rules must enforce the
same restrictions.

## GitHub Actions

The CI workflow is defined in `.github/workflows/django.yml`. It installs dependencies, runs migrations, and executes the Django test suite on push and pull request events.

## Docker

A basic Docker setup is included for local containerized testing.

Build and start the app:

```bash
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose up --build
```

The development web service listens on `http://localhost:8000`. Startup does
not run migrations; its Compose configuration uses the local SQLite database
and ignores a host `DATABASE_URL`.

### Isolated staging migrations

The separate `docker-compose.staging.yml` requires a staging-only secret,
database URL, approved database host, explicit port and database name, and
staging hosts and CSRF origins. Supply `STAGING_DJANGO_SECRET_KEY`,
`STAGING_DATABASE_URL`, `STAGING_DB_EXPECTED_HOST`,
`STAGING_DB_EXPECTED_PORT`, `STAGING_DB_EXPECTED_NAME`,
`STAGING_ALLOWED_HOSTS`, and `STAGING_CSRF_TRUSTED_ORIGINS` through an
authorized secret/configuration mechanism without printing their values.
The database URL must include the approved host, port and name.

Before any migration, independently verify the staging database, credentials,
network restrictions, recovery point and media volume. Use a distinct
PostgreSQL instance and credentials that cannot access production. Once
approved, execute the explicit staging-only command:

```bash
docker compose -p aspire-staging -f docker-compose.staging.yml run --build --rm --no-deps web python manage.py migrate_staging
docker compose -p aspire-staging -f docker-compose.staging.yml up --build
```

The command refuses non-PostgreSQL databases, an unset staging marker, missing
or mismatched expected host/port/name, and connection options that can alter
the target. This is a mistake-prevention check, not proof of isolation: if the
expected values themselves identify production, it cannot distinguish that
mistake. Database permissions, network isolation and independent target
verification remain mandatory. Avoid printing `docker compose config` with
real credentials. The staging entrypoint collects static files; it does not
run migrations.

### Production migrations

The checked-in Render production blueprint still declares an automatic
pre-deploy migration; it was not changed. Before any separately approved
production deployment, coordinate with the service owner to disable or review
that automation, verify the production target and restorable backup, and
schedule a controlled migration. Run `python manage.py migrate --noinput` only
in the verified production service after explicit approval; do not copy
production credentials into staging or log connection strings.

## Celery and email

Development email is sent to the console by default. To start Celery with Redis:

```bash
docker compose up -d redis
docker compose run web celery -A aspireacademy worker --loglevel=info
```

If Redis is unavailable, use eager task execution in `.env`:

```env
CELERY_TASK_ALWAYS_EAGER=True
```

## Project structure

- `aspireacademy/` — Django project settings and URL configuration
- `apps/accounts/` — authentication, signup, admin approval
- `apps/students/` — student profile and dashboard
- `apps/teachers/` — teacher profile and dashboard
- `apps/assignments/` — assignment upload and notifications
- `apps/grades/` — grade models and calculation logic
- `apps/notifications/` — notification model and tests
- `templates/` — Tailwind-based frontend templates
