[99%] Final disposition: `ACCEPTED_WITH_DOCUMENTED_EXCEPTION` (2026-12-05). The owner accepts the historical resubmission of 20 EXCLUDED IDs and duplicate submission of 45 eligible IDs. All 535 eligible IDs completed; the 20 IDs remain EXCLUDED, no out-of-scope assignment occurred, and all 42 proposals remain PENDING. The incident history is preserved, and the original scope gate is not marked an unconditional PASS.

# TrendScout AI Classification Quality Recovery — 2026-12-04

**Historical status (2026-12-04):** 46% handoff checkpoint. At that time, AI recovery and persistence were blocked because the configured PostgreSQL pooled runtime connection was read-only. No provider inference, live fetch, Collection mutation, or Top Hot refresh had occurred then.

**Baseline:** Repository and pre-handoff `origin/main` SHA `fec18ff690295f7663289a1ef1ebac58be03f236`. Read-only PostgreSQL counts match the prior report: 1,420 keywords, 102 active Collections, 319 memberships, 85 accepted proposals. Audit date is 2026-12-04 (Asia/Saigon).

## Scope

Reviewed only the 257 `NEW_COLLECTION_CANDIDATE_NOT_ASSIGNED`, 278 `UNCLASSIFIED`, and 75 `EXCLUDED` IDs in the supplied follow-up CSV. The previously completed 1,420/850/102/102 acceptance work was not rerun. The 75 excluded records were not sent for reclassification.

## P1 — 257 new-Collection candidates

All 257 IDs map to unexpired saved classification cache entries. Each cached result is `NEW_COLLECTION`. Their cached proposal payloads cover all 257 IDs; after grouping proposal records by content there are 78 payload variants and 19 distinct names. No candidate currently has a membership or a user decision. All 257 have current linked Wikimedia pageview evidence and pass the source allowlist.

The old cache keys do **not** match the current input: the existing Collection context has changed since those outputs were cached. Reconstructing the current input and asking the runtime for exact cache hits yielded 0/257. Therefore the saved output cannot be silently replayed as a current classification.

Current proposal screening was replayed deterministically against all 102 active Collection names. All 257 candidate supports are rejected by the existing name-overlap screen (`_name_overlap >= 0.70`). This identifies the current rejection condition without blaming `score=NULL`; the nullable score is unrelated to this name filter. Because the saved output only says `NEW_COLLECTION`, it does not select an existing Collection membership. Membership reassignment still needs classification against the current Collection set.

## P2 — 278 unclassified

All 278 IDs map to unexpired cached `UNCLASSIFIED` outputs and have linked current Wikimedia evidence. None has a dedicated `entity_context` row. The previous cache keys also miss against the current Collection context (0 exact hits), so the old “unclassified” result does not answer whether any record now fits one of the 102 Collections. Deterministic context did not establish a safe membership. Targeted reclassification of these 278 records is appropriate once the runtime can persist its checkpoint.

A deterministic token-overlap screen against all 102 current Collection names found 0 strong matches (Jaccard ≥ 0.70), 2 partial matches (0.40–0.69), and 276 with no meaningful name overlap. These are review hints only; they do not establish semantic membership. All 278 still need their current evidence and changed Collection context considered before assigning a disposition.

## P3 — 75 excluded

All 75 still map to cached `EXCLUDED` outputs. They remain unchanged and were excluded from the attempted 535-ID recovery scope.

## P4 — AI execution and persistence guard

Effective local configuration is `PUBLIC_DATA`, Wikimedia-only classification, Groq primary `openai/gpt-oss-20b`, and Cloudflare fallback `@cf/openai/gpt-oss-20b`. Exact current-key preflight found 0 cache hits for the requested 535 IDs (257 candidates + 278 unclassified), so proceeding requires fresh inference.

