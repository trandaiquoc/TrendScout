# TrendScout AI Integration Contract

**Version:** 1.7-draft
**Status:** AI input contract, profile isolation, server-side `PUBLIC_DATA` transfer boundary, AI03 automatic Collection matching, AI04 proposal review, and AI05 preview/apply reclassification are implemented on `integration/demo-final`; AI01G synthetic acceptance passed on 2026-11-27. AI01H real-source acceptance is tracked separately in `Documents/Reports/AI01H_PUBLIC_DATA_ACCEPTANCE.md`. Production activation remains disabled by default.
**Owner:** AI goal
**Updated:** 2026-12-01

The AI boundary is implemented on `integration/demo-final` and reconciled with `Documents/Integration/DB_CONTRACT.md`. The checked-in PostgreSQL migration bundle ends at `0014_collection_proposal_lifecycle.sql`; migrations remain versioned and operator-applied, never applied by an application request. This does not prove the Production schema has applied them. AI03 adds `0013_fetch_job_ai_work.sql` for durable Fetch-to-AI batch linkage; AI04 adds `0014_collection_proposal_lifecycle.sql` for proposal expiry and idempotent acceptance.

## 1. Responsibilities and boundaries

- Source adapters, ingestion, normalization, market-signal calculations, and statistical algorithms remain outside the AI service.
- AI classifies eligible normalized keywords against existing Collections, proposes new Collections for user review, supports user-triggered reclassification, and creates qualitative Vietnam-to-US export product hypotheses.
- AI does not fetch source data, calculate search volume, create evidence, create a Collection without user acceptance, or claim a product will sell or be profitable.
- Provider input is built server-side from exact canonical keyword groups and retains all durable source keyword IDs. Groups do not cross data modes or resolved entity identities; unresolved records group only with other unresolved records, and conflicting known entities remain separate. Categories, per-source geography/freshness, active evidence references, source-specific algorithm results, and Collection/user constraints are bounded and deterministically ordered. Request bodies accept IDs and bounded research constraints only. Raw source payloads, credentials, and YouTube data are excluded.
- For LIVE data in `PUBLIC_DATA` or `STRICT_PRIVATE`, a source must appear in both `TRENDSCOUT_AI_ALLOWED_SOURCES` and the independent `TRENDSCOUT_AI_TRANSFER_APPROVED_SOURCES`, and its current source-policy registry entry must allow the task and fields. Both environment lists default to empty. Fetch, storage, derived-metric, AI-transfer, and provider-retention permissions remain independent. YouTube is denied even if configured. See `Documents/Integration/AI_SOURCE_POLICY_MATRIX.md`.
- Expired or expiry-unknown evidence is omitted. AI cache/result lifetime is bounded by the earliest active evidence expiry; Fetch replay does not extend source expiry.
- Source geography and observation time remain evidence metadata. English text or a US-targeted product hypothesis does not establish US authorship, readership, or demand.
- An AI failure does not discard persisted keywords, evidence, existing Collection assignments, or algorithm results. Resuming a Fetch's stored AI batches does not run Fetch, source adapters, or algorithms.
- When the server-side AI feature switch is enabled for `PUBLIC_DATA` or `STRICT_PRIVATE`, automatic Collection matching runs after Fetch through the existing Collection processing handoff. Source Fetch becomes terminal before inference; local processing continues after its response, while Vercel uses the subsequent retained-checkpoint Collection recovery request. This AI execution is represented by PostgreSQL-backed AI jobs, not a Vercel fire-and-forget task.
- Automatic Fetch classification considers current active Collections and only writes to those with `auto_match=true`. The model's score is a heuristic compared with the configured assignment threshold. Valid model-produced new-Collection proposals are persisted as pending proposals from the same inference output; they are never auto-accepted or turned into Collections. Duplicate suppression, eligible source/evidence checks and proposal expiry still apply. Unmatched keywords without a valid proposal remain unassigned.

## 2. OpenRouter and free-only admission

