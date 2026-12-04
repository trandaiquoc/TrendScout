# TrendScout Source Recovery — Portable Checkpoint

**Checkpoint date:** 2026-12-04 (Asia/Ho_Chi_Minh)
**Goal state:** Incomplete. This checkpoint reflects the office-machine continuation; use the current status below rather than the earlier machine-transfer snapshot.
**Canonical objective:** [TRENDSCOUT_SOURCE_RECOVERY_GOAL_OBJECTIVE.md](TRENDSCOUT_SOURCE_RECOVERY_GOAL_OBJECTIVE.md)
**Detailed evidence:** [SOURCE_RECOVERY_HANDOFF_20261204.md](SOURCE_RECOVERY_HANDOFF_20261204.md)

## Current acceptance snapshot

| Gate | State | Evidence / limitation |
|---|---|---|
| P1 Production API routing | **PASS** | Previously verified production runtime/capabilities/health HTTP 200; no deployment performed in this continuation. |
| P2 Bing recovery | **PARTIAL** | 50 verified Bing receipts are persisted and read back with 50 keyword-lineage links. The original ambiguous candidate (`c260e39153b7720fa796c80e7e58ea2760bae40011cd255abba89d60e58adfff`) remains excluded; 437 of 488 candidates remain pending. Child `f37a7eec1c6e9ab10b40a8e66db58e09` has `expires_at=2026-12-04T04:06:28.960971Z`, which is past; the read-only DB record still stores `state=QUEUED`. No replacement child or provider request was started. |
| P3 Google historical baseline | **PASS (ingestion/persistence)** | Historical `TIMESERIES` data is stored for the 488 saved candidates: 25,599 observations across 483 candidates and 488 versioned results (302 available, 186 insufficient). Five candidates returned no usable timeline and remain insufficient. This is normalized Google interest, not search volume or proof of US audience. |
| P4 AI classification | **PASS (Collection classification coverage)** | Fresh authenticated GET confirms all five existing `classify_keyword_ids` jobs are `COMPLETED`, with 850/850 inputs processed, 0 skipped, durable results available, and no resumable jobs. Results contain 240 persisted Collection assignments and 610 explicit unassigned outcomes. Dashboard topic-taxonomy counts (79 `CLASSIFIED`, 3 `REVIEW`, 1,338 `UNKNOWN`/insufficient) are separate and do not measure this AI-to-Collection coverage gate. |
| P5 Collections and memberships | **PASS** | AI collection membership state persisted; 102 active AI Collections were available to Top Hot readback. Existing approval and user-protection rules were preserved. |
| P6 Top Hot | **PASS (with insufficiency visible)** | Persisted/read back 31 available and 71 insufficient Collection cohorts; 398 keywords were rankable. Trend status remains `INSUFFICIENT_BASELINE`. |
| P7 Product analysis/report | **PARTIAL** | Five prior completed jobs processed 22 unique inputs with zero recommendations. One bounded Christmas/Wikimedia hypothesis attempt was then submitted; job `ai_3b013f3d9e4d40cebd60c97f67eddc30` returned `INVALID_OUTPUT` at 0/1 because the consumer segment lacked the validator's explicit unvalidated-hypothesis marker. No Product Opportunity was saved and no retry was made. The only evidence was one US-country Wikipedia pageview upper-bound observation (4,300) on 2026-12-01; growth baseline is insufficient and this is not purchase demand or proven US audience. Prompt v8 now states the required label; local tests pass, but the patch is not yet deployed. Google/Bing remain excluded from AI pending user's source-transfer decision. |
| P8 Dashboard E2E | **PARTIAL** | User-authenticated Chrome DevTools on port 9223 accessed the supplied Vercel dashboard using web tooling only. Read-only routes verified Runs, Reports, Algorithms, Overview, Collections, and Products. Reports and Algorithms returned HTTP 200 after polling; Products showed no saved ideas. The separate single AI POST is described under P7 and was the only inference submission; no Fetch or provider search was made. Full product/report persistence and resulting business-data E2E remain incomplete. |
| Regression | **PARTIAL** | Before the prompt v8 change, `verify_offline_readiness.ps1` completed 8/8. After the change, `tests/test_ai_engine.py` passed (84 tests, 8 subtests) and Ruff passed on the four changed Python files. The complete offline readiness suite has not yet been rerun. PostgreSQL integration tests require `TRENDSCOUT_TEST_POSTGRES_URL`, which is not configured; production DB was not used for tests. |

