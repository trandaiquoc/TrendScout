# T07 — Fetch & Run History Acceptance

**Status:** `BLOCKED_EXTERNAL` — 9/10 criteria PASS; A09 is blocked.
**Baseline:** T06 checkpoint `7409a44129f5e43035564c8b31a65aab59ed422e`, tag `roadmap-v3-t06-2026-12-15`.
**Scope:** Existing Fetch, persistence and Run History implementation was audited and accepted where evidence permits. No product code changed. T01–T06 evidence was reused; T08 was not started.

## Native workspace evidence

- Created and opened the owner-approved test folder `data/T07-SYNTHETIC-2026-12-15/Workspace` with Chrome's native directory picker. The app's real `FileSystemDirectoryHandle` was used; the workspace manifest ID is `dbd116634c1b4bfc89c3bd38304eb4ac` (`trendscout.workspace.v1`). No in-memory filesystem or mocked permission was used.
- The native folder contains committed Fetch receipts for a pre-submit `SUBMITTING` checkpoint (`def39ad039ef4829ad5cca2d45b3c189`) and an explicitly `SYNTHETIC` `PROCESSING` fixture (`11111111111111111111111111111111`). The fixture idempotency key is `22222222222222222222222222222222`. Filesystem readback enumerated the manifest, commit markers, generations, index and versioned records and calculated SHA-256 hashes; app-level reads validated committed history and detail.
- A CDP page navigation interrupted the browser page after checkpoint creation. After the owner reopened the same folder, its workspace ID and checkpoint remained. Resuming the synthetic fixture through the actual Fetch and Run History modules produced a `PARTIAL` terminal receipt with two source snapshots, two keywords and four source observations. The UI showed both runs and the synthetic Run Detail with per-source status, counts and provenance.
- Retrying the `SUBMITTING` checkpoint reached a synthetic no-network boundary. The same idempotency key was sent, the checkpoint remained singular, and the history still contained two runs. Native history pagination returned distinct run IDs on page one and page two. Filtering for `PARTIAL`, source search and Run Detail were also verified through the app modules/UI.
- This evidence is a browser page navigation/reload and synthetic backend response on a real native workspace. It is not a Chrome process restart, backend worker crash, or LIVE provider interruption test. No LIVE data is represented by the fixture.

## Source and persistence semantics

The synthetic result preserved distinct metrics and flags: Google Trends relative interest (`0–100`); Google RSS `approx_traffic_bucket` with null numeric value and `TRAFFIC_BUCKET_NOT_SEARCH_VOLUME`; and Wikimedia `views_ceil` with `approx_pageviews_upper_bound`, `TOP_LIST_ONLY` and `VIEWS_APPROXIMATE`. The detail kept source IDs, provider IDs, fetch and keyword relationships, observation dates, collection time, metric/unit/value and quality flags. No traffic bucket or pageview was presented as search volume.

## LIVE capability gate

The running local app reported `environment_profile=local` and `run_mode=live`. The current local configuration contains the Google project and credential settings; secret values were not printed. At startup, local file-backed Fetch composition failed with `AdmissionDenied`. `GET /api/v1/local-workspace/capabilities` returned `fetch.available=false`, `data_mode=null` and an empty `source_ids` list. `GET /api/v1/capabilities` marked `google_trends_bulk` and `wikimedia_pageviews_top_per_country` disabled with `LOCAL_WORKSPACE_FETCH_DISABLED`; quota status was `UNKNOWN`.

The admission gate therefore did not allow a LIVE Fetch. No provider/API request was sent, no retry was made, and no SYNTHETIC or cached result was substituted for LIVE. Provider permission, quota and external API availability remain unverified because the local runtime blocked admission before those checks could run. A09 is `BLOCKED_EXTERNAL` for this precise runtime capability/admission reason.

## Focused verification

- Existing `Frontend/tests/workspace-fetch.test.mjs`: historical **10/10 PASS**, reused; implementation unchanged, so not rerun.
- Existing `Frontend/tests/workspace-run-history.test.mjs`: historical **3/3 PASS**, reused; implementation unchanged, so not rerun.
- CDP/native checks: pre-submit checkpoint, browser page interruption/reopen, synthetic resume, stable idempotency key, no duplicate run, terminal handling, source persistence/readback, history filtering/pagination and detail/provenance all passed for the explicitly SYNTHETIC path.
- Filesystem readback confirmed native workspace manifest and committed files; no test workspace data or temporary probe was staged.
- `git diff --check` passed for the documentation-only checkpoint.
- No full suite, PostgreSQL test, process-crash test, LIVE provider request or deployment was run.

## Acceptance status

| Criterion | Status | Evidence |
|---|---|---|
| A01 — Fetch submission and pre-submit checkpoint | PASS | Historical Fetch tests 10/10 plus native `SUBMITTING` checkpoint persisted before the network boundary. No LIVE backend submission is claimed. |
| A02 — Idempotency and duplicate protection | PASS | Historical focused tests; after native reopen a retry carried the original key, kept one pending receipt and did not create another history run. Retry used a synthetic no-network boundary. |
| A03 — Polling and terminal status handling | PASS | Historical focused tests and native synthetic resume rendered terminal `PARTIAL`; a terminal run was not resumable. |
| A04 — Persist source snapshots, keywords and observations | PASS | Native committed history/detail readback returned two snapshots, two keywords and four observations with linked provenance. |
| A05 — Partial/failure handling and data integrity | PASS | Historical focused tests; native synthetic partial result retained source-specific statuses/quality flags and truthful counts. No live provider failure is claimed. |
| A06 — Run History list/filter/pagination | PASS | Native UI/module list, status filter, source search and two distinct one-item pages verified. |
| A07 — Run Detail and provenance/readback | PASS | Native detail showed data mode, source statuses, record counts and linked observations; disk-backed committed records were read back. |
| A08 — Browser interruption and resume on native workspace | PASS | Page navigation interrupted the workflow after checkpoint; owner reopened the same native folder; synthetic resume retained the old key and returned the existing run. This does not claim process restart or worker interruption. |
| A09 — Authorized LIVE Fetch and filesystem readback | BLOCKED_EXTERNAL | Local Fetch capability is false; both in-scope source admissions are disabled with quota `UNKNOWN`. No LIVE request was authorized or sent. |
| A10 — Focused regression, report, tracker, commit/tag | PASS | Historical focused suites reused, report/tracker updated, diff check passed, scoped commit and new remote checkpoint tag published. |

**Progress:** 9/10 criteria PASS (90%); A09 remains `BLOCKED_EXTERNAL`. Overall T07 is **not PASS**. T08 is not started.