The adapter uses https://openrouter.ai/api/v1 and a server-side OPENROUTER_API_KEY. Classification and recommendation model IDs are separate configuration; business logic does not select a model. Before every inference attempt, the adapter rechecks the exact model's `:free` catalog entry, zero model and endpoint pricing, active endpoint, required structured-output support, provider slug, context/output limits, and profile-specific provider policy. STRICT_PRIVATE additionally rechecks the current ZDR endpoint list.

An inference is admitted only when:

1. The configured ID ends in :free and appears in the current model catalog.
2. Every listed model and selected-endpoint price field is present, numeric, and zero. Unknown or nonzero fields leave the job PENDING.
3. The selected endpoint is active and supports the request's JSON Schema output, temperature, and token parameters.
4. STRICT_PRIVATE requires a currently ZDR-listed endpoint and sends data_collection="deny", zdr=true. PUBLIC_DATA and PUBLIC_DEMO pin the reviewed Particle AI provider endpoint, send data_collection="allow", and do not require request-level ZDR. PUBLIC_DEMO is local/test-only synthetic data; PUBLIC_DATA is eligible for local and Vercel use only with a verified source grant and explicit source configuration.
5. All profiles pin the endpoint and set allow_fallbacks=false, require_parameters=true, and max_price.prompt=0 / completion=0. No web-search plugin, tools, paid fallback, BYOK, credits, or key switching are used. PUBLIC_DATA does not permit public prompt/completion exposure; OpenRouter's current default API logging excludes prompt/completion text, and the selected Particle AI policy currently says no training and zero retention. Review these provider policies again before activation.
6. A shared PostgreSQL quota reservation commits before the chat-completion request.

### Data profiles

- `PUBLIC_DATA` is the runtime default profile proposed for TrendScout's public-source workflow and supports local/Vercel composition over the existing PostgreSQL Collection store. It accepts only source IDs present in the source-policy registry, the server allowlist, and the separate transfer-approval list. The checked-in policy currently allows only `wikimedia_pageviews_top_per_country` for live AI input. The AI feature remains disabled and both source lists remain empty by default.
- PUBLIC_DATA sends only the source registry's field projection. It omits user removal feedback, existing Collection membership context, unapproved Collection names/descriptions, and raw provider payloads. Collection names/descriptions are eligible only when their durable IDs appear in server-side `TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS`; the runtime screens those texts for private/confidential markers and common PII patterns. Non-empty `research_constraints` are rejected in PUBLIC_DATA because no server-side public classification exists for request-supplied constraints.
- `STRICT_PRIVATE` is an opt-in private-data profile. It preserves the independent source allowlist, transfer approval, YouTube prohibition, and ZDR routing. An invalid profile fails closed; it does not switch profiles. PublicData source permissions never override STRICT_PRIVATE's ZDR requirements.
- `PUBLIC_DEMO` requires an explicit server-side `TRENDSCOUT_AI_DATA_PROFILE=PUBLIC_DEMO`, local/test environment, and a distinct `ts_test_ai_demo_<hex>` schema configured through `TRENDSCOUT_AI_PUBLIC_DEMO_SCHEMA`. Vercel rejects this profile.
- PUBLIC_DEMO AI routes are bound to a separate PostgreSQL store scoped to `data_mode=SYNTHETIC`; the store must contain the server-written `ai_synthetic_provenance` marker. The schema cannot equal the primary schema. Client request models have no profile selector and reject extra fields.
- Only synthetic fixtures may be written to this profile. It cannot read the primary schema's keywords or Collections. Source IDs on fixture rows identify the data contract and do not enable source adapters or grant transfer of real provider data. A runtime check rejects LIVE rows.
- The selected public-demo model is `particle-ai/particle-1:free`, pinned to `particle-ai/us`. OpenRouter's provider directory currently labels Particle AI as no-training and zero-retention; model pricing/endpoint metadata is verified separately for each inference. No public prompt/completion exposure is accepted for this profile.
- Profile, profile version, transfer-policy version, source approvals, source field policy, and approved public Collection IDs are included in classification/recommendation digests. Cache and idempotency identity cannot cross STRICT_PRIVATE, PUBLIC_DATA, and PUBLIC_DEMO.
- PUBLIC_DATA eligibility comes only from an explicit source license/policy review and does not approve unrelated records, user research, credentials, private Collection context, or confidential business constraints. PUBLIC_DEMO's provider-policy choice applies only to synthetic fixtures and grants no live-source permission.

