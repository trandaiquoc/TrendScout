# TrendScout AI Integration Contract

**Version:** 1.8-draft
**Status:** Current local implementation uses GroqCloud as primary and Cloudflare Workers AI as fallback. AI transfer remains source-policy gated; the current live registry allows Wikimedia Pageviews only. Synthetic provider checks and PostgreSQL regressions are recorded in `Documents/Reports/DEMO_GOAL_PROGRESS_20261201.md`; this does not establish full live workflow acceptance or Production activation.
**Owner:** AI goal
**Updated:** 2026-12-01

This document describes the current checked-in local implementation. PostgreSQL migrations remain versioned and operator-applied, never applied by an application request. Production schema or environment state is outside this local work.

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

## 2. Providers, data profiles, and admission

The runtime has separate GroqCloud and Cloudflare Workers AI adapters. Groq is the primary route; Cloudflare Workers AI is the fallback when Groq fails and the fallback is configured and policy-eligible. Classification and recommendation model IDs are explicit configuration. There is no OpenRouter adapter, model discovery, automatic model selection, or internal request-count ceiling.

Each provider adapter verifies its configured model and supported request capabilities before inference. Groq's current documentation lists `openai/gpt-oss-20b` and `openai/gpt-oss-120b`, JSON Schema structured outputs, and organization/model rate limits. Cloudflare Workers AI documents JSON mode but says it cannot guarantee conformance to the requested schema, so TrendScout's application validation remains mandatory. Provider rate limits and account quota remain authoritative; TrendScout records attempts and token usage when returned without turning UNKNOWN usage into a local block. HTTP 429 `Retry-After` is retained as a shared provider cooldown when supplied. A reservation is for accounting/idempotency only.

Data profiles:

- `PUBLIC_DATA` is the runtime default. Live records must pass the source registry, `TRENDSCOUT_AI_ALLOWED_SOURCES`, and `TRENDSCOUT_AI_TRANSFER_APPROVED_SOURCES`. Both environment allowlists default empty. Current live policy permits Wikimedia Pageviews only; Google, Bing, YouTube, and Wikimedia entity text remain excluded from AI input. These source restrictions are independent of provider approval.
- The `PUBLIC_DATA` projection excludes raw provider payloads, credentials, user-removal feedback, unapproved Collection text, and unapproved request constraints. Only server-approved public Collection IDs may contribute names/descriptions. Expired or expiry-unknown evidence is omitted.
- `STRICT_PRIVATE` preserves source allowlists and requires a provider route that meets the profile's stricter privacy requirements. It fails closed if the configured route cannot satisfy them.
- `PUBLIC_DEMO` is local/test-only and synthetic-only, bound to a separate attested PostgreSQL schema. It cannot read the primary schema or accept LIVE records.
- Profile, policy version, source approvals, field policy, and approved public Collection IDs are included in input identity so caches and idempotency cannot cross profiles.

Provider request and data-use terms were checked against official documentation on 2026-12-03. Groq states inference inputs/outputs are not retained by default, but may be temporarily logged for reliability or abuse review; eligible customers can enable ZDR. Groq says it does not train on customer inputs/outputs unless explicitly permitted. Cloudflare states Workers AI processes customer content only as needed to provide the service and does not use it to train its models. These are provider disclosures, not a verification of account-level settings or a grant to transfer source data. The owner approved the current TrendScout Privacy Policy, Terms of Service, and YouTube Terms of Service for local YouTube LIVE use; that approval does not override YouTube API data restrictions or expand AI transfer eligibility.

