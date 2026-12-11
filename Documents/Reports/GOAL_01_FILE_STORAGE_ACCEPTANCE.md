# TrendScout Goal 01 — File-Based Storage Acceptance

**Status: NOT COMPLETE — 3% (G01 only).** This is a checkpoint report, not a completion declaration. Local Google/Wikimedia Fetch and Google operational admission/checkpoint state now have a file-backed path, but AI creation/classification, Reports, analytics and other business routes remain incomplete; native browser folder E2E remains pending.

## 1. Executive summary

The branch adds a browser folder workspace with a versioned file layout, commit generations, checksum verification, JSON/JSONL/CSV/ZIP transfer, a bounded stateless Algorithm v5 replay endpoint, an official YouTube Search Trends CSV import path that reuses the existing parser/classifier, basic file-backed Collections CRUD, a workspace-backed Overview and Keywords route, a saved Product Ideas library, and a local Google Trends BigQuery/RSS + Wikimedia Fetch path. User-triggered Fetch reuses the existing multi-source adapter/orchestration and stores admission/checkpoint state in private files; browser commits returned source evidence to its selected folder. This local Fetch path has not made a provider LIVE request. Dashboard analytics, AI generation/classification, Reports, scheduler/jobs and several Collections behaviors remain database-backed or unavailable in the local-only entrypoint.

No credentials were requested or read, no provider API was called LIVE, no legacy database was changed, and no deployment was initiated. P01 is preserved and committed. The owner modification to `Documents/DEMO_ACCEPTANCE.md` remains local and unstaged.

## 2. Baseline and checkpoint

- Baseline: `3814910d1ae67a9688a96d8eaa05f3e2cec68625` (`docs: add G3 external diagnostics`), matched `origin/main` at the initial fetch.
- Implementation checkpoint: `5768c84` (`feat: add local Wikimedia Fetch workspace flow`); Product Ideas checkpoint `0188fd4`; database-free entrypoint checkpoint `06cfdd6`; the preceding Keywords integration was `3fd9f1b98e2810e1c3461871bdfeb8ee037a8a17`.
- Pushed branch: `codex/goal01-file-storage`, based on `origin/main`; latest remote checkpoint at audit was `46bbf495b74f2f7bad21612d5d152703f68a2df0`. The current local-only checkpoint is recorded by commit message `feat: add file-backed local fetch workspace`. Vercel deployment history shows pushes to this branch create `READY` deployments with `target=null` (Preview); latest Preview is `dpl_6XKKhfbeMKj65WpsXqucHPHHAmS3`. Main deployments are `target=production`. This checkpoint is committed locally but will not be pushed while deployment is prohibited, because this branch is not non-deploying.
- P01 preservation commit: `5fec845`; workspace foundation: `8b31fbc`; YouTube CSV local import: `c0795bc`; Collections: `bab3989`.
- Production/main was not updated. Vercel inspection confirmed `main` deployments are Production and the checkpoint branch creates Preview deployments on push. The repository Pages workflow is manual (`workflow_dispatch`). No Vercel deployment action was used.
- `Documents/DEMO_ACCEPTANCE.md` has a pre-existing owner edit and was not staged. The P01 report was committed without content changes.

## 3. Architecture before and at this checkpoint

**Before:** static HTML/JavaScript screens called FastAPI routes. Active runtime composition selected PostgreSQL, SQLite or Firestore stores for Fetch receipts/checkpoints, datasets, run history, Collections, AI jobs/results, schedules and product/report material. Browser `localStorage` supported preferences/cache, not durable workspace data. Source adapters, normalization, algorithm v5, AI provider contracts and import parsers were reusable but coupled to database-backed persistence in several workflows.

**At this checkpoint:** the browser owns a selected File System Access API directory and persists business records. The local-only entrypoint now adds guarded Google Trends BigQuery/RSS and Wikimedia Fetch routes using the existing adapters, with local operational state in private files. New compute/import endpoints remain stateless. The old backend routes and stores remain available for legacy workflows. No Vercel persistent filesystem is used by the new workspace path. This is an incremental dual path, not a full application migration.

