# G07 — Multi-Source LIVE Integration Acceptance

**Checkpoint date:** 2026-12-17
**Baseline:** `f435d8b544d8a0b7a30c1a2114494437bf1b1161`
**Scope:** T27 only. G08 is not started.
**G07 acceptance:** **8/10 gates PASS (80%); A01 and A03 are PARTIAL.**
**T27 status:** `BLOCKED_EXTERNAL` until the required T21, T22 and T23 source dependencies are accepted. The authorized-source subset completed a real two-source LIVE Fetch and readback.

## Workspace identity and readback

The configured machine-private path and browser both resolve to `F:\TrendScout\data\T10-SYNTHETIC-2026-12-15\TargetWorkspace`, manifest ID `c96bc9af2bf6465aa06587c183bb7859` (`T10 Synthetic Target`). No workspace switch or picker was used. After the saved Algorithm v5 result, filesystem readback showed committed head generation `407f498d8c934a47ab0bc7b63fe937a8`, with 51,198 indexed records: 1,796 keywords, 49,061 source observations, 8 fetch runs, 10 source snapshots, 13 AI jobs, 3 Algorithm v5 results, 6 Collections, 298 memberships and 0 Product Ideas. The head commit marker and generation manifest exist.

Four uncommitted generations remain present and visible: `0b817da036d141a59f240407b1fdeae2`, `2d433a2ae9c649f88ee3b6efa3763bb3`, `6ff947abcb944f3799a4ae4748da64ad` and `718bfd4a844548589aaca372830315ca`. No generation or owner data was deleted. `Documents/DEMO_ACCEPTANCE.md` remains owner-modified, untouched and unstaged.

## LIVE Fetch and provider evidence

The UI Fetch ID is `a9dc38a866bb943d8ceecfc999bf6568`; it started at `2026-12-17T04:54:01.584Z` and the persisted receipt completed at `2026-12-17T05:11:51.137Z`. Mode is `LIVE`, overall outcome `COMPLETED`, with 1,059 records received and 1,028 retained. Source selection was Google Trends bulk (BigQuery plus RSS) and Wikimedia Pageviews. The run records five provider requests: BigQuery 3, RSS 1 and Wikimedia 1. Both source outcomes are `SUCCESS`.

| Source | Provider response and scope | Stored run evidence |
|---|---|---|
| Google Trends BigQuery | Query returned 12,838 rows and processed 220,599,422 bytes. The provider reported observation week `2026-12-13`, refresh date `2026-12-16`, 210 DMAs for both lists, 5,040 top-term DMA rows / 24 unique terms and 5,250 rising-term DMA rows / 25 unique terms. BigQuery provider cache hit was `false`. | Source snapshot `snapshot-a9dc38a866bb943d8ceecfc999bf6568-google_trends_bulk`; 59 combined Google/RSS source records. Relative interest remains `index_0_100`; RSS traffic buckets remain `provider_display_bucket`. |
| Google Trends RSS | HTTP 200; 10 records and 10 unique terms; provider update time was unavailable. RSS is limited coverage. | The run retains one RSS request, success and `RSS_LIMITED_COVERAGE`; no provider timestamp was fabricated. |
| Wikimedia Pageviews | HTTP 200; 1,000 daily US top-list rows for observation date `2026-12-15`; response was 85,057 bytes, with 0 rejected or omitted rows. | Source snapshot `snapshot-a9dc38a866bb943d8ceecfc999bf6568-wikimedia_pageviews_top_per_country`; metric remains `views_ceil (approx_pageviews_upper_bound)`, not search volume or purchase intent. |

This was a fresh provider delivery, not an application-cache delivery. The Google snapshot flags `SHARED_CACHE_WRITE_FAILED`; the fetch still records successful fresh provider outcomes. G05's existing read-only BigQuery quota evidence reported a 200 TiB/day limit and 0 used at that earlier observation time. Quota was not rechecked in G07. The G07 receipt records provider request counts and processed bytes, but no per-run quota ledger/remaining-usage value; provider quota is shown as “not reported” in Sources. This missing per-run ledger evidence is why A03 is PARTIAL.

## Persistence, recovery and normalization

The first persistence continuation returned HTTP 413 because the 14+ MiB current index exceeded the backend's former 8 MiB file cap. The configured Fetch was resumed under the same ID after the cap was corrected; provider Fetch was not repeated. The second continuation completed. Readback by Fetch ID found 24,138 unique source observations, all `LIVE`: 23,138 Google observations and 1,000 Wikimedia observations. No duplicate observation IDs were found. The two snapshot files and selected current-Fetch record hashes match their index entries. The Google interest index, RSS display bucket and Wikimedia approximate pageview upper bound remain separate metric/unit profiles.

The backend now permits up to 32 MiB only for the exact derived path `indexes/current.json`; other files retain the 8 MiB cap. This allows the current 14.8 MiB index to be read without weakening other file bounds. Source-observation summaries are read in pages of at most 5,000 records and 6 MiB per batch. Focused tests also enforce the Algorithm v5 cohort bound at 15,000 rows.

## Algorithm v5 and Product Research readiness

The UI ran the existing stateless Algorithm v5 against persisted LIVE evidence and read the saved result back after the commit. Result ID `ec673afbbc6d461fe29dc9d20bcca4835a0d6351b1aeec7340e2eb953949ff35` has a verified record hash and `data_mode=LIVE`; the input hash is `4897d3a992d576fd4fa3221d4e854d43ddc55668fcdaf07cc4be7b760c6165e9`. It processed 472 target observation IDs and 10,550 same-source cohort observations. Result status is `INSUFFICIENT_DATA`, `reason_code=INSUFFICIENT_BASELINE`, and `hot_status=NOT_HOT`; the weekly baseline is incomplete. The result keeps a provider-censored cohort, does not infer demand, and was not forced to HOT.

