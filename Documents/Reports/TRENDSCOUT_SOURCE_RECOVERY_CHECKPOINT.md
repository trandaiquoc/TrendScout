# TrendScout Source Recovery — Portable Checkpoint

**Checkpoint date:** 2026-12-04 (Asia/Ho_Chi_Minh)
**Goal state:** Incomplete. This checkpoint reflects the office-machine continuation; use the current status below rather than the earlier machine-transfer snapshot.
**Canonical objective:** [TRENDSCOUT_SOURCE_RECOVERY_GOAL_OBJECTIVE.md](TRENDSCOUT_SOURCE_RECOVERY_GOAL_OBJECTIVE.md)
**Detailed evidence:** [SOURCE_RECOVERY_HANDOFF_20261204.md](SOURCE_RECOVERY_HANDOFF_20261204.md)

## Current acceptance snapshot

| Gate | State | Evidence / limitation |
|---|---|---|
| P1 Production API routing | **PASS** | The recovery fix commit `106142f` is deployed READY as `dpl_FGbaHyvirJkgxxTZVW4JBwnPe6FL` and includes alias `trend-scout-mu.vercel.app`. Authenticated Chrome DevTools GETs returned HTTP 200 for `/api/health` and `/api/v1/ai/capabilities`; the latter reports storage available, no Retry-After, and provider quota status UNKNOWN. The prior capability read confirmed the task-scoped SERP policy. |
| P2 Bing recovery | **PARTIAL** | Expired child `f37a7eec1c6e9ab10b40a8e66db58e09` is archived. Recovery child `4d75b741bcbc69bcc2d66ee36d1fff10` expired at `2026-12-04T07:04:44.543473Z` and was archived before pruning (digest `6d51d856bf12b1037e4b83e93460a57e2c9d349f6cafb646faeda40ab2f60c21`). Its checkpoint revision 1 preserves 50 verified receipts, excludes the original ambiguous candidate (`c260e39153b7720fa796c80e7e58ea2760bae40011cd255abba89d60e58adfff`), and leaves 437 pending of 488. A read-only production-data check using the actual PostgreSQL candidate loader rebuilt all 50 receipt records in the saved order; their IDs matched the checkpoint exactly. SerpApi Account API reported 10 monthly searches remaining, but the local Bing daily allocation has 0 remaining; no new Bing search was sent. Deployed code enforces a persisted 9-request campaign cap and a 3-request UTC-day cap. Resume after the quota resets; live Bing recovery and the campaign-wide remaining budget are still unverified. |
| P3 Google historical baseline | **PASS (ingestion/persistence)** | Historical `TIMESERIES` data is stored for the 488 saved candidates: 25,599 observations across 483 candidates and 488 versioned results (302 available, 186 insufficient). Five candidates returned no usable timeline and remain insufficient. This is normalized Google interest, not search volume or proof of US audience. |
| P4 AI classification | **PASS (Collection classification coverage)** | Fresh authenticated GET confirms all five existing `classify_keyword_ids` jobs are `COMPLETED`, with 850/850 inputs processed, 0 skipped, durable results available, and no resumable jobs. Results contain 240 persisted Collection assignments and 610 explicit unassigned outcomes. Dashboard topic-taxonomy counts (79 `CLASSIFIED`, 3 `REVIEW`, 1,338 `UNKNOWN`/insufficient) are separate and do not measure this AI-to-Collection coverage gate. |
| P5 Collections and memberships | **PASS** | AI collection membership state persisted; 102 active AI Collections were available to Top Hot readback. Existing approval and user-protection rules were preserved. |
| P6 Top Hot | **PASS (with insufficiency visible)** | Persisted/read back 31 available and 71 insufficient Collection cohorts; 398 keywords were rankable. Trend status remains `INSUFFICIENT_BASELINE`. |
| P7 Product analysis/report | **PASS (bounded Top Hot input)** | Top Hot Movies ranked `Star Wars: Starfighter` first with one US-scoped Wikimedia Pageviews upper-bound snapshot (54,700 for 2026-12-01); this is attention, not purchase demand, and its growth baseline remains insufficient. Recommendation job `ai_4c96c553b52b49d9b3b73d12a977840e` completed 1/1, one provider request, and persisted report/evidence lineage. Product Idea `173c173950d5426682904411d3214334` is `NEEDS_REVIEW`; saved rationale explicitly distinguishes attention from fan purchase intent, and flags licensing, demand, unit economics and small-parts safety research. |
| P8 Dashboard E2E | **PASS (bounded business flow)** | Chrome DevTools on port 9223 displayed the completed report and the saved Starfighter idea in Products, including the evidence link and edited caveats. A read-only PostgreSQL transaction confirmed the completed job, recommendation, idea status, source reference and shared evidence ID. Product generation was a single authorized API submission; no Fetch or provider search was run for this flow. |
| Regression | **PARTIAL** | The task-scoped SERP policy passed `tests/test_ai_engine.py` (87 tests, 8 subtests). The expired-checkpoint fallback and quota guard passed all 8 `tests/test_bing_pilot_recovery.py` tests; Ruff and `git diff --check` pass. Full offline readiness is deferred until the remaining Bing quota-window work and final acceptance. PostgreSQL integration tests require `TRENDSCOUT_TEST_POSTGRES_URL`, which is not configured. |

