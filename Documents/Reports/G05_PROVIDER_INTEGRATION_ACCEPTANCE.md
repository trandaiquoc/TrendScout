# G05 — Google Trends, YouTube & Wikimedia Acceptance

**Status:** `PARTIAL — 70% (7/10 gates PASS; 3 blocked)`
**Date:** 2026-12-16
**Baseline:** `269e9551bb1db5f91a7b37f0ca1125c22a3c9229`
**Roadmap scope:** T19, T20, T23, T24 only. G06 was not started.
**Checkpoint tag:** `roadmap-v3-g05-provider-integration-2026-12-16`

## Workspace identity, filesystem and UI

The machine-private configuration at `%LOCALAPPDATA%\TrendScout\Workspace\workspace.json` points to `data/T10-SYNTHETIC-2026-12-15/TargetWorkspace`. Its manifest ID is `c96bc9af2bf6465aa06587c183bb7859`, matching the G02/G03/G04 Target. The current index is generation `6a5bfad98c3f45808867a26a5f0bc9ad`, with 26,613 committed entries:

| Record type | Count |
|---|---:|
| keyword | 1,353 |
| source_observation | 24,923 |
| fetch_run | 7 |
| source_snapshot | 8 |
| ai_job | 13 |
| algorithm_result | 2 |
| collection | 6 |
| collection_membership | 298 |
| collection_top_hot | 3 |
| product_idea | 0 |

The configured path, manifest, current index and browser storage bridge agree. The Dashboard/Run History show the same workspace and Fetch records. `Product Ideas = 0` remains a valid state; AI job history remains 9 `COMPLETED`, 1 `DEFERRED` and 3 `INVALID_OUTPUT`. No AI request was made. Both uncommitted generations (`0b817da036d141a59f240407b1fdeae2`, `6ff947abcb944f3799a4ae4748da64ad`) remain untouched.

G03/G04 evidence was reused for the complete dashboard totals, job/report detail and lineage, search/filter/pagination, bounded reads, historical responsive layout and workspace isolation. In this G05 check, CDP at 390×844 showed `document.scrollWidth = 390`; Sources was checked in VI and EN, then reloaded after the local backend lifecycle restart. The workspace reopened and still reported the same ID, counts and two uncommitted generations. No workspace record was written by G05.

## Acceptance gates