No application-level model fallback is implemented. Classification and recommendation may use different configured model IDs; the checked-in example pins the same reviewed free candidate for both while keeping AI disabled. Synthetic smoke acceptance establishes the structured contract only, not broad model quality.

AI request reservations are stored in PostgreSQL for accounting and idempotency; they do not impose an application request-count ceiling. Verified provider quota evidence is enforced at the provider's reported limits. When the explicitly enabled owner demo setting allows PUBLIC_DATA from Wikimedia while provider quota is UNKNOWN, the zero-price route is revalidated before every attempt and only provider cooldown/Retry-After defers work. Cache hits do not call the provider.

Quota admission is fail-closed by default. A missing AI scope is `UNINITIALIZED`; an existing ledger without reconciled account/window evidence is `UNKNOWN`. Both expose null provider usage. The explicit owner demo setting is the sole exception: with PUBLIC_DATA and Wikimedia as the only allowed and transfer-approved source, zero-price model and endpoint pricing are checked before each inference; quota remains reported UNKNOWN and OpenRouter's HTTP 429/Retry-After response controls deferral. A verified bootstrap must bind an exclusive provider account, provider daily/rolling-minute limits and usage, the next UTC reset, active cooldown, historical provider activity, and existing reservations. Evidence must be no more than five minutes old at commit. It records only fingerprints of the provider account identity and evidence reference, preserves all attempts/reservations/cooldown, and enforces the verified provider limits without an additional application cap. `provider_quota` counters are labeled as evidence observed at bootstrap; current combined provider-baseline and application usage is in `quota` and the `effective_*_used` fields. The operator entry point is `Backend/scripts/bootstrap_ai_quota.py`; it reads a private evidence file and the root `.env`, and writes only the explicitly named shared PostgreSQL AI state. Capability reads do not make provider requests. Synthetic test schemas and in-memory test stores are marked `SYNTHETIC_TEST` and cannot establish live account readiness.

A provider HTTP 429 records a shared PostgreSQL `provider_retry_at` across classification and recommendation. Every AI task remains deferred until the normalized provider Retry-After/reset time; if the provider supplied no usable reset, the runtime waits one full rolling minute. Repeated submissions still consume internal reservations only when a physical inference is admitted.

OpenRouter's free-model documentation was checked on 2026-12-01: free variants normally allow 20 requests/minute and 50/day, with a higher daily cap after an account has purchased credits; failed attempts count toward the daily cap. TrendScout does not impose a lower request-count ceiling in the owner-authorized demo mode. Provider limits and cooldowns can change and remain authoritative. [Free model limits](https://openrouter.ai/collections/free-models/) · [Pricing and plan limits](https://openrouter.ai/pricing)

The ZDR list is mutable and endpoint-specific. OpenRouter's November 22, 2026 incident update says it removed 125 endpoints from ZDR eligibility; this supports checking the current endpoint list at each inference admission. ZDR controls provider retention; prompts still travel to and are processed by that provider, and OpenRouter describes legal/abuse-screening exceptions. Review the current OpenRouter and model-provider policies before enabling sources. [Incident update](https://openrouter.ai/blog/announcements/data-processing-incidents-on-inference-providers/) · [ZDR endpoint API](https://openrouter.ai/docs/api/api-reference/endpoints/list-endpoints-zdr) · [Privacy policy](https://openrouter.ai/privacy)

## 3. Persistence boundary

AI runtime requires PostgreSQL Neon and does not use SQLite, Firestore, Redis, in-memory quota counters, or a local model as its authority.

