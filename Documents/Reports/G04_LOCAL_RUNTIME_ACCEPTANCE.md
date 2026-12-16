# G04 — Local Runtime, ENV, Security & E2E Acceptance

**Date:** 2026-12-16
**Baseline:** `fa62ce4ac76d2bec387172b016aa9f223e0baf81`
**Roadmap scope:** T15–T18 only. G05 was not started.
**Result:** 10/10 G04 acceptance gates PASS. G02 A06/T12 remains independently `BLOCKED_EXTERNAL` (9/10); it did not block read-only G04 workflows.

## Workspace identity and integrity

The configured path was read from the local runtime's private workspace configuration, then independently inspected on disk and through Chrome CDP at `127.0.0.1:9223`:

| Item | Filesystem evidence | UI evidence |
|---|---|---|
| Configured path | `data/T10-SYNTHETIC-2026-12-15/TargetWorkspace` | Same bound root was sent in filesystem bridge requests |
| Manifest | Name `T10 Synthetic Target`; ID `c96bc9af2bf6465aa06587c183bb7859` | Same name/ID after reload and backend restart |
| Committed head | Generation `6a5bfad98c3f45808867a26a5f0bc9ad`; current index and head commit digest match | UI opened this workspace and rendered indexed data |
| Generations | 94 committed; 2 uncommitted generations retained | “0 damaged and 2 uncommitted”; both IDs shown; no data deleted |
| Record integrity | All 26,613 indexed record payloads have valid hashes and identities | Totals below match visible dashboard and records pages |

Committed record counts: `keyword` 1,353; `source_observation` 24,923; `fetch_run` 7; `source_snapshot` 8; `ai_job` 13; `algorithm_result` 2; `collection` 6; `collection_membership` 298; `collection_top_hot` 3; `product_idea` 0. The counts sum to 26,613. Fetch outcomes are 4 SUCCESS, 1 COMPLETED and 2 PARTIAL. AI job outcomes are 9 COMPLETED, 1 DEFERRED and 3 INVALID_OUTPUT. Product Ideas = 0 is the valid current business state; no AI request was made. The two uncommitted generations (`0b817da036d141a59f240407b1fdeae2`, `6ff947abcb944f3799a4ae4748da64ad`) are preserved.

The earlier Sources UI appeared empty while its asynchronous workspace summary was still loading; it later rendered persisted source observations. There was no workspace-ID mismatch or missing filesystem data. The configured read path and UI now agree. No Target workspace file was written during G04.

## Acceptance gates