| Gate | Status | Evidence and limits |
|---|---|---|
| A01 — BigQuery provider contract and provenance | PASS | Existing LIVE run `7c66079da27688c1e1c1a74f991c92b0`: `BIGQUERY_ONLY`, 3 provider requests, 13,100 query rows, 10,485,760 bytes **processed**, provider `cache_hit=true`, 50 retained records, two datasets, 210 US DMAs, refresh date `2026-12-14`, observation week `2026-12-13`. This is not a claim of 10,485,760 bytes billed or uncached execution. |
| A02 — BigQuery quota verification | BLOCKED_EXTERNAL | `gcloud` is installed, but `gcloud config get-value project --quiet` returns `(unset)`. No quota API request was made because there is no selected project to inspect. The local ledger (2 daily / 4 monthly units against 10 / 300) is distinct from project quota. Billing was not queried; actual billed bytes/cost remain unknown. Owner action: select the authorized project and run the read-only command below, or inspect that project's BigQuery rows in Cloud Console. |
| A03 — BigQuery persistence and checkpoint | PASS | Reused T19 filesystem readback: Fetch receipt, snapshot and 50 records persisted; five checkpoint chunks, manifest/checksum and full serialized snapshot verified. Existing report [T19 BigQuery evidence](T19_GOOGLE_TRENDS_BIGQUERY_ACCEPTANCE.md) retains the hashes. No BigQuery request was repeated. |
| A04 — RSS LIVE provider execution | PASS | Target run `079761b85e20fa35d0a087eb0d382460` is `LIVE`/`PARTIAL` overall. Its Google source made 4 requests (3 BigQuery plus 1 RSS); RSS returned HTTP 200 with 10 records. It was fetched on `2026-12-15T08:48:24Z`; this stored run is reused. No new Fetch was sent because the default local operation would also call BigQuery. |
| A05 — RSS metadata, scope and persistence | PASS | The 10 RSS observations in run `079761…` have 10 distinct keywords/clusters, valid indexed hashes, `LIVE`, US provider-feed scope, `google_trends_rss`, `approx_traffic_bucket`, null numeric values and `TRAFFIC_BUCKET_NOT_SEARCH_VOLUME`/`LIMITED_FEED_SAMPLE` flags. Item `pubDate` values span `07:00–08:00Z`; collection time is `08:48:07Z`. Feed `lastBuildDate`/`provider_data_at` is absent, so no global provider timestamp is claimed. The existing `Backend/app/ai/local_jobs.py` mapping derives `data_source=GOOGLE_TRENDS` from the Google RSS observation source; the unchanged transfer policy helper accepts the structured scope. This was eligibility-only; no AI transfer or call occurred. |
| A06 — Real YouTube CSV and provenance | BLOCKED_OWNER_INPUT | The expected original `relatedQueries.csv` is absent from the repository, `data/`, Downloads, Documents, Desktop, OneDrive and Codex attachments. The owner demo note records the former export as 676 bytes, SHA-256 `fd42f7ec446751eae893807efa4a64e148ab490c19073a136a15255f39d4ce55`, 43 unique queries, US / YouTube Search, Explore Past 7 days, `2026-12-03`–`2026-12-10`. That historical record does not supply the original bytes for this filesystem acceptance. Provide that exact CSV (or identify its current path) and confirm the export date window, geography and property if they differ. No CSV was fabricated. |
| A07 — YouTube import, dedup and readback | BLOCKED_OWNER_INPUT | Without the original CSV, import provenance, row-level deduplication, idempotent re-import, invalid-file behavior, reload and filesystem readback cannot be verified. Existing parser/import implementation and prior focused tests were not changed or repeated. No native picker was opened and no import was attempted. CSV import remains distinct from automatic LIVE API Fetch. |
| A08 — Wikimedia LIVE provider execution | PASS | Reused native T07 LIVE Fetch `92eac6d33627ec6feb0f250ed95ca86f` in workspace `dbd116634c1b4bfc89c3bd38304eb4ac`: Wikimedia source status `SUCCESS`, HTTP 200, one provider request, 1,000 provider-returned/accepted records, zero rejected or storage-omitted records. This source-specific evidence is separate from the overall run's Google `PARTIAL` status. |
| A09 — Wikimedia scope, metrics and persistence | PASS | T07 filesystem readback verified the snapshot hash and 1,000 source-observation hashes; all 1,000 `(project, article, observation_date)` identities are unique. The API request contract and parser enforce `/top-per-country/US/all-access`, response `country=US`, `access=all-access`, and a date-keyed daily window; each row retains its Wikimedia project (for example, `en.wikipedia`). Collection time was `2026-12-15T03:53:59.698Z`, observation date `2026-12-13`, metric `views_ceil`, unit `approx_pageviews_upper_bound`, flags `TOP_LIST_ONLY` and `VIEWS_APPROXIMATE`. Repeated titles across projects share a keyword where appropriate while retaining distinct project/article observations. Target run `079761…` also has a 1,000-record Wikimedia cached delivery, displayed as cached in Sources and Run Detail, not as a new provider request. Pageviews are not Google search volume or purchase demand. |
| A10 — Focused regression, report and checkpoint | PASS | Frontend capability/history focused tests: 5/5. Backend local capability/runtime focused tests: 2/2. Ruff on changed backend files: PASS. CDP Sources/status/history, VI/EN, 390px overflow, backend lifecycle and reload/readback passed. The remaining G03/G04 checks were reused without full regression. Report and tracker are committed and the unique checkpoint tag is pushed; no branch push or deployment. |