- Collection assignments, proposals, review, and rollback use the existing PostgresCollectionStore business tables.
- `fetch_jobs.ai_jobs` stores the stable AI job ID and keyword IDs for each automatic Fetch batch. Migration `0013_fetch_job_ai_work.sql` adds this JSONB field; the Local SQLite store has a corresponding additive column migration.
- PostgreSQL proposals store their active-evidence expiry and accepted Collection ID. Local SQLite adds compatible proposal-edit, expiry, and accepted-ID columns additively.
- Shared attempts, quota, jobs, idempotency records, model verification metadata, classification cache, and recommendation cache use AtomicStateStore through PostgresAtomicStateStore, under scope `trendscout-ai-engine-v1`.
- The current atomic state store reads/writes `coordination_fields`, `coordination_entries`, `coordination_checkpoints`, `source_payload_blobs`, and `source_payload_references`. This requires the bundled migrations `0003_coordination.sql`, `0004_source_payloads.sql`, and `0008_payload_references.sql`, as well as the business schema; this boundary is reconciled with `DB_CONTRACT.md`.
- The atomic-state port serializes concurrent updates across hosts. **Admission gap:** a missing AI scope currently normalizes to an empty attempts list and is reported as zero use. That is not evidence of zero historical/provider usage. AI inference must remain disabled until a verified shared ledger/cooldown state exists; FINAL01 records this as a first-admission blocker. Local test doubles are not authoritative.
- PostgreSQL configuration failure blocks writes and inference. An ambiguous transaction outcome blocks the guarded external request.
- Job and cache retention are bounded. Expired caches may trigger recomputation; old results are not presented as fresh.
- The proposal acceptance transaction creates the Collection and selected memberships together. Rejection records name suppression. Reclassification membership changes are scoped to submitted keywords and can be rolled back through the existing reconciliation route.

## 4. Job statuses and errors

Job/result statuses:

| Status | Meaning |
| --- | --- |
| PENDING | Pricing or an eligible endpoint could not be verified; no inference was admitted. |
| RUNNING | The job has a live lease and is being processed. |
| COMPLETED | Validated output and resulting business records were saved, or a preview completed. |
| DEFERRED | Shared quota, rate limit, provider availability, or persistence temporarily blocked work. |
| MODEL_UNAVAILABLE | AI is disabled, the key is unavailable, or the selected model/endpoint cannot be used. |
| POLICY_DENIED | Source allowlist or provider policy requirements are not met. |
| INVALID_OUTPUT | JSON, schema, ID, evidence, or cross-reference validation failed. |
| FAILED | Non-retryable request or persistence failure. |

Classification jobs with `INVALID_OUTPUT` can be explicitly resumed after the output validator rejects a provider response. The same durable job ID is used, while current input, evidence, Collection context, and user state are reloaded and revalidated.

Fetch processing exposes separate source-ingestion, dataset-materialization, algorithm, and AI-classification states on the dataset snapshot. A Fetch's Collection job response includes `ai_job_ids` and per-batch AI status summaries. On a deferred result, all batch IDs and keyword IDs are already stored in `fetch_jobs.ai_jobs`.

`POST /api/v1/collections/organize` processes only eligible, non-excluded keywords that have no Collection membership. It does not fetch providers or create a dataset snapshot. LIVE organization jobs use `organize-LIVE-*` IDs, persist policy-restricted counts on `fetch_jobs`, and resume the next stored AI batch through `POST /api/v1/collections/jobs/{fetch_id}/resume`. Migration 0021 adds the durable job-level policy count; apply it through the explicit migration workflow before deploying this backend revision.

