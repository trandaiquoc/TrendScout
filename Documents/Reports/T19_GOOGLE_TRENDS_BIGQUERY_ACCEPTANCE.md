# T19 — Google Trends BigQuery LIVE Evidence

**Status:** `MANUAL_VERIFICATION_PENDING` (project quota read remains blocked)
**Date:** 2026-12-16
**Run:** `7c66079da27688c1e1c1a74f991c92b0`
**Configured workspace:** existing T10 Target, ID `c96bc9af2bf6465aa06587c183bb7859`

## Scope and provider result

The run used `BIGQUERY_ONLY`. It did not request Google Trends RSS or Wikimedia. The configured primary workspace was preserved and no folder picker was used.

- Provider: Google Trends BigQuery; result `SUCCESS`; 3 provider requests.
- Datasets: `google_trends_top_terms` and `google_trends_top_rising_terms`.
- Provider query response: 13,100 rows received; 10,485,760 bytes processed; `cache_hit=true` in provider metadata. This is a successful cached provider response, not evidence of an uncached or billed execution.
- Each dataset reported 25 unique terms and coverage over 210 US Designated Market Areas (DMAs). The run metadata showed 5,250 current DMA records and 1,375,500 represented provider rows per dataset.
- Refresh date: `2026-12-14`; latest observation week: `2026-12-13`.
- Persisted output: 50 records received and retained, with Fetch receipt, source snapshot and per-keyword observations.
- Data mode: `LIVE`.

Google describes the public Trends dataset as top and rising search terms with historical data across US DMAs. These are relative search signals and rankings, not search volume or purchase demand ([Google Cloud dataset overview](https://cloud.google.com/datasets)).

## Checkpoint integrity and readback

The source checkpoint completed with `snapshot_storage=EXTERNAL_RECORDS`. Its 50-record snapshot was stored in five chunks totaling 7,037,015 raw bytes. The checkpoint retention deadline was `2026-12-16T02:46:50.615415+00:00`.

Readback verified the chunk payloads, per-chunk checksums, full serialized snapshot, source checkpoint digest and manifest checksum:

- Manifest SHA-256: `3b30b652000d34c01c97254efb185f1272aa70f5682d5146981c277e56d68044`
- Source snapshot ID: `snapshot-7c66079da27688c1e1c1a74f991c92b0-google_trends_bulk`
- Fetch receipt ID: `7c66079da27688c1e1c1a74f991c92b0`

The workspace Fetch run, snapshot, all 50 retained results and linked source observations were read back from the existing workspace. No existing generation was removed.

## Quota and remaining acceptance

The application’s local operational ledger recorded 2 daily requests/cost units out of its configured limit of 10 and 4 monthly out of 300. This includes the previous failed attempt and the successful run; counters were not reset. The external Google Cloud project quota was not exposed by the provider response or local capability endpoint and remains `UNKNOWN`. Project quota settings must be independently visible to fully satisfy the quota criterion ([BigQuery quotas and limits](https://docs.cloud.google.com/bigquery/quotas)).

T18 passed at the G04 checkpoint. The remaining T19 criterion is read-only verification of the Google Cloud project quota; this report's LIVE, persistence and checkpoint evidence is reusable for G05.

## G05 quota verification update (2026-12-16)

`gcloud` is installed, but `gcloud config get-value project --quiet` returned `(unset)`. No quota query was sent because the existing Cloud CLI configuration did not identify a project. No `.env` values or credential contents were inspected. Project quota remains `UNKNOWN`; the application's local ledger does not substitute for it. After selecting the authorized project, the owner can read quota metadata with:

```powershell
gcloud beta quotas info list --service=bigquery.googleapis.com --project=PROJECT_ID --format=json
```

This quota metadata does not establish billed bytes or actual cost. Google documents project-level BigQuery quota behavior and the Cloud CLI list command ([BigQuery quotas](https://docs.cloud.google.com/bigquery/quotas); [gcloud quota info list](https://docs.cloud.google.com/sdk/gcloud/reference/beta/quotas/info/list), checked 2026-12-16). T19 remains pending only on A02; no BigQuery Fetch was repeated.

## Related G02 use

The LIVE keyword `palo santo` was selected as a product-material candidate with a plausible relationship to incense/home fragrance. The record’s Google Trends evidence indicates relative search interest, not buying behavior. It was sent only through the fields allowed by the existing `PUBLIC_DATA` transfer policy. The classification and recommendation outcomes are documented in [G02 AI acceptance](G02_AI_PRODUCT_IDEAS_ACCEPTANCE.md). No recommendation was saved because the provider output failed application validation.