| Area | Current consumer / behavior | Goal 01 state |
|---|---|---|
| Fetch/source ingestion | Existing Fetch orchestrator plus local Wikimedia stateless endpoint | Manual Wikimedia daily top-pages Fetch writes receipt/snapshot/evidence to workspace. Existing multi-source orchestrator, Google Trends bulk/RSS, checkpoints/continuation and run history remain legacy; no provider LIVE call was performed for this change |
| Source observations/evidence | Existing PostgreSQL/Firestore/SQLite materialization | Generic workspace records and YouTube import records exist; all source adapters are not wired to it |
| Algorithm v5 | Existing algorithm modules and golden tests | One bounded stateless replay route plus browser persistence; not every algorithm/workbench flow is migrated |
| Collections | Existing CollectionService/SQLite/PostgreSQL/Firestore plus browser file view | Basic file-backed create/read/update/delete, keyword filter/page and membership; advanced behaviors remain legacy |
| AI/jobs | Existing provider registry, validators, database job/result state | Not migrated to file-backed workflow |
| Product Ideas/Reports | Existing API and database materialization | Saved `product_idea` records can be locally listed, searched, edited, favorited, deleted, and have marketplace references managed; AI creation/classification and Reports are not migrated |
| Dashboard/Keywords/History | Workspace Overview, Keywords and Run History read saved workspace records; remaining aggregate and view data uses existing API reads | Overview counts and source-record coverage are folder-scoped. Keywords supports local filtering/paging/detail; saved Product Ideas and local Wikimedia Fetch history are folder-scoped. Reports and aggregate analytics remain unavailable in the local-only runtime |
| Scheduler/continuation | Existing SQLite/PostgreSQL/Firestore state | Not migrated; browser workspace has no unattended worker |
| Import/export | Existing YouTube parser plus new general transfer | JSON/JSONL/CSV/ZIP files; ZIP restore is logical record merge, not generation-history clone |

## 4. Storage contracts and layout

The browser storage adapter uses a versioned `trendscout.workspace.v1` manifest and immutable `trendscout.generation.v1` operation manifests. Data is organized as:

```text
workspace.json
generations/<generation-id>.json
commits/<generation-id>.json
records/<record-type>/<YYYY-MM-DD-or-undated>/<record-id>.<generation-id>.json
```

Record identity is `(type, id)`. A generation has a parent, operation ID, request digest and record operations. The commit marker is written last; the manifest and record files are reread and SHA-256 checked before success is returned. `navigator.locks` provides same-origin browser coordination; pagination is deterministic. Deletes are tombstone operations. Sensitive-looking credential fields, invalid JSON values, oversized values, unsafe IDs/dates and unexpected manifest fields are rejected.

Known limitations: no cross-process or cross-origin directory lock; no compaction/index/rebuild utility; each query replays the committed generation chain; crash/disk-full/native filesystem semantics are not verified. Corruption blocks later writes and preserves files for inspection, but the recovery/rebuild user flow is incomplete. Browser handles are memory-only and the user must reopen the directory after browser restart.

## 5. Workspace manager and persistence

The manager exposes create-in-empty-folder, open/switch, generic import, export, and a bounded v5 replay panel. Import/export/v5 controls remain disabled without an active workspace. It requests read/write permission and rechecks it on browser focus. Creating a workspace refuses to write into a non-empty directory.

Automated tests use an in-memory File System Access implementation. Static UI inspection verified controls render. Clicking the picker in the available in-app browser returned a cancellation result; the native Chrome window could not be controlled. Therefore no actual directory was selected and no real-browser restart, revocation, disk-full or permission flow is accepted.

## 6. Integrity and recovery

- Commit marker is written after record files and generation manifest.
- Manifest/record content hashes and readback are checked.
- Operation retries are idempotent by operation ID and request digest; reusing an operation ID with different content is rejected.
- Duplicate/conflicting identities are rejected before publishing a generation.
- Committed corruption is surfaced and blocks writes; staged manifests are reported without automatic deletion.
- Current tests cover checksum damage, identity conflicts, repeat operation, pagination and tombstone delete.
- Not tested: process termination at each write phase, browser/OS crash, interrupted disk writes, disk-full, cross-process contention, recovery rebuild or actual filesystem durability after restart.

## 7. Import, export and backup/restore

JSON, JSONL, CSV and ZIP are supported. Imports are bounded (5,000 records and 64 MiB; official YouTube CSV is limited to 1 MiB), identity checked, credential-key checked, chunked and readback verified. Partial chunk failure is surfaced; repeating an import uses stable IDs and idempotent chunks. CSV columns encode JSON values so quoted strings, numbers, zero and omitted fields roundtrip.