Public errors are sanitized: AI_DISABLED, AI_KEY_MISSING, AI_MODEL_UNAVAILABLE, AI_PRICING_UNVERIFIED, AI_POLICY_DENIED, AI_QUOTA_EXHAUSTED, AI_RATE_LIMITED, AI_INVALID_OUTPUT, AI_KEYWORD_NOT_FOUND, AI_COLLECTION_NOT_FOUND, AI_IDEMPOTENCY_REQUIRED, AI_JOB_NOT_RESUMABLE, AI_INPUT_CHANGED, and AI_STORAGE_UNAVAILABLE. Structured-output validation failures may include a safe machine-readable stage, reason, field path, expected constraint, and missing/unknown reference category; the persisted AI job GET response exposes only these sanitized diagnostics so invalid output can be investigated without exposing model text. Provider invalid-output diagnostics may also include an allowlisted `finish_reason` and response state such as `TRUNCATED`, `REFUSED`, or `MISSING_CONTENT`. Transport failures are classified as `TIMEOUT`, `NETWORK`, or `PROTOCOL`; these labels do not include exception text or request content. Attempt records retain validated input/output token counts when the provider reports them. Rate-limit diagnostics may include a bounded `limit_source` category and normalized `Retry-After` / `X-RateLimit-Reset` times. No automatic retry is performed after HTTP 429. Provider text, prompt contents, credentials, and raw responses are not included.

`retry_at` is returned for a usable provider Retry-After/reset timestamp or when the shared rolling request window can identify the earliest reservation expiry that frees a slot. If neither supplies a bounded timestamp, it is null.

## 5. Capabilities and job API

### GET /api/v1/ai/capabilities

Returns feature state, configured model IDs, last metadata verification, internal quota, safe provider quota counters when GET /api/v1/key succeeds, server-side source-policy eligibility/restrictions, and the shared provider retry timestamp when known. Key labels, hashes, profile secrets, and key values are never returned. The source policy and retry fields are read-only diagnostics; clients cannot choose a data profile.

    {
      "enabled": false,
      "storage": "AVAILABLE",
      "models": {"classification": null, "recommendation": null},
      "metadata_verification": {
        "classification": {"status": "NOT_CONFIGURED", "verified_at": null},
        "recommendation": {"status": "NOT_CONFIGURED", "verified_at": null}
      },
      "quota": {"daily_used": null, "daily_limit": null, "minute_used": null, "minute_limit": null},
      "provider_retry_at": null,
      "source_policy": {
        "version": "ai-transfer-policy-2026-11-27-v1",
        "profile": "PUBLIC_DATA",
        "eligible_sources": ["wikimedia_pageviews_top_per_country"],
        "restricted_sources": ["google_web_serp", "bing_web_serp", "youtube_video_search", "wikimedia_entity_context"]
      },
      "provider_quota": null,
      "error_code": "AI_DISABLED"
    }

OpenRouter documents GET /api/v1/key as an authenticated route returning fields such as is_free_tier, limit, limit_remaining, usage, and reset window. The application returns only a safe subset. [Current API key metadata](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-key)

### GET /api/v1/ai/jobs/{job_id}

Returns job_id, task, status, timestamps, processed/attempt/token counts, sanitized error code, and retry timestamp.

### POST /api/v1/ai/jobs/{job_id}/resume

Resumes only PENDING, DEFERRED, MODEL_UNAVAILABLE, INVALID_OUTPUT, or expired RUNNING jobs from stored IDs and current stored context. It does not call source adapters.

### GET /api/v1/collections/jobs/{fetch_id}

Returns the persisted Collection-processing status, dataset `materialization_status`, algorithm and AI classification states, stable `ai_job_ids`, and per-batch status, progress, retry time, and sanitized error code.

### POST /api/v1/collections/jobs/{fetch_id}/resume

Resumes only that Fetch's persisted AI batches. It reloads the current classification context and user state, then reuses completed batches and resumes deferred, invalid-output, or expired-running jobs. It never re-runs source Fetch or algorithms. When all batches complete, it marks the dataset's AI status completed and refreshes the Fetch job summary.

## 6. Collection classification and proposal workflow

### POST /api/v1/ai/classifications/reclassify

Requires Idempotency-Key with 8–128 printable ASCII characters.

    {
      "keyword_ids": ["keyword-id-1", "keyword-id-2"],
      "collection_ids": [],
      "include_unassigned": false,
      "preview": false
    }

