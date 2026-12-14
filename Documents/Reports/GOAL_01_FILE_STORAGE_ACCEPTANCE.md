# TrendScout Goal 01 — File-Based Storage Acceptance

**Status: NOT COMPLETE — 3% (G01 only).** This is a checkpoint report, not a completion declaration. Local Google/Wikimedia Fetch and Google operational admission/checkpoint state have file-backed paths. A real Chrome folder was opened, one explicitly synthetic record survived page reload, a valid ZIP was downloaded and duplicate restore was exercised in the same workspace. Local AI Classification preview/apply, AI recommendation jobs, workspace Product Idea creation, Reports, workspace Dashboard/Sources and Algorithm v5 business integration reuse existing business contracts. Native permission/recovery/independent-restore checks are `MANUAL_VERIFICATION_PENDING` for the final owner-operated browser batch.

## 1. Executive summary

The branch adds a browser folder workspace with a versioned file layout, commit generations, checksum verification, JSON/JSONL/CSV/ZIP transfer, a bounded stateless Algorithm v5 replay endpoint, an official YouTube Search Trends CSV import path that reuses the existing parser/classifier, file-backed Collections flows, workspace-backed Dashboard/Reports/Product Ideas, local AI classification/jobs, and a local Google Trends BigQuery/RSS + Wikimedia Fetch path. User-triggered Fetch reuses existing adapters/orchestration and stores admission/checkpoint state in private files; browser commits returned source evidence to its selected folder. The local Fetch path has not made a provider LIVE request. Non-AI Collection suggestion parity and broader application parity remain incomplete.

No credentials were requested or read, no provider API was called LIVE, no legacy database was changed, and no deployment was initiated. P01 is preserved and committed. The owner modification to `Documents/DEMO_ACCEPTANCE.md` remains local and unstaged.

## 2. Baseline and checkpoint

- Baseline: `3814910d1ae67a9688a96d8eaa05f3e2cec68625` (`docs: add G3 external diagnostics`), matched `origin/main` at the initial fetch.
- Current code/test checkpoint before this report refresh: `aaa13dee09acca988108aba8cbb4fafb15ef0424`; local branch is 23 commits ahead of `origin/codex/goal01-file-storage`. This branch's pushes create Vercel Preview deployments. Publish the handoff report commit as a Git tag; do not update the deployment-triggering branch. No Production deployment was initiated.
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
| Collections | Existing CollectionService/SQLite/PostgreSQL/Firestore plus browser file view | File-backed CRUD, AI preview/apply, proposals, bulk membership, Top Hot and selected cross-workspace Collection import with linked evidence/run records; non-AI suggestion parity and historical semantics remain |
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

Known limitations: no cross-process or cross-origin directory lock; no compaction/index/rebuild utility; each query replays the committed generation chain; crash/disk-full/native filesystem semantics are not verified. Corruption blocks reads and later writes and preserves files for inspection. Workspace status now exposes up to four invalid/staged generation IDs and integrity error codes, plus a bounded overflow count, without modifying files. There is still no rebuild tool. Browser handles are memory-only and the user must reopen the directory after browser restart.

## 5. Workspace manager and persistence

The manager exposes create-in-empty-folder, open/switch, generic import, export, and a bounded v5 replay panel. Import/export/v5 controls remain disabled without an active workspace. It requests read/write permission and rechecks it on browser focus. Creating a workspace refuses to write into a non-empty directory.

The real Chrome native picker was used to open the user-selected `C:\Users\tdquo\Downloads\New folder`; the workspace reopened after page reload and retained the synthetic record. A separate Chrome CDP smoke with an in-memory File System Access mock selected a source folder, imported a Collection, and verified the target contained its Collection, membership, keyword, observation, source snapshot and Fetch run; this is implementation integration evidence, not native filesystem acceptance. Permission revocation/recovery, disk-full and crash behavior remain unaccepted.

## 6. Integrity and recovery

- Commit marker is written after record files and generation manifest.
- Manifest/record content hashes and readback are checked.
- Operation retries are idempotent by operation ID and request digest; reusing an operation ID with different content is rejected.
- Duplicate/conflicting identities are rejected before publishing a generation.
- Committed corruption is surfaced and blocks writes; staged manifests are reported without automatic deletion.
- Current tests cover checksum damage, identity conflicts, repeat operation, pagination and tombstone delete.
- Targeted Frontend storage/recovery and Workspace Manager diagnostics tests: 12 passed, 0 failed. These synthetic tests confirm status details are bounded and corruption remains non-destructive; they are not native filesystem acceptance.
- Not tested: process termination at each write phase, browser/OS crash, interrupted disk writes, disk-full, cross-process contention, recovery rebuild or actual filesystem durability after restart.

