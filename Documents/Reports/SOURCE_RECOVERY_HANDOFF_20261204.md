# TrendScout Source Recovery & AI Business Pipeline — Handoff

**Snapshot:** 2026-12-04, 03:02 ICT
**Goal status:** Incomplete; P1 passes, P2–P4 are partial or blocked, P5–P7 are not complete, and P8 is partial.
**Application code:** `d5e4a44af0365f74000ca728f01df060ba0feffb`, pushed to `origin/main`.
**Handoff report:** this file; committed to `main` after the application release.
**Production:** Vercel deployment `dpl_9WsJxBXGkZdYcFJ96ppsD3Yv63Gz`, READY, production aliases assigned.

## Summary

The Prisma Postgres cutover is serving the same fresh-start database locally and in Vercel. Production API routing, database availability, AI configuration and health checks return real JSON. A bilingual dashboard label bug was fixed and deployed. Bing recovery code now preserves verified receipts and skips a candidate whose provider outcome is unknown.

The end-to-end business pipeline is not complete. Live Fetch is currently disabled by unknown provider quota status. Bing continuation is also blocked locally by an operational-policy mismatch. AI classification hit a provider rate limit at 0/200 and was not retried. Google discovery has no historical timeline path in the installed adapter, so no compatible baseline can be created from the current integration. No Collections, Top Hot ranking, product analysis or AI report was generated.

No database was created, dropped, reset or imported from Neon. This handoff step launched no additional Fetch or AI work. No subscription was purchased.

## Acceptance by phase

| Phase | State | Evidence and remaining work |
|---|---|---|
| P1 Production API routing | **PASS** | Production `/api/v1/runtime`, `/api/v1/capabilities`, and `/api/health` return HTTP 200 JSON. Runtime reports PostgreSQL `AVAILABLE` and AI `CONFIGURED`. Current deployment is READY. |
| P2 Bing recovery | **PARTIAL / BLOCKED** | Parent `ed5470976430368c2126a03581629d6e` is `PARTIAL` (`JOB_DEADLINE_EXPIRED`): 14 Bing reservations, 13 verified checkpoint receipts, one ambiguous outcome (`c260e39153b7720fa796c80e7e58ea2760bae40011cd255abba89d60e58adfff`). The archive was saved with digest `e0fcfe7950c9f349e8ae8d21641b5c4ada3412ad2a0833696ff346aff3e32b84`; checkpoint revision 13. No unknown-outcome candidate was retried. A recovery child was not created because local PostgreSQL operational policy does not match current approval settings; Production also has Fetch blocked by `QUOTA_UNKNOWN`. |
| P3 Google and source algorithms | **PARTIAL / BLOCKED** | 488 Google candidates and 3 SerpApi requests are saved. Evidence identifies `SERPAPI_TRENDING_NOW`; the current adapter provides a 24-hour Trending Now view and present-time RSS, not a historical timeline endpoint. Data carries `NO_COMPATIBLE_BASELINE`. Google source-specific algorithm results: 0. No baseline or growth was fabricated. |
| P4 AI classification | **BLOCKED** | Job `ai_7129b638ec754a22bc9d32999712c52c` is `DEFERRED`, 0/200, `AI_RATE_LIMITED`, with two provider attempts and no `retry_at`. The oversized 850-ID request was rejected before job creation. Other chunks were not started. |
| P5 Collections | **NOT COMPLETE** | No valid AI classification exists to drive Collection matching, creation, membership or readback. Dashboard taxonomy topic groups are not evidence of user/AI Collections; the current counts show 0 automatically created and 0 user-created Collections. |
| P6 Top Hot | **NOT COMPLETE** | No valid Collection-scoped ranking was generated or read back. Do not use AI in place of ranking or infer metrics from incompatible source signals. |
| P7 Product analysis and report | **NOT COMPLETE** | No Top Hot input; product opportunities and saved AI reports remain empty. Reports screen shows 0 saved reports. |
| P8 Dashboard and E2E | **PARTIAL** | Local real-data pages were opened for Overview, Keywords, Collections, Products, Sources, Run History, Reports and Algorithms. At 390×844, Overview, Sources, Collections, Products, Run History and Reports had no document/body horizontal overflow. VI/EN and Light/Dark persisted after reload. Browser console reported 0 errors. Top Hot and all data-dependent workflows are not end-to-end complete. |

## Prisma configuration and database evidence