At least one scope selector is required. `keyword_ids` selects only those IDs; `collection_ids` selects keywords directly assigned to those active Collections; `include_unassigned=true` adds currently unassigned eligible keywords. Selectors combine as a union, duplicate IDs are removed, and the resolved job is capped at 200 keywords. Collection descendants are not expanded automatically. The scope selectors and resolved IDs are part of the job digest; Apply rejects a scope that changed after Preview.

The request has no keyword text, evidence, source name/content, Collection name/description, model, URL, or credential fields. The service groups exact canonical phrases within each data mode and resolved entity identity, passes one logical keyword input with its durable source IDs, categories, active evidence IDs, and eligible Collection context, and fans a validated result back to eligible durable IDs. Unresolved records do not merge with resolved identities; conflicting known entities remain separate. Ineligible, excluded, user-assigned, user-pinned, disallowed-source, unsupported-mode, evidence-expired, and YouTube rows are not sent. Removed Collection IDs remain part of the server-side write guard and are never included in PUBLIC_DATA prompts. PUBLIC_DATA sends only fields allowed by the source policy matrix; Collection names/descriptions require the server-side public Collection ID allowlist and a content screen.

Classification starts with at most eight keyword groups per request, bounded further by verified model output/context limits and prompt token estimates. An explicit provider truncation (`finish_reason=length` / `response_state=TRUNCATED`) lowers the next resumable batch size by half, down to one; ordinary validation or schema errors do not split a multi-keyword proposal batch. Completed groups enter the durable classification cache before the next request, so resume sends only uncached groups. Batch attempts also retain bounded latency/output-validity observations. Cache identity includes the model, prompt/schema/input-contract/source-policy versions, canonical group and durable IDs, source/data-mode/categories, active evidence content/expiry, Collections and versions, per-keyword override state, and current membership state. The Postgres write transaction rechecks keyword, active evidence lineage/expiry, categories, override, data mode, user and AI memberships, and Collection state before applying changes.

    {
      "job_id": "ai_<32 hex characters>",
      "status": "COMPLETED",
      "processed": 2,
      "assigned": [
        {"keyword_id": "keyword-id-1", "collection_id": "collection-id", "score": 0.86, "reason": "..."}
      ],
      "unassigned_keyword_ids": ["keyword-id-2"],
      "proposal_ids": ["prop_<32 hex characters>"],
      "skipped_keyword_ids": [],
      "membership_reconciliation_id": "reconcile-<UUID>",
      "retry_at": null,
      "error_code": null
    }

The score is a model self-assessment used with an initial 0.82 assignment threshold; it is not a probability, calibrated confidence, or validated accuracy. Only active Collections with auto_match=true can receive automatic assignments. A matching Collection listed in a user's removal feedback is excluded.

For automatic Fetch classification (`automatic=true`), valid new-Collection proposals from the returned model output are persisted into the existing pending proposal workflow. The system does not call inference again to recreate them and does not create a Collection until a user accepts a proposal. Proposal source/evidence freshness, minimum support, duplicate suppression, user state and content validity are checked before persistence. Keywords below threshold without a valid proposal remain unassigned.

Setting `preview=true` returns proposed assignments and proposal drafts with `mode="PREVIEW"`. It creates no Collection, proposal record, assignment, or reconciliation run. The preview separates `UNCHANGED_MEMBERSHIP`, `AI_ASSIGNMENT_CHANGE`, `AI_ASSIGNMENT_REMOVAL`, `AI_ASSIGNMENT_REMOVAL_TO_PROPOSAL`, `NEW_AI_ASSIGNMENT`, `NEW_COLLECTION_PROPOSAL`, `NO_COLLECTION`, `USER_PROTECTED`, and other skipped states. The validated AI result may still be cached and the preview job/quota usage is recorded.

### POST /api/v1/ai/classifications/previews/{preview_job_id}/apply

