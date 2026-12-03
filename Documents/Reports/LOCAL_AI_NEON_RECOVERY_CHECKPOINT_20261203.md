# TrendScout — Neon AI Recovery and Product Checkpoint

**Verified:** 2026-12-03 (Asia/Bangkok)
**Repository baseline:** HEAD and `origin/main` both `47f72b955b3ef93a668d3b830ae6bf355e91c56a`; working tree contains uncommitted requested changes.
**Overall:** PARTIAL — the historical parent recovery and Top Hot generation completed, but current live compact classification recovery is still processing and a grounded Vietnam-to-US product hypothesis remains unverified.
**Runtime:** local Windows LIVE composition on loopback, backed by the existing Neon `trendscout` schema. No source Fetch was run. No production environment was changed.

## Checkpoint Summary

- Parent job `dd8ec6e006fd140c34743e6268e7efa6` now reports `COMPLETED`, with all 1,748 eligible Wikimedia keyword inputs processed across 9 child jobs (200 IDs maximum per child). Neon confirms all 9 children completed, their processed counts sum to 1,748, and no child exceeds 200 IDs.
- The failed parent finalization was caused by recovery compacting the 1,748 IDs into one AI child while `PostgresCollectionStore.persist_ai_classification` rejects transactions above 200 IDs. That store error was surfaced as `AI_INPUT_CHANGED`; it was not evidence that a user changed the keyword inputs. The earlier 494 provider requests had already populated per-keyword classification cache entries. The 9 recovery children reused them; no further model requests were needed.
- The dataset still has 2,983 eligible keywords. The selected Wikimedia set was 1,748 IDs. Another 1,235 keywords are restricted from PUBLIC_DATA AI by the source transfer policy and were left untouched. Current Collection membership count is 309 keywords, up from the 185 observed in the previous handoff. AI collection membership is separate from topic `classification_results` (still 184 CLASSIFIED, 32 AMBIGUOUS, 2,767 UNKNOWN).
- Three AI-created Collections were created in this run: Matt, William, and Zach, each with two member keywords. These remain ordinary AI-created Collections and are not evidence of trend growth.

## Top Hot

A refreshed Top Hot snapshot was saved for **Notable Individuals** (`7ffa566c-807a-476b-bf77-76321e9841ca`). It reports 12 eligible and rankable member keywords across five source/snapshot cohorts. The largest comparable cohort has 8 items and is scoped to Wikimedia `en.wikipedia`, country query scope US, observation date 2026-11-29, metric `observed_pageviews`, unit `approx_pageviews_upper_bound`. The result is `AVAILABLE` as a descriptive ranking and `INSUFFICIENT_BASELINE` for trend growth. It does not establish US authorship/audience, demand, purchase intent, or growth.

The top five in that cohort were Hailee Steinfeld (11,100), Haemanthus (company) (8,400), Hannah Waddingham (8,200), Harper Steele (7,100), and Harrison Butker (6,600), all provider-reported approximate pageview upper bounds. The refreshed rows now carry source evidence IDs. For example, Hailee Steinfeld links to `bca6b1739ad812760e9be1fd468df82c59c7b264d47f3efc8296abe1fdaed9c9`.

## Product Analysis

- A five-keyword recommendation request returned `MODEL_UNAVAILABLE` before any provider attempt. The reason is not diagnosed; the job had zero attempts and zero provider requests.
- A one-keyword request for Hailee Steinfeld completed and returned a bamboo kitchen utensil concept. Its asserted link between a biography pageview and that product is unsupported by the input evidence. The model also provided audience and Vietnam sourcing claims that the supplied signal cannot establish.
- The idea was saved to the Product Library as `Bamboo kitchen utensil concept (unvalidated)` (`70092991b0a645f595336e87e6164f0e`) with status `NEEDS_REVIEW`. Its user-edit note explicitly states that the evidence does not support the connection, US product interest, or Vietnam sourcing. Do not treat it as a product recommendation supported by measured demand.
- The completed job lineage identifies Cloudflare Workers AI as provider name/tag but reports `model_provider.status=NOT_RECORDED`; the resolved model is not attested in the saved output. Provider lineage is therefore incomplete.