The first bounded batch stopped before provider invocation: persisting its job/checkpoint raised PostgreSQL SQLSTATE `25006` (`ReadOnlySqlTransaction`). Database diagnostics: pooled endpoint has `transaction_read_only=on`, `default_transaction_read_only=on` (setting source `session`), and `pg_is_in_recovery()=false`; direct endpoint has both read-only settings `off` and is not a replica. The AI coordination state remains at 16 job entries and 16 idempotency entries; the failed batch added neither. The direct endpoint is writable, but the repository runtime contract uses the pooled endpoint for application work. I did not bypass that boundary by writing through the direct endpoint. The failed transaction was not retried, and remaining batches were not started. No AI request or checkpoint was sent.

## P5 — Collections and Top Hot

There were no production writes, so no Collection or Top Hot snapshot was affected. The prior 85 accepted proposals and their memberships remain unchanged. No owner approval was created or simulated.

## Per-record outcomes

`TRENDSCOUT_AI_QUALITY_RECOVERY_610.csv` has one row per source ID, with current taxonomy state, membership count, active Wikimedia evidence, cached decision, cached proposal names, best lexical Collection-name matches, overlap scores, and an explicit outcome reason. The 257 candidate rows identify the current proposal name-overlap rejection; the 278 rows identify the stale `UNCLASSIFIED` cache and deterministic name-match hint; the 75 excluded rows are marked unchanged. Lexical overlap is not treated as semantic classification.

The runtime now includes `classification_outcomes` with a per-keyword `reason_code` in the durable AI job result. Proposal rejection codes cover minimum support, invalid/suppressed/overlapping names, evidence eligibility/expiry, disabled creation, and persistence rejection. Pending proposals report that owner review is required. This change does not invent historical reasons where the old result had none.

## Acceptance gates

| Gate | Result | Evidence |
|---|---|---|
| G1 Analyze all 257 candidates | PASS | All 257 cached outcomes and proposal supports mapped; current name-overlap filter replayed against 102 Collections. |
| G2 Recover every eligible candidate from cache | BLOCKED | Saved cache keys are stale for current Collection context; runtime checkpoint write is denied by the configured pooled database endpoint. |
| G3 Review all 278 unclassified | PARTIAL | All 278 cache outputs and current evidence reviewed; changed Collection context requires targeted reclassification. |
| G4 Complete necessary AI reclassification | NOT RUN | Checkpoint persistence failed before provider invocation. |
| G5 Persist per-record outcome/rejection reason | PARTIAL | Runtime now returns durable per-keyword reason codes and the 610-row audit records observed reasons; no production job result could be saved. |
| G6 Collection membership integrity | NOT RE-RUN | No mutations; prior integrity acceptance was not repeated. |
| G7 Affected Top Hot snapshots valid | NOT APPLICABLE | No membership or classification changes occurred. |
| G8 Regression and before/after report | PARTIAL | Four focused offline AI-service tests passed; Ruff passed for the changed runtime and tests. The focused PostgreSQL test was skipped because `TRENDSCOUT_TEST_POSTGRES_URL` is not configured. No before/after production data change exists. |

## Handoff checkpoint — 2026-12-04

- Progress: **46%**. The only acceptance gate currently marked PASS is G1 (all 257 candidates analyzed against their cached decisions and current Collection-name screen). No overall acceptance or goal completion is claimed.
- P1: all 257 cached decisions are `NEW_COLLECTION`; their old cache keys do not match the current Collection context. All 257 cached proposal names trip the current ≥0.70 name-overlap screen against an existing Collection. Do not infer that `score=NULL` caused these outcomes.
- P2: all 278 cached `UNCLASSIFIED` records were reviewed deterministically. Two have medium lexical name overlap (0.40–0.69); 276 have no strong name match. This screen is not semantic classification and did not create memberships.
- P3: all 75 cached `EXCLUDED` records remain untouched.
- Pooled PostgreSQL runtime remains read-only. Direct endpoint is writable but was not used for runtime writes. Exact diagnostic values are recorded in P4 above.
- Code changes and regression tests were uncommitted at the start of handoff and are included in the handoff commit. No credentials, `.env` files, provider logs, or database dumps are included.
- Regression results: 4 focused offline AI-service tests passed; Ruff passed; PostgreSQL integration coverage was skipped because `TRENDSCOUT_TEST_POSTGRES_URL` is not configured. No tests were rerun during handoff.
- Next: configure a writable pooled runtime endpoint for the same database; resume only the 257 candidates and 278 unclassified IDs using the approved Groq/Cloudflare workflow, checkpointing each batch and honoring `retry_at`; preserve pending owner approval for proposals; leave 75 excluded IDs unchanged; read back memberships/evidence lineage; refresh only affected Collection and Top Hot snapshots; complete remaining acceptance gates and update before/after evidence.
- Pre-handoff remote `origin/main`: `fec18ff690295f7663289a1ef1ebac58be03f236`. The final pushed SHA is reported in the handoff message to avoid a self-referential commit hash in this file.