Applies the exact saved Preview payload without another model call. It rejects expired or non-preview jobs and rechecks the digest, scope membership, Collection set/versions/`auto_match`, user state, current AI memberships, active evidence IDs/expiry, and removal feedback. The write transaction reconciles only eligible, unprotected keywords. Repeating Apply is idempotent for the same preview job. A stale preview returns `AI_INPUT_CHANGED`; it must be previewed again.

The returned summary includes `mode="APPLIED"`, assignment/proposal IDs, counts for unchanged, changed, new, no-Collection and user-protected keywords, and the reconciliation ID. `GET /api/v1/ai/jobs/{job_id}` provides processed/total progress, preview/apply result summaries, rollback availability, and sanitized deferred/error state; `POST /api/v1/ai/jobs/{job_id}/resume` resumes only retryable jobs with current context. `POST /api/v1/collections/reconciliation/{run_id}/rollback` restores only the targeted AI reconciliation when it has not been superseded; user-origin, pinned, and newer membership changes are protected.

### Proposal lifecycle

AI creates PENDING proposals only. A proposal contains a name, description, the complete candidate and selected keyword ID lists, reason, heuristic score, uncertainty, active evidence IDs, source IDs, model ID, job ID, and an expiry bounded by its supporting evidence. No Collection is created until user acceptance.

- GET /api/v1/collections/suggestions/{proposal_id} returns the full keyword ID list and a safe row for every proposed keyword; it is not restricted to the five-keyword preview used by the workbench.
- PATCH /api/v1/ai/proposals/{proposal_id} edits the pending proposal name, description, or selected keyword IDs; every selected keyword and current evidence reference is revalidated.
- POST /api/v1/collections/suggestions/{proposal_id}/accept atomically revalidates policy, evidence, expiry, eligibility, and user-owned state, then creates the Collection and selected memberships. Repeating an acceptance returns the same Collection ID. The response includes `reclassification_keyword_ids` for the selected proposal keywords.
- POST /api/v1/collections/suggestions/{proposal_id}/reject records name and selected/candidate keyword-content suppression, so the same proposed group is not repeatedly resurfaced under a changed name.
- POST /api/v1/collections/reconciliation/{run_id}/rollback restores earlier AI memberships when the latest applicable targeted reconciliation has not been superseded.

Proposal creation is transactionally deduplicated against normalized existing/pending names, an identical pending keyword set, a rejected keyword set, and an exact existing Collection membership set. Proposal edits can only select from the original candidate IDs. Acceptance serializes against user membership changes and leaves the proposal pending when evidence expired or input changed. Adding the accepted Collection changes the Collection context included in classification cache keys; later targeted classification recomputes against the new context without replaying the whole dataset.

## 7. Export product recommendations

### POST /api/v1/ai/recommendations

Requires Idempotency-Key. keyword_ids accepts 1–20 IDs; research_constraints is optional and at most 500 characters; regenerate is a boolean. In PUBLIC_DATA, non-empty request-supplied research constraints are rejected because they have no server-side public classification. The server groups exact canonical phrases within each data mode and resolved entity identity and loads eligible normalized keywords, categories, active source evidence, and current algorithm results with active evidence lineage. Existing Collection membership context is omitted from PUBLIC_DATA. Unresolved records do not merge with resolved identities; conflicting known entities remain separate. The profile keeps metric/unit, source role/platform, geography, window, freshness, conflicting/insufficient status, and source limitations separate. It supplies no composite score and no raw provider payload. If current evidence is insufficient, the bounded input says so explicitly.

Each recommendation is labeled AI hypothesis and includes a product name/category, US export target, related keyword/evidence IDs, rationale, potential segment, seasonality, possible materials, manufacturing/export considerations, competition/IP/regulatory risks, uncertainty, research steps, and encoded marketplace search links. A link creates a search URL; it does not mean the marketplace was searched.

The request JSON Schema is built for the exact keyword, Collection, and evidence IDs in each batch, with matching required fields, string/list bounds, and reference enums. The application validator additionally checks evidence-to-keyword lineage and rejects unsupported numerical or factual commercial claims. Qualitative research wording such as “research consumer demand,” “verify certification requirements,” and “compare competitor prices” is allowed when framed as a research step or question. Rejections expose only machine-readable stage, reason, field path, expected constraint, and reference category; raw model output is not stored or logged.