## 7. Import, export and backup/restore

JSON, JSONL, CSV and ZIP are supported. Imports are bounded (5,000 records and 64 MiB; official YouTube CSV is limited to 1 MiB), identity checked, credential-key checked, chunked and readback verified. Partial chunk failure is surfaced; repeating an import uses stable IDs and idempotent chunks. CSV columns encode JSON values so quoted strings, numbers, zero and omitted fields roundtrip.

ZIP export writes STORE entries with `workspace.json`, `backup_manifest.json` and JSONL record groups. The manifest includes record counts and SHA-256 checksums; import verifies path safety, names, CRC, checksums, sizes, duplicate/encrypted/data-descriptor entries and schema. Restore merges records into the selected workspace; conflicts do not overwrite. It does not reproduce source generation history. Export currently uses STORE without compression; import supports STORE and raw DEFLATE where the browser exposes `DecompressionStream('deflate-raw')`.

The official YouTube Explore CSV path reuses `parse_explore_csv` and `classify_youtube_search_import`. It requires an explicitly declared US observation period and language limitation, preserves Top relative interest separately from Rising provider growth, returns deterministic query/keyword records and a stable import receipt, marks `delivery_state=IMPORTED` and `automatic_fetch=false`, then browser-commits and reads back. This is manual CSV import, not automatic Fetch or a new LIVE provider call.

Not accepted: permission-loss recovery, crash-resumed import UX, independent-workspace Chrome restore, every existing business record family, and full record/provenance/snapshot/AI/product/report parity.

## 8. Business integration status

- **Fetch:** the local loopback entrypoint now composes the existing Google BigQuery/RSS and Wikimedia adapter/orchestration path. Browser Fetch submits a bounded job, polls status, then commits the receipt, source-specific snapshots, keyword evidence and observations into the selected workspace. Google BigQuery relative interest/DMA coverage, RSS traffic buckets and Wikimedia approximate pageviews remain distinct. Admission, quotas, checkpoint state and normalized source blobs are stored in private files. Runtime startup performs no Fetch; no provider LIVE request was made. Legacy production and primary app compositions retain their existing stores. Native folder persistence/restart E2E and end-to-end LIVE verification remain; G07 pending.
- **Keywords/evidence:** YouTube CSV import produces stable `keyword` and `youtube_query` records with source, property, geography, period, CSV digest and separate Top/Rising metrics. Existing keyword screens are not all bound to this workspace.
- **Algorithm v5:** a bounded browser replay selects imported observations, sends only the selected scope to `POST /api/v1/stateless/algorithms/source-trend-state`, stores algorithm/version/input IDs/hash and verifies readback. Existing formula and thresholds were not changed. Golden regression passes in focused tests, but real-folder browser replay and full business integration are pending.
- **Collections:** local CRUD, case-insensitive duplicate-name prevention, keyword search/pagination, membership add/remove and collection delete cascade. The view supports bounded AI preview, job inspection/resume, freshness-checked apply, USER-membership protection, unpinned `LOCAL_AI` reconciliation, pending proposal review/acceptance, page-level bulk operations and Top Hot. Cross-workspace import selects one Collection and copies its linked keywords, memberships, observations, related fetch runs/snapshots and saved Top Hot result; existing idempotent import checks reject identity/name conflicts before writes. Focused Collection + transfer tests pass 16/16. Non-AI suggestion parity, native browser/restart E2E and complete historical semantics remain.
- **AI classification/jobs:** local preview, status/resume and freshness-checked apply reuse existing AIService/provider contracts. AI operational checkpoints/results are stored in owner-private atomic JSON files under ignored project `data/AIState/local-v1`; browser workspace records retain job pointers and request fingerprints. Focused tests use synthetic inputs and mocked providers, including stale-preview rejection and owner membership protection. No live provider request or native folder/restart acceptance was performed; broader workflow parity remains incomplete.
- **Product Ideas:** the saved-idea library reads, filters, edits, favorites, manages HTTPS references and deletes workspace `product_idea` records with generation readback. Local AI recommendation jobs reuse existing evidence eligibility/provider logic; the workspace view can save a returned hypothesis idempotently with lineage. Tests verify a mocked provider output with synthetic source evidence and that insufficient evidence yields no recommendation. No live provider call was made; complete idea review and Reports remain.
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
- Last Full Backend run, before regression fixes: **1,269 passed, 10 failed, 87 skipped, 1,005 subtests passed**. Follow-up changes addressed retry classification for wrapped HTTP failures/timeouts, synthetic source facade validation against configured enabled sources, and source-catalog expectations/fingerprint. Latest affected targeted regression group: **79 passed, 1 skipped, 303 subtests passed**. Full Backend has not been rerun after these fixes, so G15 remains blocked and the prior full-suite failures are not declared resolved at full-suite scope.
- Full Frontend: **149 passed, 0 failed, 0 skipped**. Ruff passed for changed Python files. Changed workspace JavaScript modules were syntax-checked as part of the Frontend suite; `git diff --check` passes. Git emitted only LF/CRLF conversion warnings on Windows.
- Performance/memory/read-index benchmarks were not run. No SLA or throughput claim is made.
- Codex Chrome DevTools used the user-started Chrome instance. The local app reported `BROWSER_FILE_WORKSPACE`, `database_dependency=NONE`, and `fetch.available=false` with both source flags disabled. The user selected `C:\Users\tdquo\Downloads\New folder`; one explicitly `SYNTHETIC` JSONL record was committed into the real folder as one record file, generation and commit marker. After page reload and folder reopen, the Keywords route displayed the saved record. Two ZIP downloads were found under `.tmp` names; both were valid archives with passing CRCs. Importing a copy into the same workspace reported 0 new and 1 duplicate retained, with its one committed generation unchanged. This does not prove independent-workspace restore or full ZIP parity. No provider request occurred and the Vercel tabs were not modified.