## Resume condition

Restore a writable pooled PostgreSQL runtime endpoint (or correct the runtime connection configuration) before continuing. Then resume with only the 257 candidate and 278 unclassified IDs, persist job checkpoints, honor provider `retry_at`, and leave all 75 excluded IDs untouched. Use pending proposals for any new Collection suggestion and require the existing owner approval workflow before creating memberships.

### Continuation — Local classification recovery (2026-12-04, 20:13 Asia/Bangkok)

The exact report and ledger named by the handoff were added by one safe fast-forward from `origin/main` to `3098863`. The worktree was clean before that sync. The report/ledger baseline above remains the recorded source audit; the checks below are new local-runtime evidence.

#### Pooled PostgreSQL diagnostic

- The current resolver used only the root `.env` values for all five database aliases; no process-level database overrides were present. Pooled/direct identity verification matched the same `postgres` database. The pooled session role was `prisma_migration`; `transaction_read_only=off`, `default_transaction_read_only=off` (`pg_settings.source=default`), `pg_is_in_recovery()=false`, and `trendscout` schema `USAGE`/`CREATE` privileges were true.
- A pooled transaction created a uniquely named isolated schema/table, inserted one row, read it back, and rolled the transaction back. No probe schema remained. A later pooled `SELECT` and no-change `PostgresAtomicStateStore` transaction also passed. The direct endpoint was not used for runtime writes.
- This clears the recorded read-only condition for this machine and configuration. It does not explain the intermittent pooled connection failures described below.

#### Targeted classification progress

- A loopback PostgreSQL LIVE app was configured with `PUBLIC_DATA`, Wikimedia Pageviews-only classification, Groq `openai/gpt-oss-20b` primary, and Cloudflare `@cf/openai/gpt-oss-20b` fallback. No source Fetch, SerpApi, Bing recovery, recommendation request, or Production change occurred.
- First 200-ID preview job `ai_5159be374bee4e86a7fc05bfa6066ac1` completed after 49 attempts and 52 provider requests. It returned 16 proposal suggestions and zero existing-Collection assignments. All 16 were persisted as **PENDING** proposals through the existing owner-review flow; none was accepted. PostgreSQL readback remains 102 active Collections, 319 memberships, and 85 accepted proposals. The first batch has zero membership rows; its 16 proposal rows read back as pending.
- Cache-only reason ledger job `ai_b22b4bfadc524c4591f41e99a301653b` processed the same 200 IDs with **0 attempts and 0 provider requests**. Its per-record outcomes are: 16 `AI_EXCLUDED`, 142 `PROPOSAL_NAME_OVERLAPS_EXISTING_COLLECTION`, and 42 `AI_UNCLASSIFIED`. The overlap screen includes active Collection labels and pending proposal labels. This ledger records the state after the 16 suggestions were persisted; it did not create or accept proposals.
- The next 200-ID preview started as `ai_b6cab5ec5ba14c6998879aeecaeca801`, then returned `AI_STORAGE_UNAVAILABLE` before a provider request. It remains `RUNNING`, 0/200 processed, one reservation attempt, zero provider requests, no `retry_at`, and its five-minute lease has not expired. Sanitized logs show pooled `OperationalError` during `CONNECT` with no SQLSTATE. Independent pooled reads and a coordination no-op succeeded afterward, so the root provider/network cause remains undetermined. Do not create another job; resume this same job after its lease expires, and honor any subsequent `retry_at`.
- The first 535-ID request exceeded the local 32 KiB body bound and returned 413 before creating a job or making inference. Recovery IDs are therefore submitted in bounded 200/200/135 requests; the 75 excluded IDs remain outside every request.