- A later single-keyword request for **Black Friday (shopping)** did complete (`ai_bb60532a6d03487da21d512bb35d2cb0`) using requested/resolved model `openai/gpt-oss-20b` on GroqCloud. Its saved Product Library idea (`3eb4b3d518ed468988527d8bef60a5cf`) is `NEEDS_REVIEW`; the saved provider lineage is `PARTIAL`.
- That output proposed a bamboo kitchen utensil set and asserted Vietnam supplier strengths and US holiday-shopping preferences. The Wikimedia pageview evidence for the Black Friday article establishes none of those product, supplier, or buyer claims. The saved user edit explicitly marks this as an unvalidated research hypothesis. Do not interpret it as a recommendation supported by measured demand.
- This successful one-keyword call does not diagnose the earlier five-keyword `MODEL_UNAVAILABLE` failure. No product recommendation in this checkpoint has passed human review or been grounded in product-level demand evidence.

The product stage remains PARTIAL until a recommendation is grounded in relevant product-level evidence, passes human review, and records adequate provider lineage. Earlier Product Library items predate this run and were not counted as its output.

## Dashboard and E2E Check

- Local runtime `/api/v1/runtime` reported PostgreSQL storage `AVAILABLE` and the PUBLIC_DATA AI configuration as `CONFIGURED`.
- The dashboard loaded the Neon snapshot; the Collections page showed 309 assigned keywords and the Product Library showed saved ideas with their related keywords. The source evidence and Top Hot API responses were checked separately.
- Browser smoke covered the dashboard, Collection detail, and Product Library in Vietnamese and English, light and dark themes, at 390 × 844. At the mobile viewport, `document.documentElement.scrollWidth` was 375 px (no horizontal overflow). Browser console: zero errors and zero warnings. Observed app API reads returned HTTP 200.
- No Fetch button was submitted. The browser smoke did not exercise all product recommendation or Collection mutation flows.

## Code Changes and Verification

- `Backend/app/collections/service.py`: partition an oversized adaptive AI child into deterministic, durable children of at most 200 IDs; preserve the superseded-job lineage and reuse cache entries.
- `Backend/app/ai/runtime.py`: read AI job state through the read-only state accessor, avoiding the exclusive coordination write lock for status reads.
- `Backend/app/collections/postgres_store.py` and `Backend/app/collections/top_hot.py`: attach the matching persisted source evidence ID to Top Hot ranking items.
- `Backend/app/local_live_guard.py`: allow the existing product-idea PATCH route on the loopback-only local runtime, matching the already implemented API; the prior guard rejected this UI action.
- Added regression coverage for bounded adaptive recovery, read-only job status access, Top Hot evidence IDs, and the local product-idea update route.
- Verification: focused AI engine/provider/Collection recovery suites **156 passed** and local guard/Top Hot/Collection suites **87 passed**. The final combined regression run passed **172 tests and 28 subtests**, with one Starlette/httpx deprecation warning; `git diff --check` passed. The live Neon resume, Top Hot generation, idea save/edit, and read-only verification succeeded. No production deployment or commit was made.

## Continuation — 2026-12-03

### AI Classification

- The compact classification validator now maps short response IDs back to durable keyword IDs before validating numeric values, allows only `existing`, `new`, `excluded`, and `unclassified` keys, and preserves source-supported years such as 2026 in proposed Collection names. Regression coverage passes for both supported and unsupported numeric claims.
- A two-keyword reclassification check for `2026 NBA Cup` and `2026 NFL season` completed from valid cached results with **zero attempts and zero provider requests**. This was not a live compact-classification acceptance run. The selected PUBLIC_DATA inputs already have valid cached results, and no new eligible item was collected; do not resend them just to force a provider call. The requested multi-input live classification remains open pending fresh eligible evidence.

### Product Recommendations and Lineage