Official references (checked 2026-12-03): [Groq structured outputs](https://console.groq.com/docs/structured-outputs), [Groq rate limits](https://console.groq.com/docs/rate-limits), [Groq data use](https://console.groq.com/docs/your-data), [Groq Services Agreement](https://console.groq.com/docs/legal/services-agreement), [Cloudflare Workers AI JSON mode](https://developers.cloudflare.com/workers-ai/features/json-mode/), [Cloudflare Workers AI data use](https://developers.cloudflare.com/workers-ai/platform/data-usage/), [Cloudflare Workers AI limits](https://developers.cloudflare.com/workers-ai/platform/limits/).

Provider quota admission is not inferred from missing ledger evidence. `UNKNOWN` and `UNINITIALIZED` remain visible as unknown usage, not as zero; they do not block a request. The runtime tracks request attempts for reporting and enforces real provider Retry-After deadlines. Storage integrity, privacy policy, source transfer permission, provider model/context/output limits, and concurrency safety remain valid gates.

## 3. Persistence boundary

The configured AI runtime uses PostgreSQL-backed state for durable jobs and request accounting. A local PostgreSQL instance is supported for this demo; this contract does not require Neon. The runtime does not use SQLite, Firestore, Redis, in-memory quota counters, or a local model as its authority.

- Collection assignments, proposals, review, and rollback use the existing PostgresCollectionStore business tables.
- `fetch_jobs.ai_jobs` stores the stable AI job ID and keyword IDs for each automatic Fetch batch. Migration `0013_fetch_job_ai_work.sql` adds this JSONB field; the Local SQLite store has a corresponding additive column migration.
- PostgreSQL proposals store their active-evidence expiry and accepted Collection ID. Local SQLite adds compatible proposal-edit, expiry, and accepted-ID columns additively.
- Shared attempts, provider quota observations, jobs, idempotency records, model verification metadata, classification cache, and recommendation cache use AtomicStateStore through PostgresAtomicStateStore, under scope `trendscout-ai-engine-v1`. Request counts are reporting data and do not impose an application ceiling.
- The current atomic state store reads/writes `coordination_fields`, `coordination_entries`, `coordination_checkpoints`, `source_payload_blobs`, and `source_payload_references`. This requires the bundled migrations `0003_coordination.sql`, `0004_source_payloads.sql`, and `0008_payload_references.sql`, as well as the business schema; this boundary is reconciled with `DB_CONTRACT.md`.
- The atomic-state port serializes concurrent updates across hosts. A missing AI scope is `UNINITIALIZED`, and a present scope without provider evidence is `UNKNOWN`; provider usage is null in both cases. Neither state is treated as zero or used to block inference. Local test doubles do not establish live provider readiness.
- PostgreSQL configuration failure blocks writes and inference. An ambiguous transaction outcome blocks the guarded external request.
- Job and cache retention are bounded. Expired caches may trigger recomputation; old results are not presented as fresh.
- The proposal acceptance transaction creates the Collection and selected memberships together. Rejection records name suppression. Reclassification membership changes are scoped to submitted keywords and can be rolled back through the existing reconciliation route.

## 4. Job statuses and errors

Job/result statuses:

| Status | Meaning |
| --- | --- |
| PENDING | Job is queued or can be resumed; provider verification has not yet completed. |
| RUNNING | The job has a live lease and is being processed. |
| COMPLETED | Validated output and resulting business records were saved, or a preview completed. |
| DEFERRED | Provider availability/rate limit or persistence temporarily blocked work. |
| MODEL_UNAVAILABLE | AI is disabled, the key is unavailable, or the selected model/endpoint cannot be used. |
| POLICY_DENIED | Source allowlist or provider policy requirements are not met. |
| INVALID_OUTPUT | JSON, schema, ID, evidence, or cross-reference validation failed. |
| FAILED | Non-retryable request or persistence failure. |

Classification jobs with `INVALID_OUTPUT` can be explicitly resumed after the output validator rejects a provider response. The same durable job ID is used, while current input, evidence, Collection context, and user state are reloaded and revalidated.

Fetch processing exposes separate source-ingestion, dataset-materialization, algorithm, and AI-classification states on the dataset snapshot. A Fetch's Collection job response includes `ai_job_ids` and per-batch AI status summaries. On a deferred result, all batch IDs and keyword IDs are already stored in `fetch_jobs.ai_jobs`.

`POST /api/v1/collections/organize` processes only eligible, non-excluded keywords that have no Collection membership. It does not fetch providers or create a dataset snapshot. LIVE organization jobs use `organize-LIVE-*` IDs, persist policy-restricted counts on `fetch_jobs`, and resume the next stored AI batch through `POST /api/v1/collections/jobs/{fetch_id}/resume`. Migration 0021 adds the durable job-level policy count; apply it through the explicit migration workflow before deploying this backend revision.

Public errors are sanitized: AI_DISABLED, AI_KEY_MISSING, AI_MODEL_UNAVAILABLE, AI_POLICY_DENIED, AI_RATE_LIMITED, AI_PROVIDER_UNAVAILABLE, AI_INVALID_OUTPUT, AI_KEYWORD_NOT_FOUND, AI_COLLECTION_NOT_FOUND, AI_IDEMPOTENCY_REQUIRED, AI_JOB_NOT_RESUMABLE, AI_INPUT_CHANGED, and AI_STORAGE_UNAVAILABLE. Structured-output validation failures may include a safe machine-readable stage, reason, field path, expected constraint, and missing/unknown reference category; persisted job GET responses expose only sanitized diagnostics, not model text. Provider output diagnostics may include an allowlisted `finish_reason` and response state such as `TRUNCATED`, `REFUSED`, or `MISSING_CONTENT`. Transport failures are classified as `TIMEOUT`, `NETWORK`, or `PROTOCOL`; these labels do not include exception text or request content. Attempt records retain validated input/output token counts when the provider reports them. Rate-limit diagnostics may include a normalized `Retry-After` timestamp. Provider text, prompt contents, credentials, and raw responses are not included.

`retry_at` is returned when a provider supplies a usable Retry-After timestamp; otherwise it is null. TrendScout does not impose a rolling application request window.

## 5. Capabilities and job API

### GET /api/v1/ai/capabilities

Returns feature state, configured model IDs, last metadata verification, usage-tracking counters, provider quota when available from inference responses, source-policy eligibility/restrictions, and the shared provider retry timestamp when known. Key values are never returned. Source policy and retry fields are read-only diagnostics; clients cannot choose a data profile.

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

Provider usage and rate-limit metadata are recorded only when returned by Groq or Cloudflare. Missing provider quota details remain unknown and do not become a local admission gate.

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

Repository-root `.env.example` is the local environment template. The checked-in defaults keep AI disabled, select `PUBLIC_DATA`, leave source allowlists and public Collection context blank, and configure explicit Groq and Cloudflare model IDs. Credentials are server-side only. This local work does not modify Production ENV.

| Variable | Purpose |
| --- | --- |
| GROQ_API_KEY | Server-side GroqCloud API key. |
| CLOUDFLARE_ACCOUNT_ID | Server-side Cloudflare account ID for Workers AI. |
| CLOUDFLARE_API_TOKEN | Server-side token for Workers AI. |
| TRENDSCOUT_AI_ENABLED | Explicit feature switch; defaults to false. |
| TRENDSCOUT_AI_COLLECTION_MODEL | Explicit Groq model ID for classification; example: `openai/gpt-oss-20b`. |
| TRENDSCOUT_AI_RECOMMENDATION_MODEL | Explicit Groq model ID for product analysis; defaults to the classification model when blank. |
| TRENDSCOUT_AI_CLOUDFLARE_COLLECTION_MODEL | Explicit Workers AI fallback model ID; example: `@cf/openai/gpt-oss-20b`. |
| TRENDSCOUT_AI_CLOUDFLARE_RECOMMENDATION_MODEL | Explicit Workers AI fallback model for product analysis. |
| TRENDSCOUT_AI_ALLOWED_SOURCES | Comma-separated source IDs; defaults to empty. Current live AI transfer policy permits only `wikimedia_pageviews_top_per_country`; other sources remain denied by policy even if configured. |
| TRENDSCOUT_AI_TRANSFER_APPROVED_SOURCES | Separate transfer approval; defaults to empty and never grants extraction permission. Current live AI transfer policy permits only `wikimedia_pageviews_top_per_country`; YouTube is always denied. |
| TRENDSCOUT_AI_DATA_PROFILE | Server-side `PUBLIC_DATA` runtime default; `STRICT_PRIVATE` is an explicit private-data profile requiring deny/ZDR; `PUBLIC_DEMO` is restricted to local/test synthetic data. Never a request-body field. |
| TRENDSCOUT_AI_PUBLIC_DEMO_SCHEMA | Dedicated local/test schema matching `ts_test_ai_demo_<hex>`; it must be distinct from the primary schema and carry the server-set synthetic provenance marker. |
| TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS | Server-side IDs of Collections reviewed and classified public for AI context. Defaults to empty; unlisted Collection text is omitted. |

## 9. Provider references

The current local transfer policy permits only Wikimedia Pageviews as live AI input, subject to the source registry and empty-by-default server allowlists. Google, Bing, YouTube, and Wikimedia entity text remain excluded from AI input. Provider disclosures do not establish current account quota, account settings, source transfer rights, or live end-to-end acceptance. See `Documents/Integration/AI_SOURCE_POLICY_MATRIX.md` and the current local goal report. Provider and source policies can change and must be rechecked before any policy expansion.