- Vercel Marketplace integration exposes `DATABASE_URL_POOLED` (pooled), `DATABASE_URL` (direct), `POSTGRES_URL`, and `PRISMA_DATABASE_URL`. The resolver change already on `main` accepts the Prisma and legacy Neon naming conventions without hardcoded connection strings.
- Vercel reports all four database variables as integration-store secrets. They were not edited. The project-managed model variables were updated separately as described below.
- Local `.env` uses the same Prisma database. Previous direct/pooled connection and identity checks, migrations 1–21 and `trendscout` schema initialization passed. Post-deploy Production runtime still reports the shared dataset: 1,420 keyword records and 30,911,635 bytes. This matches the local runtime readback.
- Production `/api/v1/runtime`: PostgreSQL `AVAILABLE`; database integrity is `NOT_CHECKED` by this endpoint. Production `/api/health`: `{"status":"ok"}`.
- No Prisma migration was needed for this recovery commit; migration state remains 1–21.

## AI configuration and quota

- Production initially reported `particle-ai/particle-1:free`, contrary to the goal’s Groq model contract. The two **project-managed, plain model ID** variables `TRENDSCOUT_AI_COLLECTION_MODEL` and `TRENDSCOUT_AI_RECOMMENDATION_MODEL` were changed to `openai/gpt-oss-20b`. Existing Groq and Cloudflare credentials were not read or changed. The Cloudflare fallback remains `@cf/openai/gpt-oss-20b` through the existing runtime configuration.
- A new production deployment was created after that model change. Production runtime now reports provider `GroqCloud`, fallback `Cloudflare Workers AI`, and both model fields as `openai/gpt-oss-20b`. No production inference was run because provider quota is unknown and the classification attempt already rate-limited.
- PUBLIC_DATA policy remains restricted to Wikimedia for AI classification. Earlier eligibility scan found 850 Wikimedia records with `UNKNOWN` classification status. No Google/Bing/YouTube allowlist expansion was made.
- The 850-ID submission exceeded the API request body limit and was rejected without creating a job. A 200-ID job then deferred at 0/200; no blind retries were made.

## Data and provider usage

- Fresh-start PostgreSQL contains 1,420 unique keywords. Current UI shows 79 classified, 3 needing review and 1,338 unresolved (1,341 unclassified total).
- Wikimedia: 1,000 LIVE records fetched; 932 retained keyword records. The latest source evidence reports 1,000 records at 2026-12-03 18:10:20 UTC.
- YouTube: 50 video records from one `search.list`; stored as source evidence only. Provider quota is unknown. No repeat fetch was made.
- Google: 488 stored candidates; 3 SerpApi requests on the earlier run; historical baseline unavailable. SERP rank/provider-reported bucket is not treated as search volume or demand.
- Bing: 14 reservations in the expired parent; 13 candidate receipts are verified in checkpoint revision 13. Candidate 14 has unknown outcome and is deliberately excluded from retry. Bing evidence was not persisted into the latest dataset.
- Latest retained dataset id: `edbbe87b047b9dfd4fd4234d66cc63ae` (`PARTIAL`; source snapshot shows Wikimedia and YouTube; algorithm processing completed; AI model unavailable). The separate recovery request for parent `ed5470976430368c2126a03581629d6e` completed without producing Bing evidence.
- Production capabilities report `fetch_enabled=false`, `fetch_block_reason=QUOTA_UNKNOWN`, and cache-only read mode available. Provider quota status for Wikimedia, YouTube, Google and Bing is unknown. Google account-level status is not checked; SerpApi’s internal monthly counter reports 106/244 used, 138 remaining, with 89 requests/cost units unattributed. This is not proof of provider-account remaining quota.
- No AI token usage was established. No quota reset was assumed.

## Prisma plan and resource baseline

The authenticated Prisma Marketplace integration reports the active installation plan as **Free**:

- 100,000 database operations/month included.
- 2 GB database storage included.
- Usage at 2026-12-03 18:13:30 UTC: 12,367 operations (about 12.4% of the monthly included amount), 0 cost reported.
- Production database size: 30,911,635 bytes (about 0.03 GB of 2 GB).
- This corrects the previously assumed 200,000-operation limit. A prior project card showed 129.2K and remains unreconciled with the integration’s current-period billing meter; do not calculate remaining quota from that card.
- Previously supplied Vercel figures (Fluid Active CPU 2h12m/4h, Function Invocations 13K/1M) are historical and were not remeasured in this handoff.