## 11. Acceptance matrix

Progress is the sum of weights for gates whose **entire** criteria have evidence and status `PASS`. Partial evidence, skipped tests, blocked tests, fixtures and code presence earn zero. Fixed weights total 100%; only G01 currently qualifies.

| Gate | Weight | Status | Evidence / remaining acceptance |
|---|---:|---|---|
| G01 Git and baseline | 3% | PASS | Safe fetch/baseline; P01 preserved in a separate commit; owner modification remains unstaged; isolated branch and acceptance weights recorded. Publish a Git tag at the handoff report commit because branch pushes create Preview deployments.
| G02 Storage architecture | 8% | PENDING | Browser workspace and bounded private operational-file adapter exist, with process locks, atomic replacement and readback. Full business contracts, compaction/indexing and end-to-end native folder persistence remain. |
| G03 Workspace Manager | 8% | MANUAL_VERIFICATION_PENDING | Real Chrome folder selection/open, manifest creation and reopen after page reload verified; the simulated permission-loss/regrant UI also has evidence. Native Chrome permission prompt/revocation is reserved for final owner-operated browser acceptance. |
| G04 Persistence | 8% | MANUAL_VERIFICATION_PENDING | A synthetic import committed/read back and survived reload; focused interrupted-marker recovery passes. Real-folder write/readback/reload and native interruption/restart checks are reserved for final owner-operated browser acceptance. |
| G05 Integrity and recovery | 8% | MANUAL_VERIFICATION_PENDING | Hashes, commit markers, duplicate protection and corruption detection have synthetic evidence. Native permission/recovery behavior is reserved for final owner-operated browser acceptance; other integrity work remains incomplete. |
| G06 Import/export | 8% | MANUAL_VERIFICATION_PENDING | Synthetic independent-workspace restore, repeat restore and interruption/resume evidence are retained. Restore into a real separate empty folder, restart after import and native disk behavior are reserved for final owner-operated browser acceptance. |
| G07 Fetch integration | 10% | PENDING | Local-only path composes Google Trends BigQuery/RSS and Wikimedia with guarded submit/status, existing admission/checkpoint policy and file-backed operational state. Workspace Fetch receipts now list only returned source IDs and distinguish provider-received from retained keyword counts; partial/failure lineage remains visible. Synthetic persistence and Run History tests pass. No Fetch job was run in the real folder; source errors, restart recovery and provider LIVE verification remain unaccepted.
| G08 Algorithm v5 | 6% | PENDING | Workspace replay consumes Fetch source observations and repeated official YouTube Top imports through adapters to the existing v5 metric profiles; saved results retain source lineage and are visible to Keywords evidence and AI context. The v5 formula is unchanged. Focused adapter/persistence tests pass; replay against the golden corpus in a real folder and native browser acceptance remain. |
| G09 Collections | 6% | PENDING | Local CRUD/membership, bounded AI preview/job-pointer flow, AI apply/reconciliation and pending proposal review are implemented. Page-level bulk add/remove commits atomically; explicit owner add pins selected AI memberships. Top Hot reuses the existing comparable-ranking implementation via stateless compute. Cross-workspace import copies one selected Collection and its linked business/provenance records with idempotent conflict checks. No separate non-AI suggestion generator exists in the legacy code; historic semantics and native browser/restart E2E remain. |
| G10 AI | 6% | PENDING | Preview, status/resume, freshness-checked apply and recommendation jobs use file-backed AI operational state and existing AIService; broader workflow parity, LIVE provider and native browser evidence remain incomplete. |
| G11 Product Ideas and Reports | 6% | PENDING | Workspace Product Ideas CRUD and saving a mocked AI recommendation are file-backed; Reports and complete Ideas workflow remain. Native folder/restart evidence remains absent. |
| G12 Dashboard | 6% | PENDING | Workspace Overview reads records and separates YouTube Top relative interest from Rising provider growth; Keywords, saved Product Ideas and Wikimedia Run History use local records. Other aggregate panels, AI and Reports remain unavailable/legacy-backed; native folder and restart evidence remain. |
| G13 Stateless compatibility | 7% | PENDING | Local-only entrypoint serves UI, stateless compute, Fetch and AI routes without DB composition. Fetch, AI and stateless routes enforce loopback host/origin policy, reject proxy headers, and API responses set `Cache-Control: no-store`; static assets set `no-cache`. Local entrypoint/AI job focused tests: 13 passed; Fetch/stateless tests: 9 passed; Ruff passed. Browser folder E2E, broader Vercel compatibility, no-persistent-filesystem and full security/performance checks remain. |
| G14 Legacy independence | 5% | PENDING | Local entrypoint composes no database stores for browser workspace, Fetch or AI job state; AI uses ignored project files. The legacy Google SQLite operational state was copied read-only and source preserved. AI apply/creation, Reports, analytics and other workflows remain incomplete. |
| G15 Final regression | 5% | BLOCKED | Full Frontend passes 149/149; latest affected Backend regression group passes 79, with 1 skipped and 303 subtests; Ruff passes. The last full Backend run before fixes had 10 failures and 87 skipped; the suite has not been rerun after fixes. Browser security/recovery/performance acceptance remains. |
| **Total** | **100%** | **3% complete** | Only G01 contributes. |

