# TrendScout

TrendScout helps evaluate trend signals for the US market and explore explainable evidence. The repository currently contains two distinct local runtimes; neither should be read as approval of a permanent production architecture.

## Local workspace runtime

Use Python 3.12 on Windows. Create/update the backend environment with:

```powershell
.\setup.ps1
```

Manage the default file workspace runtime from the repository root:

```powershell
.\start.ps1 -Action Start
.\start.ps1 -Action Status
.\start.ps1 -Action Restart
.\start.ps1 -Action Stop
```

It serves `app.local_workspace_main:app` at `http://127.0.0.1:8001/`, bound to loopback with one worker. PID and logs are kept under `%LOCALAPPDATA%\TrendScout\Runtime`; the launcher verifies process identity before stopping it. The configured workspace path is held in machine-private configuration outside the repository and must remain under `data/`. On startup and reload the app reopens that configured workspace. The ordinary workspace flow does not require a native folder picker.

This runtime reads and writes business records in the configured workspace files and does not initialize PostgreSQL, SQLite business storage, Firestore or Prisma. Dashboard/Sources, Fetch history, Keywords, Collections, Algorithm v5, AI job history, Product Ideas, Reports and transfer are available as local UI workflows. Provider Fetch and AI capability remains subject to separate configuration and policy; saved-data acceptance does not imply those capabilities are enabled.

## Legacy demo runtime

The previous database-backed Google LIVE runner is opt-in:

```powershell
.\start.ps1 -Runtime LegacyDemo -Port 8000
```

It serves `app.main:app`; `TREND_SCOUT_DEMO_PORT` applies only to this legacy runner. Its database, quota and provider policies are separate from the default file workspace runtime. No legacy database data is removed by the local workspace setup.

## Configuration and data

`.env.example` labels conditional provider and AI settings separately from legacy migration-only PostgreSQL configuration. G04 reviewed consumers and documented configuration/dependency disposition without reading or changing the owner `.env`. Never commit credentials or put them in browser settings/logs. Workspace and test data under `data/` are excluded from commits; preserve owner and LIVE workspaces.

## Verification

From `Backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests
node --check ..\Frontend\public\app.js
```

Run focused tests while changing code. Full regression is reserved for a single final acceptance pass. Do not call provider APIs to replay saved data.

## Acceptance and deployment

See [Demo Acceptance](Documents/DEMO_ACCEPTANCE.md) for owner-maintained demo evidence. Roadmap task evidence lives under `Documents/Reports/`. Production/deployment acceptance is separate and needs its own approved architecture and authorization.