## Repository handoff

### 2026-12-04 product-analysis prompt diagnosis

- Read-only production evidence showed one eligible `Christmas` Wikimedia keyword (`eb0ce13d96c268a24fbce0f1a8bfd2ded3efe1f5a41b13197e1a56d722435bda`) with one country-scoped `en.wikipedia` record: 4,300 approximate pageviews upper bound for 2026-12-01. Its observed-volume rank was 706 (~21.5 percentile); growth is `INSUFFICIENT_DATA`. Country scope is not evidence of US authorship, readership or demand.
- One authorized bounded AI recommendation POST used this input only, with no Fetch or provider search. Job `ai_3b013f3d9e4d40cebd60c97f67eddc30` returned HTTP 200 but `INVALID_OUTPUT`, 0/1, with application validation reason `UNSUPPORTED_COMMERCIAL_CLAIM` on `recommendations[0].consumer_segment`; expected `research_segment_must_be_labeled_as_unvalidated`. No recommendation or product was persisted; no retry was made.
- Local fix bumps recommendation prompt to v8 and explicitly requires the consumer segment to begin `Unvalidated research hypothesis:` or use an accepted unvalidated marker. Validator remains unchanged. `tests/test_ai_engine.py` passes 84 tests + 8 subtests; Ruff passes. The patch is not deployed yet.
- Five prior recommendation jobs did not include Christmas or Super Bowl LXI; those were separate from this sixth targeted attempt. Only Wikimedia remains eligible for AI. Google/Bing source-transfer decision is pending from the user.

### 2026-12-04 authenticated web continuation