- The five-keyword preflight failure was traced to a fixed 48,000-byte prompt guard rejecting valid recommendation context. The guard was removed; output tokens are now bounded by remaining verified model context. The retry `ai_5f518b92b2a64f0b95dd27a38e66876b` completed for five Top Hot people/company inputs and returned zero product proposals, which is appropriate because the evidence does not establish product affinity.
- Black Friday one-keyword jobs `ai_b582dffde1ee49119de216646587b5e4` (prompt v6) and `ai_44d7431e781a46dcaef743a82335d085` (prompt v7) also completed and returned zero proposals. The current prompt permits a tangential physical-good hypothesis for a general commerce event, while requiring it to be explicitly unvalidated; the model did not provide one. No new Vietnam-to-US product opportunity is established by these calls.
- The existing Product Library contains five records, all `NEEDS_REVIEW`. The earlier tote bag and bamboo concepts remain unvalidated hypotheses; their Wikimedia attention evidence does not establish demand, buyer preferences, supplier capability, export advantage, or compliance. Repeated video-game and event-title records are also flagged for review. No record is treated as a validated recommendation.
- Current Cloudflare product job lineage is `RECORDED` with requested/resolved `@cf/openai/gpt-oss-20b` and a generation ID. The implementation and tests now accept Cloudflare `@cf/` model IDs and provider generation IDs such as Groq `chatcmpl-…`; an earlier Groq job remains historically `PARTIAL`. A successful Groq request after the lineage fix was not performed.

### Dashboard, Persistence, and Checks

- The local app remained connected to Neon. Browser checks loaded the dashboard stats, Wikimedia source-filtered keyword list, Collection membership and Top Hot view, Product Library, and Run History. The run history exposes persisted run status and Collection-processing progress. The Top Hot API readback retained source, query scope, date, metric, unit, values, and evidence IDs.
- Product Library ideas reappeared after fresh page navigation, and AI job `ai_44d7431e781a46dcaef743a82335d085` reloaded from Neon with status, token/request counts, `RECORDED` provider lineage, prompt/schema/policy versions, and result summary. The product/runs APIs provide persisted records; no separate product-report endpoint or Reports screen was found during this pass.
- Previously verified locale, theme, and mobile viewport behavior remain in the earlier E2E checks. This continuation did not repeat the complete set of mutation, reload, and responsive UI scenarios. No Fetch was used to trigger AI work.
- Latest focused Collection/Top Hot/local guard/AI suite: **163 tests passed**; Ruff passed for all touched Python files. The current full backend discovery run passed **1,387 tests, 7 skipped**. The run emitted expected simulated failure-path logs and one Starlette/httpx deprecation warning. `git diff --check` passed.

### Remaining Acceptance Items

1. Complete the live compact classification recovery for the remaining transfer-approved inputs. A multi-keyword live compact preview now accepts numeric years such as 2026, but its proposals remain preview-only; see the latest continuation below.
2. Obtain a concrete physical-goods Vietnam-to-US hypothesis from relevant eligible evidence, persist the result and its evidence lineage, and reopen it from Neon. Existing saved concepts do not satisfy this because their evidence is not product-specific.
3. Run the complete final regression and dashboard acceptance suite against the current code, including reload persistence, filters, responsive behavior, and Reports reopening.

The goal remains PARTIAL until the open evidence-dependent acceptance items are met. No production deployment, commit, or push was made.

This is a checkpoint, not full project completion.

### Continuation — Reports and Live Provider Recovery (2026-12-03)

- Added read-only `GET /api/v1/ai/jobs` metadata listing and expanded `GET /api/v1/ai/jobs/{job_id}` with retained recommendation report bodies. Results past their retention expiry are omitted from the response.
- Added the Reports route, bilingual list/detail UI, provider/model/generation and prompt/policy lineage, recommendation evidence IDs, pagination and local search, deep-link reopening, and Product Library save action. The screen labels ideas as unvalidated research hypotheses and explains that pageviews do not establish product demand or export claims.
- Local LIVE route guard and frontend route allowlist now serve `/reports` and the AI jobs list. The first browser pass exposed a missing route registration (404); this was corrected. Responsive verification exposed long report text and evidence IDs overflowing at 390 px; report content now wraps. The saved report status also re-localizes when switching language.
- Verified with Playwright on the local app against Neon: Reports route served the application, listed 14 persisted recommendation jobs, and reopened job `ai_bb60532a6d03487da21d512bb35d2cb0` from `?job_id=...` with its retained hypothesis and provider/prompt/policy lineage. The browser showed the explicit unvalidated-hypothesis caveat. At 390 × 844 and 1280 × 800 the document width matched the viewport; dark theme and English UI remained active. No console errors or warnings were reported. Existing idea persistence was read; no duplicate idea was saved.
- Current browser readbacks also show six Dashboard stat cards, a live Collection filter returning 12 `Notable Individuals` keywords, the persisted Top Hot view (12 rankable observations across 5 cohorts, with one rankable cohort and `INSUFFICIENT_BASELINE` growth status), five saved Product Library ideas, and 14 Run History rows. The category/Collection filters no longer produce a local-guard 404; browser console was clear on these views.
- New report/list routes and output handling passed focused backend tests (**97 passed, 37 subtests** across AI, local guard, and frontend route suites). The complete frontend Node suite passed **127 tests**. Ruff and `git diff --check` pass. After correcting the stale navigation assertion and expected route list to include Reports, the full backend suite passed (**1,498 passed, 92 skipped, 1 deprecation warning, 1,138 subtests**); afterward, the narrowly scoped taxonomy-category read was added to the loopback allowlist and its guard suite passed (**12 tests, 17 subtests**). A complete suite run after this last backend change remains due at final acceptance.