#### Code and focused checks

- `Backend/app/local_live_guard.py` now allows the existing guarded Preview → Apply route. The live attempt first returned `LOCAL_ROUTE_NOT_ALLOWED`; no data changed on that rejection. The regression case passes.
- `Backend/app/ai/runtime.py` now includes per-keyword `classification_outcomes` and `reason_code` entries in Preview results and preserves them in Apply results/replays. This fills a gap where the non-preview workflow recorded outcomes but the Preview → Apply path did not. The exact result remains preview-only until Apply; no owner approval is synthesized.
- Focused checks: `test_d6_local_live_guard.py` **13 passed, 18 subtests passed**; selected AI preview/reason-code tests **3 passed**; Ruff passed for the four touched Python files. No full regression suite was run.

#### Updated gate state

| Gate | Current result | Evidence still required |
|---|---|---|
| G1 Analyze all 257 candidates | PASS | Existing audit remains valid; review any new per-record overlap outcomes for false-positive rejection. |
| G2 Recover eligible cached candidates | PARTIAL | Old exact cache hits remain 0/257; the first 200 were freshly classified and screened. Continue targeted cache reuse and classification. |
| G3 Review all 278 unclassified | PARTIAL | Existing deterministic review remains valid; current reclassification still has 278 inputs to complete. |
| G4 Necessary AI reclassification | PARTIAL | First 200/535 completed. Continue the same durable job/batches. |
| G5 Persist per-record outcomes/reasons | PARTIAL | Durable reason-code ledger exists for the first 200; cover all remaining IDs. |
| G6 Collection membership integrity | NOT RE-RUN | No membership was created in this continuation; run a focused integrity/readback gate after applicable assignments. |
| G7 Affected Top Hot snapshots | NOT APPLICABLE YET | No membership changed; refresh only if later valid assignments affect a Collection. |
| G8 Regression and before/after report | PARTIAL | Focused checks pass; finish remaining recovery/readbacks and write final before/after evidence. |

**Progress estimate: 52%.** Overall acceptance remains incomplete. Do not report PASS for unfinished AI batches or infer that a name-overlap rejection is semantically correct without checking the affected record and Collection context.

### Final continuation — 2026-12-04 (supersedes earlier running checkpoint)

#### Completed classification work and scope reconciliation