ZIP export writes STORE entries with `workspace.json`, `backup_manifest.json` and JSONL record groups. The manifest includes record counts and SHA-256 checksums; import verifies path safety, names, CRC, checksums, sizes, duplicate/encrypted/data-descriptor entries and schema. Restore merges records into the selected workspace; conflicts do not overwrite. It does not reproduce source generation history. Export currently uses STORE without compression; import supports STORE and raw DEFLATE where the browser exposes `DecompressionStream('deflate-raw')`.

The official YouTube Explore CSV path reuses `parse_explore_csv` and `classify_youtube_search_import`. It requires an explicitly declared US observation period and language limitation, preserves Top relative interest separately from Rising provider growth, returns deterministic query/keyword records and a stable import receipt, marks `delivery_state=IMPORTED` and `automatic_fetch=false`, then browser-commits and reads back. This is manual CSV import, not automatic Fetch or a new LIVE provider call.

Not accepted: native browser file chooser, crash-resumed import UX, every existing business record family, actual workspace-to-workspace Chrome roundtrip, and full record/provenance/snapshot/AI/product/report parity.

## 8. Business integration status

- **Fetch:** the local loopback entrypoint now composes the existing Google BigQuery/RSS and Wikimedia adapter/orchestration path. Browser Fetch submits a bounded job, polls status, then commits the receipt, source-specific snapshots, keyword evidence and observations into the selected workspace. Google BigQuery relative interest/DMA coverage, RSS traffic buckets and Wikimedia approximate pageviews remain distinct. Admission, quotas, checkpoint state and normalized source blobs are stored in private files. Runtime startup performs no Fetch; no provider LIVE request was made. Legacy production and primary app compositions retain their existing stores. Native folder persistence/restart E2E and end-to-end LIVE verification remain; G07 pending.
- **Keywords/evidence:** YouTube CSV import produces stable `keyword` and `youtube_query` records with source, property, geography, period, CSV digest and separate Top/Rising metrics. Existing keyword screens are not all bound to this workspace.
- **Algorithm v5:** a bounded browser replay selects imported observations, sends only the selected scope to `POST /api/v1/stateless/algorithms/source-trend-state`, stores algorithm/version/input IDs/hash and verifies readback. Existing formula and thresholds were not changed. Golden regression passes in focused tests, but real-folder browser replay and full business integration are pending.
- **Collections:** basic local CRUD, case-insensitive duplicate-name prevention, keyword search/pagination, membership add/remove and collection delete cascade. Deleting a collection preserves its keyword/source evidence. Existing AI classification, suggestions, reconciliation, bulk operations, Top Hot, and full historic semantics remain on legacy routes.
- **AI classification/jobs:** not migrated. Provider contracts, structured output validation, job status/checkpoint and result persistence remain legacy-backed. The local-only entrypoint does not expose these legacy routes.
- **Product Ideas:** the saved-idea library now reads `product_idea` workspace records, filters and paginates them, edits user fields/favorites, manages HTTPS marketplace references and deletes records. Every mutation commits through the workspace generation mechanism with readback verification. The local entrypoint still does not expose AI recommendation/idea creation; importing or creating a new idea from analysis is not implemented.
- **Reports:** not migrated; report creation and persistence remain unavailable in the local-only runtime.
- **Dashboard/Fetch history/other screens:** Overview and Keywords are workspace-scoped in the browser; analytics, Sources status, Fetch History and remaining screens are not. No mock LIVE figures were introduced.

## 9. Stateless compatibility and legacy database

`POST /api/v1/stateless/algorithms/source-trend-state` and `POST /api/v1/stateless/imports/youtube-trends-csv` validate bounded inputs and return `storage: NONE`; both are covered by TestClient contracts. New `app.local_workspace_main:app` serves static UI and these stateless routes without composing legacy stores. TestClient and actual loopback HTTP smoke used an empty injected Settings environment: UI/assets returned 200, Algorithm v5 returned `COMPLETED`/`storage=NONE`, and an unimplemented legacy Collections API returned 404. No database client or legacy route is added by this entrypoint. The browser sends no local path and no API secret. No Vercel Production deployment or Production E2E was performed.