| Gate | Status | Evidence and disposition |
|---|---|---|
| A01 — Database-free runtime | PASS | Local entry point uses the static frontend, stateless registry/compute routes and configured filesystem bridge. `test_local_workspace_app.py` verifies local registry availability and no database client modules are imported by the isolated local runtime; `test_runtime_packaging.py` verifies packaging. Runtime was started/restarted without a database URL read or provider call. |
| A02 — ENV inventory and legacy disposition | PASS | Reused P01 inventory and consumer inspection without reading/modifying `.env`. Root `.env.example`, README and Backend README now describe separate local and legacy paths. Conditional provider/AI settings remain conditional; PostgreSQL URLs/stores and Firestore import dependencies remain MIGRATION_ONLY/REVIEW_REQUIRED while consumers exist. No configuration/dependency was claimed obsolete without a consumer audit. No legacy database was deleted. |
| A03 — Startup, packaging and lifecycle | PASS | `start.ps1` now provides `Start`, `Stop`, `Restart`, `Status`; the default is `LocalWorkspace` on loopback port 8001, one Uvicorn worker. PID/process identity was verified before stop; Stop then Start and Restart/Status succeeded. Only PID 11292 owns port 8001 at final lifecycle check. Logs/PID remain in `%LOCALAPPDATA%\TrendScout\Runtime`. |
| A04 — Network/host/origin security | PASS | `test_d6_local_live_guard.py`, `test_workspace_security.py`, and runtime packaging/guard tests: 26 passed, 54 subtests passed. The local server binds to loopback; host/origin/proxy validation, same-origin access, CORS and local/Vercel runtime separation are covered. |
| A05 — Filesystem security and workspace isolation | PASS | Local filesystem tests verify configured-root binding on every call, traversal/symlink rejection, stale root handles, path containment, size/count bounds and credential-like field rejection. Browser bridge requests included the configured Target root; no picker was used. |
| A06 — Integrity, concurrency and recovery | PASS | Existing immutable marker-last commit/readback, corruption/recovery, lock/idempotency and deterministic pagination tests were reused. Updated reader cache tests verify one validated open state is reused and invalidated after a generation commit; cross-tab invalidation is implemented. Target hashes/head were read-only verified and uncommitted generations preserved. No fault injection was performed on the Target. |
| A07 — Performance and resource bounds | PASS | CDP cold reload at 390×844, with the full 24,923-observation source summary loaded: 24.3 s end-to-end. Resource Timing attributes 14.7 s to four retained source-summary request entries, 2.2 s to seven full record batches, and 0.9 s to 191 workspace file reads; Network panel confirmed five source-summary requests (resource timing buffer held four). The dominant cost is verifying/reading/parsing observation files; generation-chain reads are under 0.9 s. Client/server summary batches now allow up to 5,000 records (request ≤2 MiB, declared record bytes ≤8 MiB, bounded 32 file reads concurrently), reducing summary requests 25→5. Transfer remains ~5.5 MiB and cold latency remains ~24 s; no latency gain is claimed. First keyword evidence detail on a cold reader took 39.7 s; it now builds a keyword-to-observation lookup once per reader/generation, fully loads/hash-checks matching records, and served the next keyword detail under 3 s. Cache invalidates after commits. Run detail over 500 observations omits only individual observation detail with a bilingual note, retaining snapshot/coverage totals. Initial SLO proposal for this 26.6k-record Windows profile: cold dashboard summary ≤30 s, first keyword detail ≤45 s, warm details/routes ≤6 s; larger workspaces need a separately measured profile. |
| A08 — Local E2E business workflows | PASS | CDP against the configured filesystem workspace verified Dashboard totals, source coverage/units/mode/freshness/geography, Sources, seven Fetch history records and lineage/details, 1,353 keyword paging/search/filter, Collections, and keyword evidence detail with persisted `source-trend-state v5`, observation lineage and `SYNTHETIC_REVIEW_ONLY` reason. Keyword detail no longer throws `WORKSPACE_DETAIL_LIMIT`; the first full index lookup loaded the matching observation and the next keyword detail reused that generation-bound lookup in under 3 s. AI job statuses, Reports, and Product Ideas empty state also matched storage. Import/export controls and workspace transfer were previously accepted in T05/T10 and were not redundantly activated. VI/EN switching was checked; the missing optional workbench status node is guarded, and the collections view renders without an uncaught locale error. |
| A09 — Restart/recovery and final regression | PASS | The local backend was stopped using verified PID identity, started, restarted, and the configured Target reopened after reload. UI head/counts remained consistent. Synthetic recovery and index fallback tests were reused; no recovery probe touched Target/LIVE files. Final full test/build/syntax results are recorded below. |
| A10 — Report, tracker and checkpoint | PASS | This report and the Roadmap V3 Task Tracker were updated; `Documents/DEMO_ACCEPTANCE.md` was left untouched by this work and remains owner-modified/unstaged. The existing annotated G03 tag was verified on origin and peels to baseline `fa62ce4ac76d2bec387172b016aa9f223e0baf81`. The unique G04 tag name `roadmap-v3-g04-local-runtime-acceptance-2026-12-16` was checked absent locally and remotely. The scoped checkpoint will be committed and published by tag only. No branch push or deployment. |

## Changes made

- `start.ps1` now manages the database-free local runtime safely and makes the old database-backed runtime explicit opt-in.
- Local workspace bridge validates workspace-root binding on every request; bounded record, fetch-ID and source-summary reads validate path, record identity and SHA-256. Source-summary request batching is 5× larger while preserving byte and concurrency limits.
- Workspace record readers cache validated index/state and fetch lineage lookups, reuse state for query paging, and invalidate on commits/cross-tab updates.
- Dashboard sources aggregate the minimal source-summary fields; Run History bounds large observation detail loads and labels the omitted detail. The local runtime exposes the stateless algorithm registry and reads workspace algorithm results.
- Locale switching tolerates absent optional workbench DOM nodes.
- Root/backend startup documentation and `.env.example` comments now distinguish default local workspace runtime from legacy database runtime.

## T16 configuration and dependency disposition

No populated `.env` value was read or changed. Inventory is by name and static consumer only:

| Disposition | Configuration / dependency | Consumer and decision |
|---|---|---|
| KEEP_CONDITIONAL_PROVIDER | `GOOGLE_BIGQUERY_PROJECT_ID`, secret `GOOGLE_BIGQUERY_CREDENTIALS_BASE64`, Wikimedia enable flag, `WIKIMEDIA_USER_AGENT` | Existing provider adapters/local credential resolver and legacy Fetch composition; not required by the database-free workspace startup. The key remains server-side. |
| KEEP_CONDITIONAL_AI | Secret `GROQ_API_KEY`, Cloudflare account/token, `TRENDSCOUT_AI_ENABLED`, data profile/public collection allow-list | Existing AI runtime; disabled by default and subject to policy. No startup AI call. |
| KEEP_CONDITIONAL_LOCAL | `TREND_SCOUT_RUN_MODE`, secret operator token | Used by explicit local provider/scheduler operations; not used to select the default runtime entry point. |
| LEGACY_DEMO_ONLY | `TREND_SCOUT_DEMO_PORT` | Read only when `start.ps1 -Runtime LegacyDemo` is explicitly selected. |
| MIGRATION_ONLY | `DATABASE_URL_POOLED`, `PRISMA_DATABASE_URL`, aliases `DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `POSTGRES_URL`; `TREND_SCOUT_POSTGRES_RUNTIME_ENABLED`, schema | Consumers remain in `app.main`, PostgreSQL composition/configuration and migrations. `app.local_workspace_main` overrides the Postgres flag and does not load the DB store. Preserve the legacy consumers/data. |
| MIGRATION_ONLY | `psycopg[binary]`, `psycopg-pool` | Legacy PostgreSQL/runtime and migration imports remain; they are still base project dependencies, so removal or moving to an optional extra needs a separate compatibility decision. |
| REVIEW_REQUIRED | `google-cloud-firestore` optional extra and Firestore migration/import tooling | Not loaded by the local workspace entry point. The optional package is currently installed by `requirements.txt` for retained migration/interoperability scripts; review whether those tools remain supported before changing the extra. |
| OBSOLETE | None | No variable or dependency was proven consumer-free. |

This inventory labels runtime purpose, not credential validity or provider reachability. Existing P01 inventory remains authoritative for sensitive-value presence metadata; no secret values are reproduced here.

## Verification record

- Backend local workspace storage/app: 17/17 passed before the final batch/response adjustment; latest changed storage route tests: 8/8 passed.
- Backend local security/origin/packaging: 26 passed, 54 subtests passed.
- Frontend workspace storage/filesystem/run-history/dashboard: 28/28 passed after initial changes; final lookup/storage focused suite: 21/21 passed.
- Frontend Collections focused suite: 21/21 passed, including locale rendering.
- After the first full regression exposed stale recommendation test copy/fixture/version and a missing common Cancel translation, the affected Python cases passed 3/3; full Ruff passed and JS syntax passed. Final full-suite results are recorded below.

## Limitations and dependency boundary

- The first cold summary remains relatively slow at ~24.3 s because it verifies and parses 24,923 individual observation files. The source-summary response is bounded and complete; it does not use a stale or hardcoded aggregate. A 25k-file cold profile is documented as an initial SLO, not extrapolated to larger workspaces.
- At 390px the document width equals the viewport (390px); the responsive layout fits the mobile viewport.
- Product Ideas = 0, and invalid/deferred AI job history is displayed honestly. G02 A06/T12 remains `BLOCKED_EXTERNAL` pending valid provider output; G04 did not call AI and did not treat the dependency as a blocker for independent gates.
- Existing expected legacy API requests can return 404 in the database-free runtime; the UI falls back to configured workspace reads. No uncaught page error remained on the verified Collections locale change.

## Final test record

Backend full suite: **1,326 passed, 87 skipped, 1,069 subtests passed**, one Starlette/httpx deprecation warning, 44.42 s. The 87 skipped legacy database/infrastructure cases remain `SKIPPED`, not PASS; current workspace-only local runtime cases ran. Frontend full suite: **211/211 passed**. Ruff: **PASS** (`ruff check app tests`). Changed frontend JavaScript syntax checks: **PASS**. The initial full run exposed three stale assertions/fixture/catalog strings; all were corrected to the current v7 recommendation contract and bilingual UI, individually rechecked, then the final full run passed. No provider call was made by tests. `git diff --check` passed (Git emitted only configured LF→CRLF notices); exact scoped commit and tag-only push are performed for this checkpoint.