#### Live classification recovery state

- Read-only Top Hot API check for **Notable Individuals** still returns the persisted result: status `AVAILABLE`, trend status `INSUFFICIENT_BASELINE`, ranking basis `observed_volume_descending`, 5 cohorts with 5 rows in the one rankable cohort. Its Collection has 12 members. This is a current Neon readback, not a post-completion refresh; rerun after classification membership changes settle.
- Recomputed cache/evidence eligibility against current Neon: 1,748 Wikimedia records are transfer-eligible with fresh approved evidence; 1,235 other keywords remain restricted and were not submitted to AI. Existing completed parent `dd8ec6e006fd140c34743e6268e7efa6` still records 1,748 processed via 9 bounded children, but 426 current compact groups (429 durable keyword IDs) had no valid cache result after the updated cache-key logic.
- Two fresh-evidence live compact previews were completed and remained unapplied. A two-keyword 2026 election preview returned zero proposals and only removal proposals for old AI memberships; no user-protected data was changed. A separate two-keyword preview proposed an unsupported `Television Elections` Collection for unrelated inputs; it was not applied. Numeric-year validation is therefore confirmed live, while semantic quality of that preview is not a pass.
- Successor child `ai_09ac42e3d3c0471298aa6a45268d8468` uses the actual Groq primary and Cloudflare fallback. At the last verified read it had processed **158/200** durable inputs and was `DEFERRED` with `AI_RATE_LIMITED`; both Groq and Cloudflare returned HTTP 429 (Groq token rate limit and Cloudflare code `4006`). Latest provider `Retry-After` is **2026-12-03 22:10:37 Asia/Bangkok**. Resume only this same job ID after its retry time; completed results/checkpoints remain persisted. No source Fetch, new job, production change, commit or push was made.
- Provider documentation was checked on 2026-12-03. Groq documents organization-level request and token limits, 429 responses, and `Retry-After`, while stating that exact account limits are visible only in the account's Limits page; those live account-specific values were not available here ([Groq rate-limit docs](https://console.groq.com/docs/rate-limits)). Cloudflare's public Workers AI error table documents HTTP 429 codes `3036` (daily free allocation) and `3040` (temporary capacity), but does not map the observed internal code `4006`; therefore the precise Cloudflare cause cannot be determined from public docs ([Cloudflare Workers AI errors](https://developers.cloudflare.com/workers-ai/platform/errors/), [Workers AI limits](https://developers.cloudflare.com/workers-ai/platform/limits/)). The response's actual `Retry-After` is being followed.
- Bounded child batches 2 and 3 have not started. After this classification work completes, refresh Top Hot rankings for any changed Collections and check persistence again. A concrete Vietnam-to-US physical-good opportunity still is not supported by the current Wikimedia attention-only evidence; existing product concepts remain unvalidated and no commercial demand, sourcing, or export claim is accepted as evidence.

The Reports screen is now implemented and its persistence/reopen path is verified. The full backend and frontend regression suites pass. The overall goal remains partial: classification batches are not complete, the final Top Hot refresh depends on their membership changes, and the current source does not provide a relevant product-level evidence basis for a validated Vietnam-to-US opportunity.

### Continuation — Final Regression and Neon Connection Failure (2026-12-03 22:14 Asia/Bangkok)

- After the latest taxonomy-category local guard allowlist change, the complete backend suite passed: **1,498 passed, 92 skipped, 1 deprecation warning, and 1,139 subtests passed** in 91.66 seconds. This is the final backend regression run for the current working tree.
- `git diff --check` passed; Git emitted only existing LF-to-CRLF normalization warnings for the touched Top Hot files. HEAD and `origin/main` remain `47f72b955b3ef93a668d3b830ae6bf355e91c56a`; requested work remains uncommitted.
- Live recovery did not advance after the last durable observation of successor child `ai_09ac42e3d3c0471298aa6a45268d8468` at **158/200, DEFERRED**. Its previously recorded `Retry-After` was 22:10:37 Asia/Bangkok, but current child state cannot be read because Neon connections are failing. Do not infer that the job is still deferred or completed without a fresh Neon read.
- At 22:14 Asia/Bangkok a fresh local app startup failed during `verify_same_database`. Safe diagnostics confirmed both pooled and direct connection failures; the direct failure was classified as `POSTGRES_PROVIDER_QUOTA_EXCEEDED` (1,261 ms). No connection URL, credential, raw database error, or secret was written here. The official Neon status page reported **All Systems Operational** when checked on 2026-12-03; that does not establish this project's account-specific quota or endpoint availability. `.env` contains database URLs and model-provider tokens, but no Neon management API key; credentials were not modified. No new connection retries or quota-changing actions were performed.
- The local UI could not be re-opened after the connection failure. Previous Playwright checks remain valid for the same frontend/backend code; the full frontend suite had passed **127/127** before this last backend-only change.
- **Acceptance remains PARTIAL.** Existing Top Hot persisted data and Reports/Product/Run History/UI checks are recorded above, but there is no post-classification Top Hot refresh or fresh classification-job readback. The remaining 42 inputs in the last-known child and the other two bounded classification batches are not verified complete. No concrete, evidence-supported Vietnam-to-US physical-goods opportunity is established by the current Wikimedia attention evidence. No product was newly saved. No source Fetch, Production change, commit, or push was made.
- **Next action:** when the existing Neon endpoint/account permits connections, read (do not assume) the current job status, resume only the existing child ID if its durable state and Retry-After allow it, complete the eligible bounded batches without resending cached results, refresh affected Top Hot Collections, then rerun the live product/report and dashboard persistence acceptance that depends on Neon. Keep this checkpoint partial until those gates have live evidence.

### Continuation — Neon Availability Recheck (2026-12-03 22:19 Asia/Bangkok)

- Rechecked the existing database endpoint from the repository's Python 3.12 virtual environment. At 22:18:49 Asia/Bangkok, pooled access again failed with `PoolTimeout` after 10.0 seconds; direct access failed after 1.386 seconds and was classified by the repository's sanitized diagnostic as `POSTGRES_PROVIDER_QUOTA_EXCEEDED`. This classification is generic; the specific Neon quota or reason remains unknown.
- Neon’s official status page again reported **All Systems Operational** when checked on 2026-12-03 ([Neon status](https://neonstatus.com)). This does not reveal account-specific limits. No `neonctl` installation, Neon CLI credential store, `NEON_API_KEY`, or Neon management API key is available in the current environment, so an account-level usage lookup or reconciliation cannot be performed here. No credentials were changed.
- The local app still has no listener on port 8130. No app restart, job resume, database write, source Fetch, production change, commit, or push was attempted after this recheck. Current durable classification state remains unknown beyond the last recorded 158/200 deferred checkpoint.
- Acceptance remains **PARTIAL**. Live database recovery, complete classification, post-classification Top Hot refresh and the evidence-backed product opportunity are still outstanding. Continue when the existing Neon endpoint/account is available; do not infer any job state until it is read from Neon.

### Continuation — Third Neon Quota Recheck (2026-12-03 22:20 Asia/Bangkok)

- At approximately 22:19 Asia/Bangkok, the existing Neon endpoint again rejected direct access with the sanitized `POSTGRES_PROVIDER_QUOTA_EXCEEDED` classification (1.410 seconds) and pooled access timed out after 10.002 seconds. This is the third consecutive goal turn with the same failure. Neon’s official status page still reports **All Systems Operational** ([Neon status](https://neonstatus.com)).
- No authenticated Neon management CLI/API access is configured in this environment. The exact account quota and remediation are therefore not observable here. The app remains stopped; the AI job’s current durable status cannot be read. No writes or retries beyond this read-only probe were made.
- Goal remains incomplete: classification completion, post-classification Top Hot refresh, and evidence-backed product/report persistence gates cannot proceed until the existing database endpoint/account is accessible. Continue from the persisted job checkpoint after access returns; do not create a replacement job without first reading Neon state.
