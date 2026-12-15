# G01 — Keywords, Evidence & Algorithm v5 Acceptance

**Status:** `PASS` — 10/10 criteria (100%).

**Date:** 2026-12-15.

**Baseline:** T07 checkpoint `d5a1d4c195b31e00e4831a3e244202faef1c7d35`, tag `roadmap-v3-t07-final-2026-12-15`. `origin/main` remained at `3814910d1ae67a9688a96d8eaa05f3e2cec68625`.
**Scope:** Combined Roadmap V3 tasks T08 (Keywords & Evidence) and T09 (Algorithm v5). Reused the existing workspace store and v5 stateless API; did not change Fetch, storage-engine contracts, v5 formulas/profiles or backend algorithm code. No provider LIVE Fetch, deployment, or work on T10+ was performed.

## Implementation and behavior

- `Frontend/public/app.js` now opens workspace-backed keyword detail with source evidence and lineage, saved v5 results, and an explicit v5 runner. It chooses only recognized compatible source/metric/unit profiles, offers dates present in that profile, surfaces top-list censoring, shows a processing status, and renders persisted classification, reason, explanation, quality flags, data mode and input lineage. Opening detail does not run the algorithm. Replays call the existing `replayWorkspaceV5()` module and refresh the opened workspace after persistence.
- Google bulk records are adapted only when their provider metric source identifies a supported Google Trends profile. Wikimedia `views_ceil` is adapted to the existing `pageviews` profile and is still described in its upper-bound unit. Microsoft Ads monthly search counts retain their monthly profile. Unsupported or incompatible tuples are excluded from the runner; no cross-source cohort is formed.
- `workspace-v5.js` now carries `data_mode` from observations, their source snapshots, or YouTube query records into persisted results. Aggregate result mode is `MIXED` only when every input/cohort row has a known mode and both LIVE and SYNTHETIC are present; an unmarked or unsupported row yields `UNKNOWN`. The API payload and v5 formula remain unchanged.
- `workspace-manager.js` exports a refresh helper used after an explicit replay. English and Vietnamese strings and focused styles support the detail and runner.
- Keyword query code was reused. Focused coverage now checks source/search/date/classification/evidence/collection filters, sorting, pagination, cross-workspace isolation, metric versus absent evidence, zero versus null, and a saved algorithm result without conflating these states.

## Native workspace and golden corpus

- The owner selected `F:\TrendScout\data\G01-SYNTHETIC-2026-12-15\Workspace` in Chrome's native folder picker. Workspace ID `248771c1117348478d778c9fc33decac`; schema `trendscout.workspace.v1`. T07's workspace at `data/T07-SYNTHETIC-2026-12-15/Workspace`, including LIVE Fetch ID `92eac6d33627ec6feb0f250ed95ca86f`, was not opened or modified.
- The synthetic JSONL corpus has 232 records (SHA-256 `774de99a35277c330050ee8200c37e1ae64b518de23e78513e8df2e78c9b7299`): 23 keywords, 24 source snapshots and 185 source observations. It includes Google weekly, Wikimedia daily and Microsoft monthly profiles; rising/falling/stable patterns; zero, null, missing history, duplicate/conflict, multi-source and incompatible-metric examples; censored-list provenance and explicit synthetic mode.
- After owner-assisted folder reopen, the UI reported 4 committed generations and read 23 keywords and 185 observations. Direct filesystem verification validated all 4 commit markers and generation manifest hashes, the current index SHA-256, every current indexed record checksum and identity, and the saved result's observation references. The current index has 233 visible records: 23 keywords, 24 snapshots, 185 observations and 1 algorithm result.
- CDP verified local keyword search `rising` returned 3 records (one each for Google, Wikimedia and Microsoft), and the Google Keyword Detail displayed its source evidence and persisted v5 result after workspace reopen. The result was `COMPLETED · RISING · NOT_HOT`, data mode `SYNTHETIC`, quality flags `TOP_LIST_CENSORED` and `TOP_LIST_MEMBERSHIP_IS_CENSORED`, Trend Score 55 with `source_scoped_momentum_0_100`, and an explanation that it is neither search volume nor product opportunity. The UI displayed 8 input and 8 cohort observation IDs with their source, provider, keyword, fetch, snapshot, metric, unit, value, observation date, collection time, geography, query scope, provenance and mode.
- The result is ID `58ee6adc3784279fe9bb90573c7bf49048417d016ecf5a23df5a44bfa7310c07`; input SHA-256 `d2777adee46550aaf516647be2fabf334cc72e5f5fa1f58090be684b0fd7002a`; output JSON SHA-256 `96b1ebff3b2c9d813cbae64d2320337dc5c6ac3552ab54b72203824a6de1f279`. All input and cohort IDs exist in current indexed source observations. Replaying the same scope produced the same result identity/input hash; the current index has one visible algorithm result. Prior immutable record versions remain in the native generation history by design.
- Workspace record queries, the Keyword Detail, algorithm result and overview counts were read again after workspace reopen. The native file folder, not an in-memory test filesystem, was used for this acceptance.

