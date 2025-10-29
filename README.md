# Time Tracker Workstation

A simple Flask application for tracking user labor by job with support for breaks, CSV exports, and an administrator console for deployment configuration.

## Features

- Badge/PIN login from any shared workstation
- Start, switch, and end job segments with automatic closing of the previous segment
- Start and end breaks that pause job tracking (default unpaid but configurable)
- End shift summary with per-job totals and break time
- CSV exports for shift summaries and detailed job/break records
- Admin settings page for updating jobs, organization name, break defaults, and optional SSO connection metadata

## Getting started

1. Create and activate a virtual environment.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Run the development server (defaults to port 9845 when using `python app/app.py`):

   ```bash
   export FLASK_APP=app.app
   flask run --debug --port 9845
   ```

The SQLite database is created automatically on first launch with demo users and jobs. Access the workstation UI at <http://127.0.0.1:9845/>.

## Deployment & configuration

The app reads several environment variables so you can drop it into different infrastructures without code changes:

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Flask session signing secret. Set to a random string in production. |
| `ADMIN_PASSWORD` | Password required to access the admin console (defaults to `track-admin`). |
| `PORT` | Port used when running with `python app/app.py` (defaults to `9845`). |
| `DATABASE_URL` | SQLAlchemy connection string. When unset the app falls back to a bundled SQLite database. |

After logging in as an admin you can update the organization name shown in the workstation header, toggle whether new breaks are paid or unpaid, manage the global list of jobs, and provide metadata for an enterprise SSO integration. SSO values are stored but not enforced until you wire them to your identity provider, allowing deployments to stay simple by default.

## CSV Exports

- **Summary CSV** – one row per completed shift with total work/break hours and per-job columns.
- **Detail CSV** – itemized rows for every job segment and break.

Both downloads are available from the shift summary screen or via `/csv/summary` and `/csv/detail`.