## Changes made for the Sources read-path regression

The database-free runtime's `/api/v1/local-workspace/capabilities` reported that the guarded LIVE Fetch composition was available, while `/api/v1/capabilities` hard-coded every source as `BLOCKED` and `LOCAL_WORKSPACE_FETCH_DISABLED`. Consequently the Sources page placed Google Trends and Wikimedia under “Locked” despite enabled Fetch operations. The capability response now reflects the actual guarded local composition and preserves the source registry's local-verification status.

Workspace summaries already contain committed per-source Fetch manifests, but Sources displayed only the capability endpoint's null `last_saved_fetch`. The frontend now resolves the most recent manifest entry per source and displays its status/count/time. BigQuery `cache_hit` is shown in its own translated field, separate from LIVE provider delivery; Wikimedia's zero-request cache delivery is separately labeled. Neither is converted into the other. After restart/reload, CDP displayed Google Trends `Succeeded · 50 records` and Wikimedia `Succeeded · 1,000 records · cached delivery`, alongside workspace source metrics and modes.

Focused checks: `Backend/.venv/Scripts/python.exe -m pytest tests/test_local_workspace_app.py::test_local_source_capabilities_reflect_the_guarded_live_composition tests/test_local_workspace_app.py::test_local_workspace_entrypoint_serves_ui_without_composing_legacy_stores -q` — 2 passed; `Backend/.venv/Scripts/ruff.exe check app/local_workspace_main.py app/sources/catalog.py tests/test_local_workspace_app.py` — passed; `node --test Frontend/tests/capability-stale-state.test.mjs` — 5/5 passed. The first focused backend run exposed a test-fixture timing issue (the app lifespan cleared the injected fake); the fixture was moved inside the active test client and the two relevant tests then passed. One existing Starlette/httpx deprecation warning remains. Other tests were not repeated because their implementation was unchanged.

## Provider quota owner action

Google documents that BigQuery quotas are generally project-specific and can be inspected in Cloud Console or with Cloud CLI; `gcloud beta quotas info list` lists quota information for the chosen project. On the machine with the correct existing Google identity, select/confirm the authorized project and run:

```powershell
gcloud beta quotas info list --service=bigquery.googleapis.com --project=PROJECT_ID --format=json
```

The Cloud CLI project field was unset during this checkpoint. This read must report the actual project identifier and relevant quota metrics/dimensions. Project quota settings still do not prove billed bytes or actual cost; inspect billing/job metadata separately if that billing evidence is required. ([BigQuery quotas and limits](https://docs.cloud.google.com/bigquery/quotas); [Cloud CLI quota info](https://docs.cloud.google.com/sdk/gcloud/reference/beta/quotas/info/list), documentation checked 2026-12-16.)

Wikimedia's official [Country data notes](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/concepts/country-data.html) describe country-data publication limits. TrendScout's endpoint, parser constraints and metric contract remain source-specific; a US country filter does not prove readers' purchase intent or US residency.

## Final disposition

T19 remains `MANUAL_VERIFICATION_PENDING` solely because project quota could not be read. T20 is `PASS` on the existing persisted LIVE RSS result with provider-time limitations explicitly retained. T23 remains `BLOCKED_OWNER_INPUT` until the original provider CSV is available for import/readback. T24 is `PASS` using the accepted T07 LIVE provider request and its filesystem evidence plus the Target's separately labelled cached delivery. These blockers do not invalidate the independent passed gates.

G02 A06/T12 remains `BLOCKED_EXTERNAL`. Product Ideas = 0 is preserved as the valid current business state; no AI call was made. No provider Fetch, ENV inspection, workspace write, generation deletion, database work, Chrome restart, deployment or branch push occurred in G05. The local backend was restarted once through `start.ps1` to apply the capability fix. No G06 work was started.