Identical business-input digests reuse the stored recommendation. Manual regeneration bypasses that cache and consumes a new request reservation; use a new idempotency key for a new action.

## 8. Environment

Repository-root `.env.example` is the only local environment template. The checked-in defaults keep AI disabled, select PUBLIC_DATA as the proposed operating profile, leave source allowlist/transfer approval and public Collection context blank, and set classification and recommendation model IDs to the reviewed free candidate. Vercel must use equivalent server-side environment settings; this change does not modify Production ENV.

| Variable | Purpose |
| --- | --- |
| OPENROUTER_API_KEY | Server-side key for current key metadata and inference. |
| TRENDSCOUT_AI_ENABLED | Explicit feature switch; defaults to false. |
| TRENDSCOUT_AI_COLLECTION_MODEL | Exact currently verified :free model ID for classification; the checked-in example uses the reviewed Particle AI candidate while AI remains disabled. |
| TRENDSCOUT_AI_RECOMMENDATION_MODEL | Exact currently verified :free recommendation model ID; the checked-in example uses the same reviewed Particle AI candidate. |
| TRENDSCOUT_AI_ALLOWED_SOURCES | Comma-separated source IDs; defaults to empty. Current live AI transfer policy permits only `wikimedia_pageviews_top_per_country`; other sources remain denied by policy even if configured. |
| TRENDSCOUT_AI_TRANSFER_APPROVED_SOURCES | Separate transfer approval; defaults to empty and never grants extraction permission. Current live AI transfer policy permits only `wikimedia_pageviews_top_per_country`; YouTube is always denied. |
| TRENDSCOUT_AI_DATA_PROFILE | Server-side `PUBLIC_DATA` runtime default; `STRICT_PRIVATE` is an explicit private-data profile requiring deny/ZDR; `PUBLIC_DEMO` is restricted to local/test synthetic data. Never a request-body field. |
| TRENDSCOUT_AI_PUBLIC_DEMO_SCHEMA | Dedicated local/test schema matching `ts_test_ai_demo_<hex>`; it must be distinct from the primary schema and carry the server-set synthetic provenance marker. |
| TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS | Server-side IDs of Collections reviewed and classified public for AI context. Defaults to empty; unlisted Collection text is omitted. |

## 9. Provider references

Provider and source policy details below remain a **2026-11-27** snapshot, except Wikimedia Analytics Pageviews access policy, rechecked in AI01H on **2026-11-28**. Only `wikimedia_pageviews_top_per_country` is currently approved for live AI input. Google/Bing search and Google Trends, YouTube, and Wikimedia entity text remain denied. OpenRouter/Particle disclosures are not evidence of current account quota, cooldown, or ledger state. The AI01G synthetic smoke completed one expected classification and one recommendation with valid references; generation metadata confirmed Particle AI, the resolved free model, and zero cost for both. This is a narrow contract smoke, not a task-quality benchmark. PUBLIC_DATA real-source acceptance and production activation are tracked separately; provider/source policies can change.

- [Models API and pricing fields](https://openrouter.ai/docs/api/api-reference/models/get-models)
- [Per-model provider endpoints](https://openrouter.ai/docs/api/api-reference/endpoints/list-endpoints)
- [ZDR endpoint list](https://openrouter.ai/docs/api/api-reference/endpoints/list-endpoints-zdr)
- [Provider routing controls](https://openrouter.ai/docs/guides/routing/provider-selection)
- [Rate-limit source and reset metadata](https://openrouter.ai/blog/llm-api-rate-limits/)
- [Structured-output request mode](https://openrouter.ai/docs/guides/features/structured-outputs)
- [Free model list and limits](https://openrouter.ai/collections/free-models/)
- [OpenRouter privacy policy](https://openrouter.ai/privacy)