- The user provided `https://trend-scout-mu.vercel.app/`, confirmed they were logged in, and explicitly requested web access instead of Computer Use. Chrome DevTools at `127.0.0.1:9223` returned the existing authenticated TrendScout tab; all actions were DOM reads or GET requests.
- Fresh production `/api/v1/ai/jobs?task=classification&limit=20` returned HTTP 200: five jobs, all `COMPLETED`, 850/850 processed, 0 skipped, durable results available, and no resumable work. Their result summaries report 240 Collection assignments and 610 unassigned outcomes. This satisfies the objective's AI Classification → Collection coverage gate; unassigned remains an explicit outcome rather than a fabricated membership.
- Overview/Collections topic-taxonomy counters remain 79 `CLASSIFIED`, 3 `REVIEW`, and 1,338 `UNKNOWN`/insufficient. These belong to a separate `classification_results` metric and are not a contradictory readback of AI-to-Collection job coverage.
- Run history rendered two recent partial Fetches. Reports and Algorithms stayed on loading after backend connection; run detail also stayed loading. These views are not E2E-verified. This continuation initiated no Fetch, AI inference, POST, or data mutation.
- Polling those same in-flight GETs showed they eventually returned HTTP 200: Reports listed five completed recommendation jobs, each with zero recommendations; opening one report returned HTTP 200 and showed its Cloudflare Workers AI model, prompt/policy version, and explicit no-hypothesis result. Algorithms returned HTTP 200 with 1,836 completed descriptive results and 1,864 insufficient growth results; no compatible historical baseline was hidden. Run detail returned HTTP 200. The pages are therefore verified for read/display behavior, while the full business flow remains incomplete.
- Production `/api/v1/ai/capabilities` returned HTTP 200: AI enabled, storage available, no current `provider_retry_at`, `provider_quota_status=UNKNOWN`, app-tracked usage 214/day and 0/minute (tracking only, no configured limit), and the sole eligible PUBLIC_DATA source is Wikimedia Pageviews. This does not prove provider quota availability. The 01:11 Fetch's Collection job GET returned `MODEL_UNAVAILABLE` / `MODEL_INFERENCE_DEFERRED`, zero AI jobs, and `retry_available=false`. Source code has this deferred branch before job creation when processing is cache-only or AI inference is disabled; the endpoint does not expose which flag applied, so do not attribute it to provider rate limiting.
- A fresh read-only SerpApi Account API query at 2026-12-04 05:01 UTC returned an active Free Plan, 240/250 monthly searches used, 10 remaining, 0 searches in the current/last hour, renewal 2026-12-11. The provider states Account API reads are free and excluded from monthly search usage ([official Account API docs](https://serpapi.com/account-api), accessed 2026-12-04). No Bing/Google search was made; keep the remaining shared quota reserved until a higher-value request plan exists.
- Do not repeat or reuse any browser authentication cookie. No request headers were inspected during this continuation.

- Handoff began from clean `main` at `65a967b61df7a5609ad98730ae01f6dab594dce1`; `origin/main` matched that SHA.
- Application changes are in `d5e4a44af0365f74000ca728f01df060ba0feffb`; recovery implementation, tests and English source-filter localization fix are pushed.
- Office-machine continuation commits `8deec3fd1938ea0dec24d3bbad3287d227fd6c90` and `d7bdd96e68052a5b73192aa3a5b9a0c8389b9f72` and recovery fix `1b1ec9d9cae8d4b50ce789a2286d497a3c4ffa09` are pushed to `origin/main`; remote HEAD was verified to match. This follow-up only updates handoff documentation; no deployment is part of this change.
- The detailed handoff report and prior docs-only pushes are also on `origin/main`. Vercel canceled the docs-only deployments; production remains on the READY application deployment `dpl_9WsJxBXGkZdYcFJ96ppsD3Yv63Gz` for code commit `d5e4a44`.
- This continuation persisted 50 validated Bing receipts, kept the one unknown outcome excluded, and added checkpoint recovery support for archived and newly seeded checkpoints whose receipt records are externalized in the shared payload store.
- `.env` and provider credentials are intentionally not copied. On the office machine, use its private environment configuration and verify it resolves to the same Prisma database; never commit it.
- Prisma rows, the Bing archive/checkpoint, AI job and provider receipts are durable in the shared Prisma database. No database export or Neon import was made.

## Earlier machine-transfer snapshot (superseded by the current acceptance snapshot above)

| Gate | State | Portable summary |
|---|---|---|
| P1 Production API routing | **PASS** | Production runtime, capabilities and health returned HTTP 200 JSON. PostgreSQL `AVAILABLE`, AI `CONFIGURED`. |
| P2 Bing recovery | **PARTIAL / BLOCKED** | Parent job expired; 13 verified candidate receipts retained; one ambiguous outcome must not be retried. Local policy mismatch and Production `QUOTA_UNKNOWN` prevent LIVE continuation. |
| P3 Google/source algorithms | **PARTIAL / BLOCKED** | 488 candidates saved, but adapter exposes current Trending Now (24-hour) and RSS, not a historical timeline. `NO_COMPATIBLE_BASELINE`; no fabricated growth. |
| P4 AI classification | **BLOCKED** | Job deferred at 0/200 after rate limiting. Retry time absent; no blind resume. Wikimedia remains the only allowed PUBLIC_DATA classification source. |
| P5 Collections | **NOT COMPLETE** | No valid AI classification to create/match Collections. Topic taxonomy groups are not Collections. |
| P6 Top Hot | **NOT COMPLETE** | Requires valid Collection-scoped ranking and compatible evidence. |
| P7 Product analysis/report | **NOT COMPLETE** | No Top Hot input; no saved product ideas or reports. |
| P8 Dashboard/E2E | **PARTIAL** | Main pages opened with real data; VI/EN and Light/Dark survived reload. No horizontal overflow at 390×844 on checked pages. Business-data E2E remains pending. |

## Durable data and job pointers

- Prisma PostgreSQL 17.2; schema `trendscout`; migrations 1–21 were previously verified PASS. Current runtime shows 1,420 keywords and 30,911,635 bytes. No migration was needed for the handoff commit.
- Initial handoff dataset ID: `edbbe87b047b9dfd4fd4234d66cc63ae`, PARTIAL. At that snapshot the UI showed 1,420 keywords: 79 classified, 3 needing review, 1,338 unresolved; Wikimedia retained 932 keywords, Google had 488 candidates and YouTube had 50 videos. Bing evidence was not yet persisted at that time; see the current child readback below.
- Bing parent job: `ed5470976430368c2126a03581629d6e`, status PARTIAL, reason `JOB_DEADLINE_EXPIRED`.
  - Parent reservations: 17 total (14 Bing and 3 Google).
  - Bing checkpoint revision 13; 13 verified records and 13 completed candidate IDs.
  - Fourteenth Bing candidate has unknown provider outcome: `c260e39153b7720fa796c80e7e58ea2760bae40011cd255abba89d60e58adfff`. Never retry without authoritative proof it was not submitted and without a valid quota window.
  - Durable archive digest: `e0fcfe7950c9f349e8ae8d21641b5c4ada3412ad2a0833696ff346aff3e32b84`.
- Bing recovery child: `e19b3620774d2b6deb7bb54f1a8ea6fd`, checkpoint has 14 VERIFIED receipts, 1 `unknown_outcome_candidate_id`, 473 pending candidates, and 15 provider requests recorded (the unknown request remains excluded). Fourteen corresponding `keywords.evidence.bing_verification` objects and source-evidence lineage rows were read back from PostgreSQL.
- Wikimedia AI classification completed for all 850 eligible records across five saved jobs. The original deferred job and continuation jobs are durable; no Wikimedia fetch was repeated.

## Configuration and quota evidence

- Vercel Production model IDs were corrected to `openai/gpt-oss-20b` for classification and recommendations. Runtime reported GroqCloud primary and Cloudflare Workers AI fallback (`@cf/openai/gpt-oss-20b`). Credentials were preserved.
- Vercel Marketplace owns `DATABASE_URL_POOLED`, `DATABASE_URL`, `POSTGRES_URL`, and `PRISMA_DATABASE_URL`; these were not modified. The shared resolver supports pooled/direct naming for Prisma and legacy Neon conventions.
- Actual Prisma Marketplace Free plan: **100,000 operations/month**, **2 GB** included storage. Last usage returned: 12,367 operations at 2026-12-03 18:13:30 UTC; prior project-card figure 129.2K remains unreconciled. Do not assume a remaining quota from the stale card. Current DB size is about 0.03 GB.
- SerpApi Account API read at 2026-12-04 03:59:23 UTC: 10 monthly/total searches remaining, 240 month-to-date searches, 35/250 current-hour searches; renewal 2026-12-11. The latest Bing block stopped with 10 searches reserved. No further search is planned in this continuation.
- YouTube and AI provider quotas remain UNKNOWN. Production capabilities currently block Fetch with `QUOTA_UNKNOWN`; no quota reset is assumed.

## Immediate next actions

1. Keep the ambiguous Bing candidate excluded. Child `f37a7eec1c6e9ab10b40a8e66db58e09` is past its recorded expiry (`2026-12-04T04:06:28.960971Z`); its stored state remains `QUEUED`. There are 50 VERIFIED receipts, one unknown outcome, and 437 pending candidates. The last account read showed 10 remaining; take a fresh account snapshot and preserve other SerpApi use before considering any future request.
2. Keep product recommendations empty until a supported source cohort and evidence allow valid product hypotheses; do not weaken the validator or infer product demand from person/media topics. All 31 available Top Hot cohorts currently use Wikimedia pageviews from `en.wikipedia`; five completed recommendation jobs processed 22 unique inputs and saved zero ideas.
3. Complete Dashboard E2E through web access only, per the user's instruction. Ordinary web access cannot reach the supplied Vercel URL; use authenticated Vercel MCP only if the user authorizes its temporary share link. The local backend was stopped after a read-only runtime probe. Do not use Computer Use.
4. Recovery code commit `1b1ec9d9cae8d4b50ce789a2286d497a3c4ffa09` is already pushed and verified on `origin/main`. This follow-up is documentation-only; keep the goal incomplete until the remaining acceptance work is resolved. No force push.

## Handoff limits

This checkpoint does not claim the goal is complete. The continuation used 98 Google historical search requests and 36 additional successful Bing candidate requests after the original checkpoint; total Bing provider requests recorded are 51, comprising 50 verified receipts and one original unknown outcome. SerpApi showed 10 searches remaining after the Bing block. No Wikimedia/YouTube Fetch or AI inference was repeated. The user requested web access instead of Computer Use; ordinary web access cannot reach the supplied Vercel URL, and authenticated Vercel MCP fetch awaits authorization to create or use a temporary share link. No deployment was performed.