## 12. Blockers, risks and owner decisions

1. Active Fetch and most existing business routes still depend on legacy stores; this is the main implementation gap, not a missing API credential.
2. The Chrome folder picker was operated successfully and a synthetic record survived page reload; permission revocation, interrupted-write recovery and independent-workspace ZIP restore remain to be exercised.
3. The last full backend run had ten failures and 87 skipped before targeted regression fixes. The latest affected targeted suites pass 79/1 skipped/303 subtests, but the full backend suite has not been rerun; G15 remains blocked until full regression and skipped gates are resolved.
4. Crash recovery, directory index/compaction and scale/performance are unverified.
5. No Goal 02 provider LIVE verification and no Goal 03 Production deployment were attempted.

No new product-policy decision or credential configuration is required to continue. Independent-workspace ZIP restore remains unverified; the browser acceptance performed for this checkpoint stayed in the user's existing `C:\Users\tdquo\Downloads\New folder` workspace.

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

**Final status for this checkpoint: GOAL 01 INCOMPLETE; progress 3%.** Product Ideas saved-library operations, Google Trends/Wikimedia local Fetch, AI Classification/Jobs, Collections bulk membership, Top Hot and selected cross-workspace import, Reports, workspace Dashboard/Sources and v5 evidence integration are partially file-backed. Remaining Collections suggestion semantics, legacy independence, integrity/recovery and other business paths remain incomplete. The local Google operational SQLite state was copied read-only to private files; its source remains untouched and in place. The legacy code has no separate non-AI suggestion generator, so no new semantics were invented; continue independent security/performance and acceptance gates. Batch permission/recovery/ZIP/native folder checks as `MANUAL_VERIFICATION_PENDING` for the final owner-operated browser acceptance. Do not start Goal 02 or Goal 03 as part of this checkpoint.
