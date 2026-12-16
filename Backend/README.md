# Backend runtimes

TrendScout currently has two independent FastAPI entry points:

- `app.local_workspace_main:app` is the default local file workspace runtime. It serves the static frontend and database-free local APIs on `127.0.0.1:8001` with one worker. The root `start.ps1` owns Start/Stop/Restart/Status and verifies the listener process identity before stopping it.
- `app.main:app` is the legacy database-backed demo/runtime. Start it only with `start.ps1 -Runtime LegacyDemo`; it does not serve as a fallback for the workspace runtime.

Run `setup.ps1` from the repository root to create the pinned Python environment. Local workspace machine configuration and runtime logs live outside the repository under `%LOCALAPPDATA%\TrendScout`; business records remain in the configured workspace under repository `data/`. The app reopens the configured workspace on startup/reload. The ordinary flow does not use a native picker.

## Database-free local runtime

`app.local_workspace_main` does not compose PostgreSQL, SQLite business storage, Firestore or Prisma. Workspace persistence uses the bound filesystem bridge and the workspace's existing manifest, generation, commit marker, index and checksummed record files. Operational state used by provider admission/checkpoint recovery remains separate private runtime state. Fetch and AI are user-triggered capabilities subject to fail-closed configuration; they are not run at application startup.

The browser bridge only accepts paths relative to the configured root, verifies root binding on each operation, rejects traversal and symlink escapes, limits request/file/batch sizes and validates record integrity where records are read. The service binds loopback; host/origin/CORS protections remain enforced. The runtime is not exposed through Vercel.

## Legacy runtime and configuration disposition

`app.main` continues to own legacy PostgreSQL/provider consumers. G04 classifies those configuration and dependencies as conditional provider use, migration-only, or review-required in [G04 acceptance](../Documents/Reports/G04_LOCAL_RUNTIME_ACCEPTANCE.md). No consumer-free dependency/configuration was labeled obsolete; no database file/schema or `.env` value was removed or changed. Secrets remain server-side/private and must never be logged.

See root [`.env.example`](../.env.example) for variable names/comments. Do not read or print populated `.env` values during ordinary runtime work.

## Verification

From `Backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests
```

Use changed-module focused tests during development. Run the full suite only for final acceptance. Tests requiring owner database credentials/isolated external infrastructure remain a separate legacy lane and are not implied to pass by the local runtime tests.