## Repository handoff

### 2026-12-04 product-analysis prompt diagnosis

- Read-only production evidence showed one eligible `Christmas` Wikimedia keyword (`eb0ce13d96c268a24fbce0f1a8bfd2ded3efe1f5a41b13197e1a56d722435bda`) with one country-scoped `en.wikipedia` record: 4,300 approximate pageviews upper bound for 2026-12-01. Its observed-volume rank was 706 (~21.5 percentile); growth is `INSUFFICIENT_DATA`. Country scope is not evidence of US authorship, readership or demand.
- First bounded AI recommendation POST used this input only, with no Fetch or provider search. Job `ai_3b013f3d9e4d40cebd60c97f67eddc30` returned `INVALID_OUTPUT`, 0/1, with application validation reason `UNSUPPORTED_COMMERCIAL_CLAIM` on `recommendations[0].consumer_segment`; expected `research_segment_must_be_labeled_as_unvalidated`.
- Prompt v8 explicitly required an unvalidated consumer-segment label, kept the validator unchanged, and was deployed READY at commit `99676b0` (`dpl_4YuMzYrwhiLEDcRVbyHAuX7b9SKA`). One bounded v8 reanalysis returned `INVALID_OUTPUT`, 0/1, for `recommendations[0].seasonality`, expected `no_unverified_numeric_or_commercial_claim`; job `ai_1f34d4247a984f55b1183cc62d940c40` records `prompt_version=trendscout-product-hypothesis-v8`, one provider request, and no result. No further inference retry was made. Authenticated GET confirmed zero saved Product Ideas. The prompt change passed 84 tests + 8 subtests and Ruff; full offline readiness suite has not been rerun. PostgreSQL integration tests require `TRENDSCOUT_TEST_POSTGRES_URL`, which is not configured; production DB was not used for tests.
- Five prior recommendation jobs did not include Christmas or Super Bowl LXI; the later v7, v8 and v9 Christmas attempts were separate from them. Only Wikimedia remains eligible for AI. Google/Bing source-transfer decision is pending from the user.

### 2026-12-04 prompt v9 result and persistence