The workspace has 0 classified keywords and 1,796 unclassified keywords. For the new set, the direct physical-product, material-application, indirect-need, seasonal and non-product classes have not been established; those records remain unknown/review-required. This preserves the no-AI and no-keyword-specific-hardcoding constraints, but means Product Research readiness is evidence-ready, not relevance-classified. Product Ideas = 0 is the valid current business state; no fixture idea was counted as LIVE and no AI was called. A01 is therefore PARTIAL.

## UI, reload, performance and tests

The configured workspace's Dashboard read back 1,796 unique keywords, 0 classified, 1,796 unclassified, 1,059 records received by the latest Fetch, 49,061 cumulative source observations and 8 saved Fetch runs. Sources showed Google 59 records with 12,838 BigQuery rows, 220,599,422 bytes processed, BigQuery cache disabled, RSS success with provider time unavailable, and Wikimedia 1,000 records with fresh delivery. The current Fetch receipt remained COMPLETED after reload.

Keyword search for `avengers doomsday rotten tomatoes` returned one saved record. Its evidence view retained LIVE Google source, metric/unit, observation date, DMA geography, observation/keyword/fetch lineage, missing historical baseline and the saved v5 result. Collections showed the existing six Collections and 1,796-keyword corpus; local keyword search returned the same keyword. Reports showed eight saved jobs: 4 `COMPLETED`, 3 `INVALID_OUTPUT`, 1 `DEFERRED`; invalid and deferred jobs were not treated as success. The product library showed 0 saved ideas. No AI job was started.

At a 390×844 mobile viewport, the VI UI had `documentElement.scrollWidth=390`; Reports, Sources and Collections had no horizontal overflow. English Reports and source-status labels were also verified. Provider status localization now falls back to the existing fetch-status catalog, so RSS `SUCCESS` renders as “Thành công”/“Success” instead of a raw key.

On this workspace, the cold Dashboard summary became complete in 44.2 seconds with 49,061 observations. The G04 baseline was 24.3 seconds with 24,923 observations. There is no repository latency SLO; the measured time is recorded as an observed limit. The scan read the full indexed corpus in bounded pages and did not stop at 5,000 total observations. The targeted UI v5 test also processed a 10,550-row cohort. Backend focused storage/stateless tests: 18 passed. Frontend focused storage/v5/capability tests: 33 passed. No full regression was run.

## Acceptance gates

| Gate | Status | Evidence / remaining limitation |
|---|---|---|
| A01 — Source scope and readiness | PARTIAL | Correctly separated authorized Google/RSS and Wikimedia scopes and explicitly surfaced blocked Alpha, Microsoft Ads and YouTube CSV dependencies. The new keyword set is not classified into the requested physical-product/material/indirect/seasonal/non-product categories; it remains unknown/review-required without AI or per-keyword hardcoding. |
| A02 — Real multi-source provider execution | PASS | One UI Fetch completed with real BigQuery, RSS and Wikimedia requests; provider responses, dates, geography, counts and outcomes are persisted under one Fetch ID. |
| A03 — Quota and provider outcome | PARTIAL | Provider request counts, BigQuery bytes, provider cache state, application fresh delivery and per-source outcomes are recorded; no per-run remaining quota/ledger value is persisted or reported by the providers. G05's earlier quota snapshot was reused as historical context only. |
| A04 — Checkpoint and recovery | PASS | Same-Fetch continuation completed after HTTP 413; no provider request was repeated and four uncommitted generations were retained. |
| A05 — Durable persistence and integrity | PASS | Receipt, both source snapshots, observations and the saved Algorithm v5 record read back from the indexed committed workspace; snapshot/result hashes match index entries. |
| A06 — Normalization and deduplication | PASS | 24,138 unique LIVE observation IDs read back; source metric/unit/geography/window lineage remains separate. No duplicate observation ID was found. |
| A07 — Metric/unit and Algorithm v5 | PASS | LIVE v5 result persisted/read back; 10,550-row cohort processed within the explicit 15,000 bound. `INSUFFICIENT_DATA` and `NOT_HOT` correctly reflect incomplete baseline. |
| A08 — UI, lineage and reload | PASS | Dashboard, Sources, Run History, Keywords/evidence, Collections, Reports and Product Ideas agree with filesystem readback; search, VI/EN, mobile width and report/job lineage inspected. |
| A09 — Performance and focused regression | PASS | Cold Dashboard completed in 44.2 seconds across 49,061 observations using bounded 5,000-row / 6 MiB summary requests. Backend 18/18 and frontend 33/33 focused tests passed; no full regression. |
| A10 — Report, tracker and checkpoint | PASS | This report and Task Tracker are updated, `git diff --check` passes, owner changes/workspace data remain excluded, and the new G07 tag is published without pushing the branch. |

## Blockers and checkpoint

T27 remains `BLOCKED_EXTERNAL`: T21 Google Trends Alpha access, T22 Microsoft Ads entitlement/credentials and T23 YouTube Search Trends CSV import are not accepted. These source gaps do not negate the successful Google Trends + Wikimedia LIVE subset. G02 A06/T12 remains its separate blocker; no AI was called to change it.

The Task Tracker remains **22/38 tasks PASS**; G07 does not add a task PASS because T27 is still blocked by required source dependencies. G07 acceptance is **8/10 gates PASS (80%)**. The checkpoint tag is `roadmap-v3-g07-multi-source-live-2026-12-17`; only that tag is to be pushed. No branch push or deployment is authorized. G08 is not started.