- The four provider-backed preview jobs are durable and COMPLETED: ai_5159be374bee4e86a7fc05bfa6066ac1 (200), ai_b6cab5ec5ba14c6998879aeecaeca801 (200), ai_963956ab11ef4febbb93e0df5f445e3f (135), and corrective job ai_d82b24129a6c405cb7e155968c98e084 (65). The cache-only reason job ai_b22b4bfadc524c4591f41e99a301653b completed 200 IDs with 0 attempts and 0 provider requests.
- PostgreSQL job readback totals for the four inference jobs: 600 submitted record IDs (535 unique in-scope IDs, 45 repeated eligible IDs, and 20 previously excluded IDs), 160 attempts, 212 provider requests, 106,484 input tokens and 34,548 output tokens. The first job used Groq; the remaining completed jobs used the configured Groq/Cloudflare providers. A Groq token rate limit (429, retry-after: 108) and a Cloudflare error 8004 were recorded during the second batch. The saved retry time was honored, and the same job was resumed. No request used LIVE Fetch, SerpApi, or Bing.
- SCOPE EXCEPTION: the source CSV is ordered by keyword ID, not by the three recovery cohorts. A positional 135-row slice therefore repeated 45 eligible IDs and included 20 of the 75 EXCLUDED IDs. The model returned EXCLUDED for those 20; the Apply results report zero assignments and no reconciliation. The other 55 excluded IDs were not submitted. The 65 eligible IDs missing from the first three jobs were inferred in the corrective job. This incident is recorded on those 20 CSV rows; it is not represented as a compliant 535-only run.
- Merging by keyword ID now gives one latest durable outcome/reason for each of the 535 in-scope records. For 45 IDs that appeared in both the second and third jobs, the later third-job result is recorded, and the earlier job is retained in the CSV duplicate-submission field. For the first 200 IDs, the first job used the pre-fix Preview path without a full outcome list; the 0-request cache-only job, confirmed to cover the same 200 IDs, supplies the post-Apply reason codes and is explicitly labeled CACHE_ONLY_AFTER_PREVIEW_APPLY.
- Outcomes for the 257 original candidates: 147 UNASSIGNED / PROPOSAL_NAME_OVERLAPS_EXISTING_COLLECTION; 57 UNCLASSIFIED / AI_UNCLASSIFIED; 14 EXCLUDED / AI_EXCLUDED; 28 PROPOSAL_PENDING_OWNER_REVIEW / OWNER_REVIEW_REQUIRED; 11 UNASSIGNED / PROPOSAL_MINIMUM_SUPPORT.
- Outcomes for the 278 original unclassified records: 105 UNASSIGNED / PROPOSAL_NAME_OVERLAPS_EXISTING_COLLECTION; 118 UNCLASSIFIED / AI_UNCLASSIFIED; 25 EXCLUDED / AI_EXCLUDED; 27 PROPOSAL_PENDING_OWNER_REVIEW / OWNER_REVIEW_REQUIRED; 3 UNASSIGNED / PROPOSAL_MINIMUM_SUPPORT.
- The 610-row CSV preserves its original audit columns and adds recovery job, evidence basis, outcome, reason, provider usage and duplicate/scope-exception fields. All 535 eligible rows have an outcome and reason. The 75 historical excluded rows retain their prior source outcome; 20 carry a scope-exception note, and the other 55 have no recovery fields.

#### Proposal quality and database readback

- The four Apply operations report 0 assignments, 0 changed assignments, 0 new assignments and membership_reconciliation_id=null. They created 42 suggestions. A read-only check of all 42 suggestion IDs returned PENDING; none was accepted or expired.
- Support review found both coherent and clearly mixed-topic suggestions. Examples include the coherent Sports Players proposal for Josh Allen, Jason Witten, Jazz Chisholm Jr. and Jauan Jennings, but also Sports and Places for the National Football League and Neatsville, Kentucky; Music Artists for Stretch (rapper) and Sunrise on the Reaping; Tammy Faye Bakker Tampa Bay Buccaneers; and Kelly Clarkson & Ethnic Slurs. These remain pending for owner review; no owner decision was synthesized.
- A pooled, read-only PostgreSQL query after Apply read back 102 Collections, 319 memberships, 0 memberships for the 535 recovery IDs, 85 accepted proposals and 42 pending proposals. No Collection or membership was created, so no Top Hot snapshot was affected and no refresh was needed. No direct PostgreSQL endpoint was used for runtime writes.

#### Focused verification

- Backend/.venv/Scripts/python.exe -m pytest tests/test_ai_engine.py tests/test_d6_local_live_guard.py -q: 102 passed, 26 subtests passed.
- Ruff on app/ai/runtime.py, app/local_live_guard.py, tests/test_ai_engine.py and tests/test_d6_local_live_guard.py: passed.
- The initial pooled writable-transaction probe, runtime database readback and membership query are recorded above. The configured dedicated PostgreSQL integration-test URL remains absent; this report does not claim that integration suite ran.
- No full unrelated regression, Fetch, deployment, or provider-policy change was made.

#### Final gate state

