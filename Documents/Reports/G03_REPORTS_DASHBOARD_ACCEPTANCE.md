# G03 — Reports, Dashboard & Sources Acceptance

**Date:** 2026-12-16
**Baseline checkpoint:** `63ed37d0e1c70fbbf5d6aafc7f08d1301cc00602`
**Configured workspace:** `T10 Synthetic Target` (`c96bc9af2bf6465aa06587c183bb7859`)
**Status:** PASS — T13 and T14 accepted; no G04 work started.

## Scope and preservation

Completed the independent G03 acceptance against the configured Target workspace. The on-disk application config resolves to `F:\TrendScout\data\T10-SYNTHETIC-2026-12-15\TargetWorkspace`; the workspace manifest ID matches the expected ID above. Its current index, generation head, record payloads and browser results were read directly and compared. The two uncommitted generations (`0b817da036d141a59f240407b1fdeae2` and `6ff947abcb944f3799a4ae4748da64ad`) were preserved. No Fetch, AI request, environment recheck, native picker, workspace write, deployment, Chrome restart or branch push was performed. The owner-edited `Documents/DEMO_ACCEPTANCE.md` was not included in this checkpoint.

## Workspace evidence

The current committed index has head `6a5bfad98c3f45808867a26a5f0bc9ad`, 26,613 records, and a matching commit marker SHA. The generation manifest hash matched its commit marker; all 26,613 indexed payload hashes and record identities passed readback. The committed generation chain contains 94 generations. Current index counts:

| Type | Count |
|---|---:|
| keyword | 1,353 |
| source_observation | 24,923 |
| source_snapshot | 8 |
| fetch_run | 7 |
| ai_job | 13 |
| product_idea | 0 |
| algorithm_result | 2 |
| collection | 6 |
| collection_membership | 298 |
| collection_top_hot | 3 |

Source observation modes are 24,610 LIVE and 313 SYNTHETIC. By source: Google Trends Bulk 23,865; Wikimedia 1,055; Microsoft Ads 3. Google observations cover 210 DMA IDs. These provider scopes do not establish US authorship or universal US demand. The old G02 count of 1,040 keywords is stale; no UI value is hardcoded to it.

## Acceptance gates

| Gate | Status | Evidence |
|---|---|---|
| A01 Dashboard statistics accurate | PASS | On the configured workspace, Dashboard displayed 1,353 keywords, 0 classified, 1,353 unclassified, 3 sources, 7 saved fetches and 24,923 source observations. The latest Fetch receipt displayed 50 received; filesystem index and report details distinguish that latest run from cumulative counts. Product opportunity count is 0. |
| A02 Source metrics and units accurate | PASS | Analysis and Sources preserve `relative_search_interest (index_0_100)`, `approx_traffic_bucket (provider_display_bucket)`, `monthly_search_volume (searches_per_month)`, and `views_ceil (approx_pageviews_upper_bound)` as separate measurements. The Google traffic bucket has 0 observed / 10 unavailable; no unavailable values are presented as zero demand. Wikimedia page views remain an approximate upper bound. |
| A03 Data modes, freshness and geography | PASS | UI and index show LIVE, SYNTHETIC, and mixed profiles separately; observation dates range from 2021-12-12 to 2026-12-15. Freshness is shown per profile/source. Google DMA scope is retained; Wikimedia is labeled US-filtered page scope, without claiming US authorship or demand. Missing dates are not filled. |
| A04 Fetch history and source status | PASS | Seven saved Fetch runs read from filesystem and shown in history, including LIVE success/partial/failure receipts and synthetic runs. Source snapshots and run details preserve provider-specific counts/status and cache context; disabled public Fetch is visibly unavailable and was not invoked. |
| A05 Reports lineage and evidence traceability | PASS | Eight recommendation reports are shown. A saved COMPLETED job detail reads back provider/model, prompt and transfer-policy versions, job status, one processed input and its keyword/source/observation evidence references; the empty result remains explicitly empty. Search/filter worked against the workspace report list. |
| A06 AI job status and Product Idea statistics | PASS | The index has 13 AI jobs: 5 other jobs COMPLETED; recommendation jobs include 4 COMPLETED, 3 INVALID_OUTPUT and 1 DEFERRED. Reports distinguish no saved result from a zero count. Product Ideas = 0 is the valid current business state. No AI was called. LIVE Product Idea creation remains the separate T12/G02 A06 blocker; it does not block these G03 read/report gates. |
| A07 Search, filter, pagination and isolation | PASS | Reports search/filter was exercised in UI. Focused reports and workspace-storage tests cover newest ordering, pagination and workspace scoping; record reads are made through the configured workspace index. No cross-workspace read or switch was performed. |
| A08 VI/EN and responsive | PASS | Vietnamese and English Reports/Sources were inspected at 390×844 mobile viewport; document width stayed 390px with no horizontal overflow. Visible data/status strings switched locale. |
| A09 Filesystem readback, reload and performance | PASS | Direct filesystem readback verified workspace ID, committed head, chain and all record hashes/identities; UI reload reopened the same configured workspace and matched cumulative counts. Summary read all 26,613 indexed records (including 24,923 observations) in bounded pages (maximum 5,000 records) and byte-limited request batches (6 MiB); 21 records requests completed in 18.5 seconds on this local run. There is no repository SLO for summary latency, so that measurement is recorded as an observed limit. Large reads no longer stop at 5,000 total observations. |
| A10 Focused regression, report and checkpoint | PASS | Post-change frontend focused suite: 28 passed; backend local-workspace storage suite: 4 passed. `git diff --check` passed. This report and Task Tracker are updated; commit and checkpoint tag are published without pushing the branch. |

**G03 earned acceptance: 10/10 gates PASS (100%). T13: PASS. T14: PASS.** The report/list is limited to saved recommendation jobs; the full workspace has other AI-job types as counted above. PROCESSING/FAILED statuses are not present in this saved corpus and were not fabricated as live examples.

## Focused verification

- `node --check` on changed workspace storage, dashboard and local-filesystem modules: passed.
- `node --test Frontend/tests/workspace-dashboard.test.mjs Frontend/tests/workspace-storage.test.mjs Frontend/tests/workspace-run-history.test.mjs Frontend/tests/reports.test.mjs`: 28 passed, 0 failed. Includes a 5,001-observation regression beyond the former total scan limit.
- `Backend/.venv/Scripts/python.exe -m pytest tests/test_local_workspace_storage.py -q`: 4 passed (one Starlette deprecation warning).
- CDP at `http://127.0.0.1:9223`, local page on port 8002 for the updated backend code: Dashboard, Analysis, Reports/details, Sources and Run History; VI/EN and 390px mobile width; reload/readback; paged large-workspace summary measured above.

## Dependency and handoff

G02 A06/T12 remains `BLOCKED_EXTERNAL` at 9/10 because its AI-generated Product Idea acceptance still lacks a valid LIVE result. The absence of Product Ideas here is expected and does not block G03 reports, Dashboard or Sources. No fixture or synthetic record is counted as LIVE Product Idea acceptance. G03 is complete; do not begin G04 in this checkpoint.