The local workspace entrypoint does not compose PostgreSQL, Prisma, SQLite or Firestore services for the migrated Fetch path. One existing local Google operational SQLite file was opened read-only and copied to `%LOCALAPPDATA%\TrendScout\ProviderState\normal-google-live-v1` as 9 JSON state documents and 0 source blobs; readback and an idempotent repeat were verified, and the source file remained unchanged (2,240,512 bytes; timestamp unchanged). Runtime checks size, modification time, SHA-256 and WAL metadata using a file-only guard, and leaves Fetch unavailable if legacy state changes. The SQLite library is isolated to the explicit offline migration command. SQLite remains in place for preservation and legacy apps; no database business records were migrated, restored, deleted or reset. AI jobs, Product Ideas creation, Reports, analytics and other business workflows remain missing or legacy-backed, and the primary app composition still uses legacy stores. Therefore **full new-runtime database independence is not accepted**.

## 10. Tests and performance evidence

- Full Frontend after Product Ideas, local Fetch and Run History: **148 passed, 0 failed, 0 skipped** (`node --test tests/*.test.mjs`). New tests cover Product Ideas CRUD and marketplace references, synthetic Wikimedia workspace commit/readback and response-scope checks, and local Fetch history paging/detail lineage.
- Focused Backend before file-backed Google Fetch: **22 passed, 0 failed, 0 skipped** across local entrypoint, stateless routes and Wikimedia adapter contracts. The synthetic route fixture verifies US metric/geography mapping and production-profile denial.
- New targeted file-store, SQLite migration, Google composition and local Fetch app tests: **21 passed, 0 failed, 0 skipped**. Synthetic migration fixtures verify idempotent copy/readback, unchanged source bytes/mtime, same-size legacy-change detection, migration gating and refusal of a nonempty WAL. Actual local migration imported 9 legacy state documents and 0 blobs without exposing row contents; no provider was called.
- Earlier focused Backend: **64 passed, 46 subtests passed, 0 skipped** across stateless endpoint, Algorithm v5, YouTube CSV, workspace UI and workspace security tests. Added local entrypoint + stateless-route selection: **7 passed, 0 skipped**; the separate loopback HTTP smoke returned home/assets 200, v5 `COMPLETED`/`NONE`, and legacy Collections 404. Ruff passed for the new local app/test.
- Latest Full Backend: **1,269 passed, 10 failed, 87 skipped, 1,005 subtests passed**. Failures: one algorithm catalog expectation excludes Microsoft Ads; four Wikimedia synthetic app-composition fixtures reject test injection in `create_app`; two public Fetch catalog/facade expectations; one query-plan fingerprint drift; one source-lineage catalog expectation excludes Microsoft Ads; one refresh integration test fails with `InvalidTransition` after its timeout subtest. This failure set matches the previously recorded checkpoint. The new targeted file-store/migration/composition/local-app suite passed 21/21. Full-suite failures are not waived or counted PASS.
- Full Frontend: **149 passed, 0 failed, 0 skipped**. Ruff passed for changed Python files. Changed workspace JavaScript modules were syntax-checked as part of the Frontend suite; `git diff --check` passes. Git emitted only LF/CRLF conversion warnings on Windows.
- Performance/memory/read-index benchmarks were not run. No SLA or throughput claim is made.
- Codex Chrome DevTools used the Chrome instance the user started. An isolated page loaded `/products` from the updated `127.0.0.1:8124` local app; capability reported `BROWSER_FILE_WORKSPACE`, `database_dependency=NONE`, and `fetch.available=false` because both providers were disabled for testing. The user selected `C:\Users\tdquo\Downloads\New folder` as a real workspace. Importing one fixture labeled `SYNTHETIC` wrote one keyword record, one generation and one commit marker; the UI reported 1 imported record and direct filesystem readback confirmed the record ID and mode. After page reload, reopening the same folder showed one committed generation and the Keywords view displayed the saved record. The UI reported creating a ZIP backup with one record, but no ZIP artifact was found in Downloads; browser download and restore remain unverified. No Fetch/provider call occurred; existing Vercel tabs were not modified.

## 11. Acceptance matrix

Progress is the sum of weights for gates whose **entire** criteria have evidence and status `PASS`. Partial evidence, skipped tests, blocked tests, fixtures and code presence earn zero. Fixed weights total 100%; only G01 currently qualifies.