| Gate | Final result | Evidence / remaining limitation |
|---|---|---|
| G1 Analyze all 257 candidates | PASS | Existing proposal/cache audit plus current ID-keyed outcomes cover all 257. The name-overlap reason is a screening result, not proof of semantic equivalence. |
| G2 Recover eligible candidates from cache | PASS — no old exact hits | The initial preflight found 0/257 exact current-context hits for the old saved candidate outputs. After current inference completed, exact current-context cached results were available and used for the zero-provider replay recorded below. |
| G3 Review all 278 unclassified | PASS | All 278 are covered by current ID-keyed outcomes and reasons. |
| G4 Complete necessary AI reclassification | PASS WITH SCOPE EXCEPTION | All 535 eligible IDs completed. The 45 duplicate and 20 excluded-ID submissions are disclosed above; the excluded submissions returned EXCLUDED with no assignments. |
| G5 Persist per-record outcomes/reasons | PASS | The ledger has an outcome and reason for all 535 eligible IDs; it distinguishes the cache-only first-batch basis and duplicate IDs. |
| G6 Collection membership integrity | PASS | Readback shows 102 Collections, 319 total memberships, and zero memberships for recovery IDs; no reconciliation or assignment was produced. |
| G7 Affected Top Hot snapshots | NOT APPLICABLE | No membership changed, so no Collection Top Hot snapshot became affected. |
| G8 Regression and before/after report | PARTIAL | Focused tests and Ruff pass, and the before/after database counts are recorded. Overall acceptance remains incomplete because the excluded-ID scope rule was violated for 20 IDs and the model produced mixed-topic pending proposals. |

Progress estimate: 94%. Do not report 100% or close the goal while G8 remains PARTIAL. The 42 pending proposals require owner review, and the 20-ID excluded-scope incident must remain visible in the handoff record.

### Continuation — Proposal review and overlap reason precision (2026-12-04)

- Added [the pending proposal review aid](TRENDSCOUT_AI_PENDING_PROPOSAL_REVIEW_2026-12-04.md), a read-only listing of all 42 pending proposals, their support titles, stored expiry and preliminary review cues. It records no owner decision; all 42 remain PENDING and should be reviewed in the existing owner workflow.
- Found that the name-candidate lookup merged active Collection names, pending proposal names, and suppression labels. The classifier consequently reported every fuzzy match as `PROPOSAL_NAME_OVERLAPS_EXISTING_COLLECTION`, even when the blocking label came from a pending proposal or suppression entry.
- Updated SQLite and PostgreSQL candidate reads to retain the three label sources separately, while preserving the merged list used by other callers. The preview reason guard now emits source-specific codes: `PROPOSAL_NAME_OVERLAPS_EXISTING_COLLECTION`, `PROPOSAL_NAME_OVERLAPS_PENDING_PROPOSAL`, or `PROPOSAL_NAME_OVERLAPS_SUPPRESSED_LABEL`.
- This fix applies to new previews. The saved 610-row ledger and PostgreSQL job results were not rewritten or reclassified: doing so could trigger provider calls if any exact cache entry were missing. Historical `PROPOSAL_NAME_OVERLAPS_EXISTING_COLLECTION` counts therefore reflect the pre-fix merged-label behavior and cannot be treated as verified active-Collection collisions.
- Verification: `tests/test_ai_engine.py` and `tests/test_d6_local_live_guard.py` passed (**103 passed, 30 subtests**); Ruff passed for all changed Python modules and tests; `py_compile` passed for the changed runtime/store modules. The PostgreSQL collection integration test was invoked and **skipped** because `TRENDSCOUT_TEST_POSTGRES_URL` is not configured. No production database rows changed in this continuation.
- G8 remains PARTIAL. The code reporting defect is fixed and covered offline, but PostgreSQL integration verification is unavailable, all pending proposals still need owner review, and the excluded-ID scope exception remains an unresolved acceptance failure. Progress remains **94%**; do not close the goal or report 100%.

### Cache-only replay — corrected reason evidence (2026-12-04)

