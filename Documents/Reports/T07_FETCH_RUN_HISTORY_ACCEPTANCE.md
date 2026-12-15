# T07 — Fetch & Run History Acceptance

**Status:** `PASS` — 10/10 criteria.
**Baseline:** T06 checkpoint `7409a44129f5e43035564c8b31a65aab59ed422e`, tag `roadmap-v3-t06-2026-12-15`.
**Scope:** Existing Fetch, persistence and Run History implementation was audited. Three focused defects were fixed: legacy provider-state migration rejected absent optional audit metadata; Wikimedia records for the same page across projects collided on keyword/observation identity; and an admitted `QUEUED` run could not resume. Source-level quality flags are now persisted into run manifests and snapshots and shown in detail. T01–T06 evidence was reused; T08 was not started.

## Native workspace evidence

- Created and opened the owner-approved test folder `data/T07-SYNTHETIC-2026-12-15/Workspace` with Chrome's native directory picker. The app's real `FileSystemDirectoryHandle` was used; the workspace manifest ID is `dbd116634c1b4bfc89c3bd38304eb4ac` (`trendscout.workspace.v1`). No in-memory filesystem or mocked permission was used.
- The native folder contains committed Fetch receipts for a pre-submit `SUBMITTING` checkpoint (`def39ad039ef4829ad5cca2d45b3c189`) and an explicitly `SYNTHETIC` `PROCESSING` fixture (`11111111111111111111111111111111`). The fixture idempotency key is `22222222222222222222222222222222`. Filesystem readback enumerated the manifest, commit markers, generations, index and versioned records and calculated SHA-256 hashes; app-level reads validated committed history and detail.
- A CDP page navigation interrupted the browser page after checkpoint creation. After the owner reopened the same folder, its workspace ID and checkpoint remained. Resuming the synthetic fixture through the actual Fetch and Run History modules produced a `PARTIAL` terminal receipt with two source snapshots, two keywords and four source observations. The UI showed both runs and the synthetic Run Detail with per-source status, counts and provenance.
- Retrying the `SUBMITTING` checkpoint reached a synthetic no-network boundary. The same idempotency key was sent, the checkpoint remained singular, and the history still contained two runs. Native history pagination returned distinct run IDs on page one and page two. Filtering for `PARTIAL`, source search and Run Detail were also verified through the app modules/UI.
- This evidence is a browser page navigation/reload and synthetic backend response on a real native workspace. It is not a Chrome process restart, backend worker crash, or LIVE provider interruption test. No LIVE data is represented by the fixture.
- After the native workspace was reopened and the fixed local admission migration made the Fetch capability available, the UI submitted one LIVE Fetch. Backend accepted Fetch ID `92eac6d33627ec6feb0f250ed95ca86f` under idempotency key `3cbd9985081a43ff9d62fe0b4de77cfa`. The run reached terminal `PARTIAL`; Google Trends returned 10 records with `BIGQUERY_DATA_UNAVAILABLE` and `RSS_LIMITED_COVERAGE`, while Wikimedia returned 1,000 records successfully.
- The first persistence attempt exposed a real collision: 1,000 Wikimedia rows contained 20 repeated canonical page names across different projects. The fix stores one keyword per canonical identity while retaining all project-specific observations with project/article-scoped IDs. The existing terminal backend result was resumed by GET using the same Fetch ID; no second POST or provider request was made.
- Native Run History displayed the LIVE `PARTIAL` run with 1,010 received and 990 retained keywords. Run Detail showed per-source statuses/counts. Browser module readback showed two snapshots, 990 keywords, 1,010 observations and the same LIVE mode. Source quality flags were committed to the run manifest and snapshots.
- Direct filesystem readback validated the manifest, all 14 committed generations/parent links, current index checksum, and every indexed record checksum and identity. It found 3 fetch-run records, 992 keyword records, 1,014 observations and 4 source snapshots total (including prior SYNTHETIC fixtures). The 1,000 LIVE Wikimedia project/article/date observations have 1,000 unique identities.

## Source and persistence semantics

The synthetic result preserved distinct metrics and flags: Google Trends relative interest (`0–100`); Google RSS `approx_traffic_bucket` with null numeric value and `TRAFFIC_BUCKET_NOT_SEARCH_VOLUME`; and Wikimedia `views_ceil` with `approx_pageviews_upper_bound`, `TOP_LIST_ONLY` and `VIEWS_APPROXIMATE`. The detail kept source IDs, provider IDs, fetch and keyword relationships, observation dates, collection time, metric/unit/value and quality flags. No traffic bucket or pageview was presented as search volume.