| Gate | Weight | Status | Evidence / remaining acceptance |
|---|---:|---|---|
| G01 Git and baseline | 3% | PASS | Safe fetch/baseline; P01 preserved in separate commit; owner modification unstaged; branch checkpoint pushed; matrix and weights recorded. |
| G02 Storage architecture | 8% | PENDING | Browser workspace and bounded private operational-file adapter exist, with process locks, atomic replacement and readback. Full business contracts, compaction/indexing and end-to-end native folder persistence remain. |
| G03 Workspace Manager | 8% | PENDING | Real Chrome folder selection/open, manifest creation and reopen after page reload verified. Permission revocation and permission-loss recovery remain. |
| G04 Persistence | 8% | PENDING | One real-folder synthetic import committed/read back; after page reload, reopening the folder showed the record in the Keywords view. Crash recovery and permission tests remain. |
| G05 Integrity and recovery | 8% | PENDING | Hashes, commit markers, duplicate protection and corruption detection tested; crash recovery and real filesystem failure tests absent. |
| G06 Import/export | 8% | PENDING | Real Chrome imported one synthetic JSONL record and verified readback. The UI reported generating a ZIP backup, but no saved archive artifact was found; browser ZIP restore, interruption recovery, full family parity and cross-device restore remain unverified. |
| G07 Fetch integration | 10% | PENDING | Local-only path now composes Google Trends BigQuery/RSS and Wikimedia with guarded submit/status, existing admission/checkpoint policy and file-backed operational state. Browser commits distinct source metrics/receipts/snapshots/observations. Native folder E2E, restart recovery and provider LIVE verification remain. |
| G08 Algorithm v5 | 6% | PENDING | Formula/golden focused tests and stateless replay contract pass; full workspace/browser business replay not accepted. |
| G09 Collections | 6% | PENDING | Basic local CRUD/membership tests pass; full existing Collection behavior and browser/restart/import/export E2E absent. |
| G10 AI | 6% | PENDING | AI workflow/jobs/results remain legacy database backed. |
| G11 Product Ideas and Reports | 6% | PENDING | Saved Product Ideas library operations are file-backed and tested; AI creation/classification and Reports workflows are not migrated. Native folder/restart evidence also remains absent. |
| G12 Dashboard | 6% | PENDING | Workspace Overview reads records and separates YouTube Top relative interest from Rising provider growth; Keywords, saved Product Ideas and Wikimedia Run History use local records. Other aggregate panels, AI and Reports remain unavailable/legacy-backed; native folder and restart evidence remain. |
| G13 Stateless compatibility | 7% | PENDING | Local-only entrypoint serves UI and stateless v5/CSV/Wikimedia routes without DB composition; Wikimedia source route is loopback-only and returns `storage=NONE`. Its Vercel/production denial is tested. Browser folder E2E, broader Vercel compatibility, no-persistent-filesystem and full security/performance checks remain. |
| G14 Legacy independence | 5% | PENDING | Local entrypoint composes no database stores for browser workspace or Fetch operational state; the legacy Google SQLite operational state was copied read-only and source preserved. AI generation/classification, Reports, analytics and other workflows remain incomplete/legacy-backed. |
| G15 Final regression | 5% | BLOCKED | Full Frontend passes 149/149; new focused Backend suite passes 21/21 and Ruff passes. Full Backend has 10 failures, 87 skipped, and 1,005 passing subtests (details above). Browser folder E2E/security/performance acceptance remains. |
| **Total** | **100%** | **3% complete** | Only G01 contributes. |

## 12. Blockers, risks and owner decisions

1. Active Fetch and most existing business routes still depend on legacy stores; this is the main implementation gap, not a missing API credential.
2. Native folder-picker automation was unavailable in this environment. A real Chrome/Edge disposable-folder E2E is still required; current in-memory tests cannot close G03/G04/G06/G15.
3. Full backend suite has the ten failures listed above. Four fail during the existing synthetic `create_app` injection guard; one refresh timeout test ends in an invalid job transition. Remaining failures include source catalog/fingerprint expectations. G15 remains blocked until the suite and skipped gates are resolved.
4. Crash recovery, directory index/compaction and scale/performance are unverified.
5. No Goal 02 provider LIVE verification and no Goal 03 Production deployment were attempted.