- A precise follow-up changed the recommendation prompt to require seasonality evidence or the exact safe wording `Seasonality is unknown; assess it through market research.` The commercial-claim validator was not changed. Commit `7ebaed5d71ba1617b73b4f6567a084e137ae1eaf` deployed READY as `dpl_FR2hphXhwFkFXrbT4J7WEN33rS2f`.
- One bounded request for the same eligible Christmas keyword completed: job `ai_89b59bd9c0924da5a76db0bb9a66a7c9`, 1/1, one recommendation, prompt `trendscout-product-hypothesis-v9`, GroqCloud `openai/gpt-oss-20b`, policy unchanged. The supporting evidence ID is `770c531db3ffdaa0edaeeba8ea8fd0eb489446b495f69df4fa70c5a76a2303a4`. The generated result labels consumer segment as an unvalidated hypothesis and seasonality as unknown. This is not a Top Hot Collection input and not proof of market demand.
- Product Idea `1bc84558b51e4ab9afb8bf928a9206dd` was saved from job index 0, its display rationale was edited to distinguish one pageview observation from seasonality/demand, and its status was set to `NEEDS_REVIEW`. Authenticated GET, Products UI and Prisma `coordination_entries` readback confirmed it. The Reports UI opened the same completed job and displayed model/prompt/policy lineage, 1/1 result and evidence ID; its raw generated rationale remains intact.
- Prisma readback used a read-only transaction. No Fetch, provider search or further inference was made after this bounded success.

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
- Office-machine continuation commits `8deec3fd1938ea0dec24d3bbad3287d227fd6c90`, `d7bdd96e68052a5b73192aa3a5b9a0c8389b9f72`, recovery fix `1b1ec9d9cae8d4b50ce789a2286d497a3c4ffa09`, and prompt-v8 fix `99676b014a776089d6a215e0cb9ca2fb6a6be8f3` are pushed to `origin/main`.
- Vercel canceled prior docs-only deployments, but the prompt-v8 code deployment `dpl_4YuMzYrwhiLEDcRVbyHAuX7b9SKA` is READY and aliases to `trend-scout-mu.vercel.app`. Prompt v8 was confirmed in the second job's production lineage.
- This continuation persisted 50 validated Bing receipts, kept the one unknown outcome excluded, and added checkpoint recovery support for archived and newly seeded checkpoints whose receipt records are externalized in the shared payload store.
- `.env` and provider credentials are intentionally not copied. On the office machine, use its private environment configuration and verify it resolves to the same Prisma database; never commit it.
- Prisma rows, the Bing archive/checkpoint, AI job and provider receipts are durable in the shared Prisma database. No database export or Neon import was made.

## 2026-12-04 task-scoped SERP transfer decision

- The user explicitly approved adding Google and Bing SERP to AI Product Analysis. This does not authorize Classification, YouTube transfer, or Google Trends transfer.
- Code now has separate Product Analysis source and transfer allowlists. PUBLIC_DATA Classification still resolves to Wikimedia only; Product Analysis can resolve to Wikimedia, Google SERP and Bing SERP. The SERP payload projection omits trend signals and raw snippets. Live SERP evidence is accepted by the AI gate only for recommendation tasks.
- Production environment variables `TRENDSCOUT_AI_RECOMMENDATION_ALLOWED_SOURCES` and `TRENDSCOUT_AI_RECOMMENDATION_TRANSFER_APPROVED_SOURCES` were created with the three source IDs for production. The existing general source lists remain Wikimedia-only.
- Tests: `Backend/tests/test_ai_engine.py` passed 87 tests and 8 subtests; Ruff passed for changed Python modules. Commit `6ea15e2` is deployed READY as `dpl_7SdPYkb7jA6VeTbFgcpe8n6B7vZz`; production capabilities returned HTTP 200 and confirmed the task split.
- SerpApi's current legal page says search data is retained 31 days, while TrendScout retention is seven days. Its legal terms do not establish downstream search-engine content rights for AI transfer; keep the payload limited to normalized evidence and re-review terms before broad transfer. [SerpApi legal documents](https://serpapi.com/legal) (accessed 2026-12-04).
- Read-only keyword queries returned 488 Google LIVE candidates and 50 records linked to Bing verification evidence; direct source filtering returned zero primary Bing keyword rows. A single bounded Product Analysis request for one existing Google candidate with linked Bing evidence completed 1/1, used one provider request, and returned zero product recommendations. It created no Product Idea. No SERP search quota was consumed. Bing unknown-outcome and pending quota constraints remain unchanged. The overall goal remains incomplete.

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

This checkpoint does not claim the goal is complete. The continuation used 98 Google historical search requests and 36 additional successful Bing candidate requests after the original checkpoint; total Bing provider requests recorded are 51, comprising 50 verified receipts and one original unknown outcome. SerpApi showed 10 searches remaining after the Bing block; no further provider search was made. No Wikimedia/YouTube Fetch was repeated. The user requested web access instead of Computer Use; authenticated Chrome DevTools on port 9223 was used. Product-analysis jobs v7 and v8 were rejected; prompt v9 completed one bounded recommendation, which was persisted as a `NEEDS_REVIEW` Product Idea and verified via Prisma and UI. The evidence is one upper-bound pageview observation and the input is outside Top Hot Collections, so P7/P8 remain partial. Prompt v9 is deployed READY. Overall goal remains incomplete.