### SQL operation risks

- `PostgresAtomicStateStore` stores operational state in JSON and performs read/modify/write transactions. Large states and repeated checkpoint rewrites can consume SQL operations and Fluid CPU even though database storage is small.
- AI classification checkpoints are durable but repeated batch/job reads and writes can become the primary operation risk when classification resumes. The failed job made only two provider attempts and processed zero records; no large benchmark was run.
- The dashboard has a summary cache, but bootstrap includes several data views and algorithm summaries. Repeated manual refreshes still create database reads; query count was not profiled in this run.
- Job polling is bounded and occurs only for active jobs. Current AI job is deferred, so no active polling loop should be running.
- Existing SQL bulk checkpoint and source-lineage optimizations remain in place. No new N+1 defect was established in this run. No before/after benchmark was performed, by design, on Prisma Free.

## UI observations

- Overview reports 1,050 provider records accepted, 1,420 unique keywords, 79 classified and 1,341 unclassified.
- Analysis shows Wikimedia 932 and Google 488 saved keywords; metrics are explicitly separated by source. Google has no source-compatible persisted algorithm result.
- Collections page displays topic taxonomy groups; it reports zero user-created and zero automatically created Collections. Do not mistake topic groups for AI Collections.
- Product page has no saved product opportunities. Reports page has 0 saved reports.
- Fixed dashboard localization defect: the “all available sources” option was left in Vietnamese after switching to English. It now relocalizes with the active locale; verified after reload locally and confirmed the deployed asset contains the fix.
- Browser preference persistence was tested in an isolated browser: English and Dark both survive reload. This did not change the owner’s normal browser profile.

## Regression and release results

- Backend Bing recovery tests: **25 passed** (`test_bing_pilot_recovery.py`, `test_bing_handler.py`).
- Frontend source selection and localization tests: **37 passed** (`fetch-source-selection.test.mjs`, `status-localization.test.mjs`).
- Ruff on changed backend modules/tests: **PASS**.
- `git diff --check`: **PASS**.
- Full regression suite: **not run**, per the Prisma Free/resource constraint.
- Commit `d5e4a44` is on `origin/main`; working tree was clean before deployment.
- Production deployment `dpl_9WsJxBXGkZdYcFJ96ppsD3Yv63Gz` is READY and aliases to `trend-scout-mu.vercel.app`, `trend-scout-rakoon1.vercel.app` and `trend-scout-git-main-rakoon1.vercel.app`.
- The later report-only push triggered deployment `dpl_6wrPMtbrzMmWMgXgntQ7QoFWWtRs`, which Vercel marked `CANCELED`; the latest READY production code deployment remains `dpl_9WsJxBXGkZdYcFJ96ppsD3Yv63Gz` at `d5e4a44`.
- After deployment, runtime, capabilities and health endpoints returned HTTP 200 JSON. Production database and model configuration match the stated Prisma/Groq/Cloudflare contract. Fetch and AI execution remain quota-gated.

## Remaining acceptance

1. Resolve local operational-policy mismatch without bypassing the fail-closed approval guard; then recover eligible Bing candidates using existing verified receipts and real provider quota.
2. Obtain a supported Google historical observation path or retain the explicit insufficient-baseline state. Current adapters do not provide that path.
3. Reconcile provider quota evidence for each live source. Production currently blocks Fetch because status is unknown.
4. Run the Wikimedia-only AI classification batch after provider Retry-After/admission permits it; inspect the numeric-claim validator only with source-backed inputs and preserve it.
5. Complete valid classification, Collection matching/creation, Top Hot, product analysis, persisted report and Prisma readback.
6. Finish UI E2E over generated business data, including job progress/recovery and all required screens.

Until these items pass, the overall goal must remain incomplete.

## Office machine transfer

- Portable objective: `TRENDSCOUT_SOURCE_RECOVERY_GOAL_OBJECTIVE.md`.
- Portable current state and next steps: `TRENDSCOUT_SOURCE_RECOVERY_CHECKPOINT.md`.
- The repository was clean at handoff start on `main`; the then-current local and remote SHA both matched `65a967b61df7a5609ad98730ae01f6dab594dce1`. The handoff package is pushed afterward; use `origin/main` HEAD on the office machine.
- Do not copy `.env` or secrets. Prisma data, the Bing archive/checkpoint and AI job remain in the shared Prisma database; this handoff made no database changes.