## Acceptance matrix

| Criterion | Status | Evidence |
|---|---|---|
| A01 — Audit and confirm existing implementation | PASS | Audited the listed frontend/storage/backend consumers and tests. Confirmed the workspace query and replay existed but app Keyword Detail did not call the replay module. Reused existing storage and stateless API boundaries. |
| A02 — Keyword query/search/filter/pagination | PASS | Focused keyword test 1/1 and CDP native search (3 cross-source `rising` rows); source, date, classification, evidence, collection, sorting, pagination and workspace-isolation assertions. |
| A03 — Evidence provenance and source lineage | PASS | Native Keyword Detail and direct index readback exposed source/provider/fetch/keyword/observation/snapshot IDs, metric/unit/value, dates, geography, query scope, provenance, flags and data mode. Zero, null and missing remained distinct. |
| A04 — Deduplication and relationship preservation | PASS | Reused the T07 accepted Wikimedia project-scoped identity fix and report; native corpus retained multi-source records and source/fetch/snapshot links. Existing source-lineage contract was not altered. |
| A05 — Algorithm v5 input assembly | PASS | Focused replay tests and native result linked 8 Google weekly target rows plus 8 same-profile cohort rows. Saved input and cohort IDs all exist in the native index; incompatible metric was not sent in the v5 request. |
| A06 — Metric compatibility and v5 semantics | PASS | Backend trend-state and stateless API tests: 35/35. Existing v5 profile and classification semantics were retained; Google weekly interest, Wikimedia daily pageviews upper-bound, and Microsoft monthly count stayed separated. No v5 thresholds, baselines, weighting or scoring code changed. |
| A07 — Determinism, idempotency and persisted readback | PASS | Frontend v5 idempotency test; repeated native replay returned the same result ID and input hash, one visible result; reopened filesystem checksums and references verified. |
| A08 — Keyword → evidence → v5 UI | PASS | CDP verified the explicit runner, compatible profile/date selection, censoring checkbox, saved result, explanation/flags/mode and source lineage in Keyword Detail. User action is required to run; detail open did not auto-run. |
| A09 — Native golden-corpus replay/reopen/readback | PASS | Owner-selected real native folder; 232-record synthetic corpus imported, replayed, reopened and queried. Four generations, current index and every indexed record checksum/identity passed direct filesystem verification. |
| A10 — Focused regression, report/tracker and checkpoint | PASS | Focused tests, syntax, Python compile and diff checks passed; this report and tracker were updated; scoped code/test/docs commit created and checkpoint tag pushed without pushing the branch. |

## Focused verification and limits

- `node --test Frontend/tests/workspace-keywords.test.mjs Frontend/tests/workspace-v5.test.mjs` — **6 passed, 0 failed**.
- From `Backend`: `.\.venv\Scripts\python.exe -m pytest tests/test_trend_state.py tests/test_stateless_algorithm_api.py -q` — **35 passed, 0 failed**, one Starlette/httpx deprecation warning. Python compilation passed for the relevant algorithm/API/local-workspace modules.
- `node --check` passed for changed app, workspace modules, and both locale modules. `git diff --check` passed (Git emitted only line-ending conversion warnings).
- T07's lineage and cross-project behavior was reused rather than rerunning the prohibited legacy PostgreSQL lineage suite. No full Frontend/Backend suite, PostgreSQL integration, API LIVE request, deploy or next roadmap task was run.
- All added native fixture/probe material remains under ignored `data/G01-SYNTHETIC-2026-12-15/` and is excluded from Git. `Documents/DEMO_ACCEPTANCE.md` contains a pre-existing owner edit; it was preserved and excluded from the G01 commit.

**Result:** G01 is `PASS` at 10/10 (100%). T08 and T09 are complete. Stop at G01; T10 is the next separate roadmap task.