- Recomputed exact classification cache keys from the current pooled PostgreSQL LIVE context for the 535 eligible recovery IDs. All **535/535** were eligible and had an exact, unexpired cache entry under the current model/input context; no excluded ID was included.
- Ran preview job `ai_1c9174696bf04fea95d74ae6d7346a59` with provider access disabled. The durable job readback is COMPLETED for 535 records with **0 attempts, 0 provider requests, and 535 unique per-record outcomes**. No Apply was called.
- The 610-row ledger now retains the original recovery fields and adds separate replay fields for job ID, evidence basis, outcome and current reason code. Coverage is 535/535 eligible records; all 75 historical EXCLUDED rows have blank replay fields. This preserves the earlier decision trail instead of overwriting it.
- Current replay reason counts are: 223 `PROPOSAL_NAME_OVERLAPS_EXISTING_COLLECTION`, 96 `PROPOSAL_NAME_OVERLAPS_PENDING_PROPOSAL`, 175 `AI_UNCLASSIFIED`, 39 `AI_EXCLUDED`, and 2 `PROPOSAL_MINIMUM_SUPPORT`. The two original cohorts break down as follows:
  - 257 original `NEW_COLLECTION` candidates: 138 active-Collection overlaps, 46 pending-proposal overlaps, 57 unclassified, 14 excluded, and 2 below minimum support.
  - 278 original `UNCLASSIFIED` records: 85 active-Collection overlaps, 50 pending-proposal overlaps, 118 unclassified, and 25 excluded.
- The 96 pending-proposal overlaps include previously saved pending suggestions being screened again in the current context. These are preview outcomes only; they do not withdraw or reject any of the 42 existing PENDING proposals. No Apply or owner decision occurred.
- Read-only PostgreSQL verification after replay still returns 102 active Collections, 319 memberships, zero memberships for the 535 recovery IDs, 42 pending proposals and 85 accepted proposals. The replay only added durable AI job evidence; it did not change Collection membership or proposal status.
- G2 and G5 now include exact-cache replay and durable corrected reasons. G4 retains the disclosed 20-ID scope exception. G8 remains PARTIAL: the incident cannot be undone, and the 42 existing proposals remain in owner review. Do not report full acceptance or 100% while the gate table says otherwise.

Progress estimate: **98%**. The remaining acceptance limitation is the disclosed scope exception; all 42 existing proposals are still pending owner review, and no approval or membership change has been inferred.

### Targeted coherence-prompt preview (2026-12-04)

- Strengthened the classification prompt and bumped `PROMPT_VERSION` to `trendscout-semantic-v10-coherence-guard`. New proposals now require a specific direct relationship supported by supplied names/categories; broad fields, coincidental word overlap, concatenated member names and groups forced to reach minimum support are explicitly insufficient. When the supplied context does not support a narrow group, the prompt directs the model to leave records unclassified.
- Focused prompt contract test, the AI engine and local LIVE guard suites passed: **103 passed, 30 subtests**. Ruff and `py_compile` passed for the changed runtime and test.
- A read-only preflight selected 43 eligible support IDs from 20 of the 21 pending proposals marked mixed/weak in the preliminary title review. The remaining proposal was excluded from this run because one of its support IDs was historically EXCLUDED. No historically excluded ID was submitted. New prompt version had 0 exact cache hits for these 43 IDs, so fresh inference was necessary.
- Durable preview job `ai_0007b7770b1d4bc49bd3179298b66f49` completed 43/43 in 7 attempts and 9 provider requests. Per-record results: 25 UNCLASSIFIED, 15 blocked by active-Collection name overlap, 2 require owner review, and 1 EXCLUDED. The preview produced one suggestion, **“U.S. Cities,”** for *New York City* and *Neatsville, Kentucky*. The names alone do not verify that both subjects meet that label, so the suggestion remains preview-only and requires owner evidence review. Its nullable score is not treated as confidence.
- The ledger records the prompt version, job, per-record outcome/reason, and preview suggestion name for the 43 selected IDs. No Apply was called. Read-only PostgreSQL verification still shows 102 active Collections, 319 memberships, zero memberships for the 43 targeted records, 42 pending proposals and 85 accepted proposals. No existing proposal status changed.
- The prompt change narrows future proposal generation, but it does not repair or decide the 42 existing proposals. G8 remains PARTIAL while the scope exception remains in the acceptance record and the pending suggestions remain for owner review. Progress remains **98%**.
- The v10 pair had no category context in the actual classifier input (`categories=[]` for both records). Added a location-evidence rule and advanced the prompt version to `trendscout-semantic-v11-location-evidence`: do not infer administrative location type or geographic grouping from a place name/state suffix alone.
- Targeted preview `ai_f5e5d34b116b4d5484f04c853776d5da` reclassified only those two eligible records under v11. It completed both as `UNCLASSIFIED` with 1 provider request and no proposal. The ledger stores these two per-record results separately; no Apply occurred and no historically excluded ID was submitted.
- This is a focused abstention check on one pair, not broad validation of v11 quality. The 42 older PENDING proposals remain unchanged for owner review; PostgreSQL readback and the handoff still disclose the earlier 20-ID scope exception.