No new product-policy decision is required to continue implementing the already stated Goal. The one remaining verification that may need owner participation is operating the actual native folder chooser against a disposable test directory if a controllable Chrome/Edge session remains unavailable. No API account or credential configuration is requested.

## 13. ENV and dependency items to audit in P02

This section is a P02 handoff list, not an instruction to configure or remove variables in Goal 01. Variable names below are collected from current code references; values were not read.

- Application/runtime: `TREND_SCOUT_APP_NAME`, `TREND_SCOUT_ENVIRONMENT`, `TREND_SCOUT_RUN_MODE`, `TREND_SCOUT_READ_ONLY`, `VERCEL`, `VERCEL_ENV`, `WEB_CONCURRENCY`, `UVICORN_WORKERS`, `GUNICORN_WORKERS`.
- Source and HTTP controls: `TREND_SCOUT_SOURCE_WIKIMEDIA_ENABLED`, `TREND_SCOUT_SOURCE_GOOGLE_ENABLED`, `TREND_SCOUT_SOURCE_MICROSOFT_ADS_ENABLED`, retired `TREND_SCOUT_SOURCE_YOUTUBE_ENABLED`/`TREND_SCOUT_SOURCE_BING_ENABLED`, `TREND_SCOUT_HTTP_CONNECT_TIMEOUT_SECONDS`, `TREND_SCOUT_HTTP_READ_TIMEOUT_SECONDS`, `TREND_SCOUT_HTTP_TOTAL_TIMEOUT_SECONDS`, `TREND_SCOUT_HTTP_MAX_RETRIES`, `TREND_SCOUT_HTTP_MAX_RETRY_WAIT_SECONDS`, `TREND_SCOUT_QUERY_PLAN_ID`, `TREND_SCOUT_QUERY_PLAN_VERSION`, `WIKIMEDIA_USER_AGENT`.
- Runtime/security/jobs: `TREND_SCOUT_LOCK_PATH`, `TREND_SCOUT_OPERATOR_TOKEN`, `TREND_SCOUT_READ_PASSWORD`, `TREND_SCOUT_PUBLIC_FETCH_ENABLED`, `TREND_SCOUT_PUBLIC_FETCH_DEADLINE_SECONDS`, `TREND_SCOUT_RUN_COOLDOWN_SECONDS`, `TREND_SCOUT_SCHEDULER_ENABLED`.
- Legacy PostgreSQL aliases/settings: `TREND_SCOUT_POSTGRES_RUNTIME_ENABLED`, `TREND_SCOUT_POSTGRES_SCHEMA`, `DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `DATABASE_URL_POOLED`, `POSTGRES_URL`, `PRISMA_DATABASE_URL`.
- AI: `TRENDSCOUT_AI_ENABLED`, `TRENDSCOUT_AI_DATA_PROFILE`, `TRENDSCOUT_AI_PUBLIC_DEMO_SCHEMA`, `TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS`, `GROQ_API_KEY`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`.
- Local credentials and directories: `GOOGLE_BIGQUERY_CREDENTIALS_BASE64`, `GOOGLE_BIGQUERY_PROJECT_ID` (read from a private local `.env` by `Backend/app/local_credentials.py`), `TRENDSCOUT_COLLECTIONS_DIR`, `TRENDSCOUT_MODEL_CACHE`, `LOCALAPPDATA`, `FIRESTORE_EMULATOR_HOST`, `TREND_SCOUT_EMULATOR_PROJECT_ID`.
- Dependency cleanup is deferred: audit `Backend/pyproject.toml` and its lock/deployment packaging for PostgreSQL/Prisma, Firestore, SQLite and AI dependencies against remaining legacy-recovery responsibilities. No dependency was added or removed in this checkpoint; the frontend has no package install for the workspace modules.

## 14. Final status and next executable work

**Final status for this checkpoint: GOAL 01 INCOMPLETE; progress 3%.** Product Ideas saved-library operations and Google Trends/Wikimedia local Fetch are partially file-backed; AI creation/classification and Reports remain incomplete. The local Google operational SQLite state has been copied read-only to private files; its source remains untouched and in place. Next work is native browser folder/restart/import-export/security acceptance, AI/jobs and Reports migration, remaining Dashboard workflows, and resolving full Backend regression failures. Do not start Goal 02 or Goal 03 as part of this checkpoint.