## LIVE capability gate

The initial local Fetch composition failed with `POLICY_MIGRATION_AUDIT_UNAVAILABLE`: the existing private provider-state ledger predated `policy_migration_audit` and `quota_verification`. The migration fix treats only absent optional metadata as empty, preserves historical quota counters/jobs, records BigQuery quota as `UNKNOWN`, and does not represent unknown usage as zero. A regression test covers this migration. The application then started with `fetch.available=true`, `data_mode=LIVE`, and exactly the two configured source IDs. Secret values were never printed.

One controlled LIVE Fetch ran only after that local capability and existing server-side provider configuration were present. It returned a truthful `PARTIAL` terminal state, not a synthetic or cached substitute. Google BigQuery remained unavailable for this run and its limitation flags are retained; the RSS fallback produced a limited sample and Wikimedia succeeded. The final result was read back from the native workspace and all filesystem checksums passed. Quota status for the Google BigQuery pool remains `UNKNOWN`; no claim is made that this live request verified external billing headroom. The bounded local admission policy allowed this single user-triggered attempt and no additional request was sent.

## Focused verification

- `node --test Frontend/tests/workspace-fetch.test.mjs Frontend/tests/run-history-coverage.test.mjs Frontend/tests/workspace-run-history.test.mjs` — **25/25 PASS** after the focused Fetch identity/quality-flag changes.
- `pytest tests/test_google_bulk_policy_migration.py tests/test_file_google_live_composition.py -q` — **8/8 PASS** after the compatibility migration change.
- `node --check` passed for `workspace-fetch.js`, `run-history-coverage.js` and `run-history.js`; `compileall` and Ruff passed for the changed Python module and focused test.
- CDP/native checks passed for pre-submit checkpoint, browser page reopen, Fetch polling, resume of the admitted existing Fetch ID, partial state, no duplicate provider submission, history filtering/pagination, Run Detail and provenance.
- Filesystem readback validated all 2,013 current index entries and the 14-generation chain; `git diff --check` passed. No test workspace data, environment file or temporary probe was staged.
- No full suite, PostgreSQL test, process-crash test or deployment was run. One authorized LIVE request occurred; no retry/provider request followed it.

## Acceptance status

| Criterion | Status | Evidence |
|---|---|---|
| A01 — Fetch submission and pre-submit checkpoint | PASS | Focused Fetch tests 12/12; native `SUBMITTING` checkpoint preceded the UI's one LIVE POST, which returned HTTP 202 and Fetch ID `92eac6d33627ec6feb0f250ed95ca86f`. |
| A02 — Idempotency and duplicate protection | PASS | Focused tests plus native reopen/retry reused the same key; admitted terminal Fetch resumed by GET under its existing ID without another submission. |
| A03 — Polling and terminal status handling | PASS | CDP observed QUEUED/RUNNING to terminal PARTIAL and the persisted receipt retained PARTIAL. |
| A04 — Persist source snapshots, keywords and observations | PASS | Native LIVE readback returned two snapshots, 990 keywords and 1,010 observations with source/fetch/keyword lineage. |
| A05 — Partial/failure handling and data integrity | PASS | LIVE Google limitation flags and Wikimedia success remained explicit; 1,000 project-specific Wikimedia observations were retained without ID collision. |
| A06 — Run History list/filter/pagination | PASS | Native UI/module list, status filter, source search, pagination and LIVE run row verified. |
| A07 — Run Detail and provenance/readback | PASS | Native LIVE detail showed source status/counts; source flags are persisted on run and snapshots; filesystem checksums verified. |
| A08 — Browser interruption and resume on native workspace | PASS | Native browser page was reopened after a saved checkpoint; after the actual UI persistence error, the existing terminal Fetch ID resumed from its native QUEUED receipt without another provider submission. No process-crash claim. |
| A09 — Authorized LIVE Fetch and filesystem readback | PASS | One controlled LIVE request reached PARTIAL: Google 10, Wikimedia 1,000; data mode, source IDs, counts, flags and 14-generation native filesystem readback verified. |
| A10 — Focused regression, report, tracker, commit/tag | PASS | Focused suites, syntax/lint, report/tracker, diff/secrets review, scoped commit and new checkpoint tag published. |

**Progress:** 10/10 criteria PASS (100%). Overall T07 is **PASS**. T08 is not started.