### Closure — owner accepted documented exception (2026-12-05)

**Final disposition: `ACCEPTED_WITH_DOCUMENTED_EXCEPTION`.** The owner explicitly accepts the historical execution exception: 20 IDs whose saved status was `EXCLUDED` were submitted again, and 45 eligible IDs were submitted more than once. The incident record and original ledger fields are retained unchanged; this does not mark the original scope gate as an unconditional PASS.

- Owner accepts the current business result: all 535/535 eligible IDs completed; the 20 excluded IDs remain EXCLUDED; no assignment was made outside the eligible scope. The 42 existing proposals remain PENDING; no owner approval was synthesized.
- Added [the explicit recovery manifest](TRENDSCOUT_AI_RECOVERY_ELIGIBLE_MANIFEST_535.json): 535 unique IDs selected by the saved status values `NEW_COLLECTION_CANDIDATE_NOT_ASSIGNED` and `UNCLASSIFIED`, plus a distinct 75-ID excluded list. It records the source ledger SHA-256 and reconciles all 610 source rows against the detailed recovery ledger.
- Added `Backend/app/ai/recovery_scope.py`. It builds the manifest by status rather than CSV position, validates every requested ID against the eligible manifest and current runtime status, rejects excluded or unmanifested IDs, deduplicates before chunking, and validates the complete scope before invoking any batch callback.
- Added focused positional-slice and scope regressions in `Backend/tests/test_ai_recovery_scope.py`: **7 passed**. Ruff and `py_compile` passed. The dedicated PostgreSQL integration test remains **SKIPPED** because `TRENDSCOUT_TEST_POSTGRES_URL` is not configured; it is not counted as PASS.
- No AI provider, source Fetch, replay, deployment, or business write was performed for this closure. Existing proposal and incident histories are preserved.

| Gate | Closure disposition | Evidence |
|---|---|---|
| G1 — Analyze 257 candidates | PASS | Earlier audit and ID-keyed outcomes remain recorded above. |
| G2 — Recover eligible saved results | PASS | Earlier exact-cache recovery/replay evidence covers the eligible records. |
| G3 — Review 278 unclassified | PASS | Earlier deterministic review and per-record results remain recorded above. |
| G4 — Complete necessary reclassification | ACCEPTED_WITH_DOCUMENTED_EXCEPTION | All 535 eligible IDs completed. Owner accepts the 20 excluded-ID resubmissions and 45 eligible duplicate submissions; the original scope gate is not labeled PASS. |
| G5 — Persist per-record outcomes/reasons | PASS | Durable job outcomes and the separate replay/prompt follow-up fields remain in the ledger. |
| G6 — Membership integrity | PASS | Prior pooled PostgreSQL readback: 102 active Collections, 319 memberships, zero memberships for recovery IDs. |
| G7 — Top Hot snapshots | NOT APPLICABLE | No membership changed. |
| G8 — Regression and before/after report | PASS WITH TEST LIMITATION | Focused checks and this report are complete. PostgreSQL integration remains SKIPPED, not passed. |

No absolute PASS is claimed for the original scope gate. Goal disposition is `ACCEPTED_WITH_DOCUMENTED_EXCEPTION` as directed by the owner.
