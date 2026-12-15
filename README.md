# Employee Management System – Backend

FastAPI modular-monolith backend based on `EMS_Technical_Design.docx` (Version 1.0). It uses PostgreSQL, SQLAlchemy async, Pydantic v2, JWT sessions, and Google OIDC.

Entity identifiers are auto-incrementing integers. Department, leave-type, employee, role, and permission records do not use separate code columns; role and permission names are their stable keys.

## Implemented API groups

- **Authentication:** password login, refresh rotation, logout, current profile, Google OIDC authorize/callback, identity linking.
- **Employees:** create / list (with filters) / detail / update / status change; designation is stored directly on the employee record; per-employee attendance view (admin/manager).
- **Organization:**
  - Departments — full CRUD (POST, GET list, GET detail, PUT, DELETE soft)
  - Organization — read-only single-organization profile (GET /organization); the default organization is seeded at startup
  - Reporting manager — GET current + PUT assign
- **Attendance:** clock-in/out with GPS validation and idempotency; today/history/team; regularization submission and Manager → Admin decisions.
- **Leave:** full-day/hourly requests; manager approval; pre-start cancellation/reversal; balances; opening balances; ledger.
- **Admin:**
  - Leave types — full CRUD + soft-delete
  - Leave policies — full CRUD + soft-delete
  - Holiday calendars — POST, GET list, PUT
  - Holidays — full CRUD + soft-delete; filterable by calendar
  - Roles — GET list
  - Users — GET list (filtered), GET detail, PATCH status, POST reset-password
  - Role assignment — POST assign and DELETE revoke by role name
  - Leave balances (admin-wide, paginated, filterable)
  - Leave transactions (admin-wide, paginated, filterable)
- **Reports:**
  - Daily/monthly attendance aggregates
  - Per-employee attendance report with date-range summary
  - Leave summary (org-wide by status)
  - Per-employee leave history with current balances
  - Pending approvals (filterable by module)
  - Audit log search (filterable by action, entity type, actor)

## Important implementation boundaries

The TDD leaves several policy decisions open. This baseline makes them explicit rather than pretending they were specified:

1. Full-day leave currently treats Saturday and Sunday as weekends. Replace this with an organization-configured weekend calendar before production.
2. Hourly leave currently uses 09:00–18:00 as the initial working window. Configure actual working hours and break rules before production.
3. Leave accrual has a policy schema and transaction ledger but no production scheduler/worker command yet. Accrual eligibility, posting dates, joiner/exit proration, caps and carry-forward require signed-off rules.
4. Google login supports server-side authorization-code flow. A mobile client must use Authorization Code + PKCE and must not embed the client secret; a dedicated mobile PKCE exchange endpoint is required before shipping native mobile SSO.
5. Google callback returns tokens in a frontend redirect query for a simple integration demonstration. Production web deployments should use Secure, HttpOnly, SameSite cookies or a one-time exchange code, never tokens in URLs.
6. Notifications/outbox tables are present, but provider delivery worker and retry scheduler are not enabled. Configure SMTP/provider and worker operations before relying on notifications.
7. Document management, onboarding, payroll and appraisal are future modules in the TDD and are intentionally not active API modules.
8. Configure GPS retention, rate limiting, password reset, secret manager, HTTPS, backups, monitoring and restore tests at deployment level.

## Setup

Requirements:

- Python 3.12
- PostgreSQL 14 or later
- Docker only if you want to run PostgreSQL through Docker Compose

The virtual environment and installed Python packages are intentionally not stored in source control.

### Windows PowerShell setup

Open PowerShell in the project directory:

```powershell
cd D:\NithinKumar\Employee_Management\ems_backend
```

````

Create a new virtual environment:

```powershell
python -m venv .venv
````

Activate it:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Your prompt should begin with `(.venv)`. Upgrade packaging tools and install the project dependencies:

```powershell
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
```

Create the local environment file:

Verify that Uvicorn and Python come from the virtual environment:

```powershell
python -c "import sys, uvicorn; print(sys.executable); print(uvicorn.__version__)"
python -m uvicorn app.main:app --reload --port 8787
```

Using `python -m uvicorn` avoids the separate `uvicorn` command being unavailable on `PATH`.

### macOS/Linux setup

```bash
python3.15 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
cp .env.example .env
python -m uvicorn app.main:app --reload --port 8787
```

### PostgreSQL setup

Option 1: start the included PostgreSQL container:

```powershell
docker compose up -d db
```

The compose database is available on `localhost:5432` with:

Option 2: create PostgreSQL databases manually. Use a database and user matching `DATABASE_URL`.

On the first application startup, SQLAlchemy creates missing tables from [app/models/entities.py](D:\NithinKumar\Employee_Management\ems_backend\app\models\entities.py) and seeds:

- `EMPLOYEE`, `MANAGER`, and `ADMIN` roles
- Permissions and role-permission mappings
- A default organization
- A default holiday calendar
- The configured bootstrap administrator

This startup seeding is idempotent. `create_all()` creates missing tables but does not alter existing tables. Deployment with an existing database is not a schema migration; design a reviewed SQL or application migration strategy before changing deployed table definitions. The UUID-to-integer and removed-column changes in this version require a data migration or recreation of a disposable development database before startup.

If the configured bootstrap administrator already exists, startup does not overwrite its password. To explicitly reset that account to `BOOTSTRAP_ADMIN_PASSWORD` from `.env`, run:

```powershell
python -m app.db.seed --reset-bootstrap-admin-password
```

Open `http://127.0.0.1:8787/docs` and use `http://127.0.0.1:8787/health` for the health check.

### Tests

With `.venv` activated:

```powershell
python -m pytest -q
```

### Deactivate or recreate the environment

Deactivate:

```powershell
deactivate
```

Remove and recreate a broken environment:

```powershell
Remove-Item -Recurse -Force .venv
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
```

## Google OAuth setup

Create an OAuth 2.0 Web application client in Google Cloud Console. Add the exact `GOOGLE_REDIRECT_URI` as an authorized redirect URI. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_ALLOWED_DOMAINS`. Create the EMS user first, then link their verified Google identity while authenticated using `POST /api/v1/auth/link-identity`. This avoids automatic email-only account matching, as required by the TDD.

## API notes

- Base path: `/api/v1`.
- All protected endpoints require `Authorization: Bearer <access_token>`.
- Refresh tokens are persisted by JTI and rotated/revoked on use.
- IDs are UUIDs. Dates use ISO-8601.
- Admin endpoints use the `ADMIN` role; manager approvals use `MANAGER` and effective reporting relationships.
- The seed script creates `EMPLOYEE`, `MANAGER`, and `ADMIN` roles and a default holiday calendar.

## Production checklist

- Test SQLAlchemy schema creation against a staging database.
- Replace baseline weekend/working-hours assumptions with approved organization settings.
- Implement accrual worker with distributed job lock and unique `(employee, leave type, period)` key.
- Add rate limiting, lockout, password reset, email provider, outbox worker, request correlation IDs and structured logs.
- Use HTTPS, secure web cookies/one-time SSO handoff, mobile PKCE and secure device storage.
- Add integration/concurrency/security tests against PostgreSQL; do not rely only on SQLite/unit tests.
- Define GPS retention/privacy notice, backup RPO/RTO, restore test, monitoring and deployment hardening.

### Scheduled accrual

The retry-safe posting service is available as `python -m scripts.run_accrual`. Schedule it after the monthly/yearly period closes using the host scheduler. The unique accrual period key prevents duplicate postings. This baseline applies the configured amount to active employees and enforces `max_balance`; joiner/exit proration and carry-forward remain open policy decisions from the TDD and are not inferred.
