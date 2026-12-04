# TrendScout AI Classification Quality Recovery — 2026-12-04

**Status:** 46% handoff checkpoint. AI recovery and persistence remain blocked because the configured PostgreSQL pooled runtime connection is read-only. No provider inference, live fetch, Collection mutation, or Top Hot refresh occurred.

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
