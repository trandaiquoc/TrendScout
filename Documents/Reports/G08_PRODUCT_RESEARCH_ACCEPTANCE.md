# G08 — Product Research & Export Opportunity Acceptance

**Checkpoint date:** 2026-12-17
**Baseline:** `dfc5bb2cea71193897190bfed312273e2cc3a0f2` (v24 LIVE acceptance; prior G08 baselines retained in history)
**Scope:** T28–T32 only. G09 is not started.
**Acceptance:** **9/10 gates PASS (90%); A01 is PARTIAL (weighted progress: 95%).**
**Task statuses:** T28 `IN_PROGRESS`, T29 `IN_PROGRESS` (T28 dependency remains partial), T30–T32 `IN_PROGRESS`.

## v24 LIVE acceptance continuation (2026-12-17)

One bounded Product Discovery UI request completed uncached on configured workspace `c96bc9af2bf6465aa06587c183bb7859`, using retained LIVE BigQuery evidence for `palo santo` collected 2026-12-16. Transfer profile was `PUBLIC_DATA`; source retention expires 2026-12-22. No Fetch or workspace switch occurred. The recommendation lineage records prompt v24, schema v8, idempotency namespace v9, Cloudflare Workers AI, and transfer policy v2.

The accepted output is one physical-product research hypothesis (`Palo Santo Incense Sticks`), with structured `SOLID` / `FINISHED_GOOD` / `Sticks` identity, `READY_FOR_RESEARCH`, `NOT_VALIDATED` commercial status, and application-owned keyword-linked rationale. Assumptions and unknowns remain explicit. Across all narrative fields, trend growth, U.S. buying demand, Vietnam manufacturing capability, prices, sales, profitability and export feasibility are not asserted as facts. Source attention remains distinct from opportunity evidence, and Algorithm v5 still reports `INSUFFICIENT_DATA` / `INSUFFICIENT_GEOGRAPHIC_COVERAGE`.

The Product Idea was saved in the UI, re-saved via the Reports action to exercise source-ref deduplication, then checked after reload. Product Library remains at exactly 1 record; filesystem record/index byte length and SHA-256 agree. Source lineage includes the LIVE keyword and 12 observation IDs. Opportunity scoring is `INSUFFICIENT_EVIDENCE`, null, known weight 0/100. Downloaded research brief is `RESEARCH_PLAN_ONLY`, says no measured trend result and no confirmed commercial opportunity. Reports lists the new completed job with provider, v24 prompt, policy and evidence lineage. Existing four generation files remain byte-identical; the two newly persisted job/idea generations are retained. Current index: generation `48147829c0ba431e9d66d2a8825f2fbb`, 51,206 records (1,796 keywords, 49,061 source observations, 8 Fetch runs, 10 source snapshots, 19 AI jobs, 4 Algorithm v5 results, 6 Collections, 298 memberships, 3 Top Hot reports, 1 Product Idea).

Focused Backend 31/31 and Frontend 40/40 results were reused; no tests were rerun because implementation did not change. T28/G08 A01 remains partial because the complete LIVE corpus has not been assessed by Algorithm v5 and most product relevance remains unknown. T30/T31/T32 remain in progress because commercial evidence is absent and product scoring remains insufficient. No full regression, Fetch, ENV inspection, deploy or G09 work.

## Earlier business contract continuation (pre-v24 LIVE; 2026-12-17)

The original physical-product name/morphology cue validators have been removed in favor of structured category, physicality, material state, physical form, intended use, evidence references, assumptions, unknowns and research requirements. Explicit nonphysical concepts and unresolved physical identity remain fail-closed/review-required. Commercial evidence completeness is not required to create a hypothesis; opportunity status remains `NOT_VALIDATED` and scoring remains `INSUFFICIENT_EVIDENCE` where evidence is absent.

Two application defects were evidenced and fixed: a fixed-word requirement in `consumer_segment` rejected neutral audience text, and the 15-second generic timeout aborted the last of ten bounded source-summary batches over 49,061 observations. The read-only summary route now has a 55-second timeout. Focused tests cover cross-industry physical forms and nonphysical, ambiguous, evidence-reference, unsupported-claim and structured-rationale behavior.

Bounded LIVE UI evidence used only saved LIVE `palo santo` evidence (12 of its indexed observations; existing Fetch `7c66079da276ec7feb0f250ed95ca86f` was not rerun). v21 job `ai_5fa9420bbd8144d2bcd3a68548c31fbe` was rejected by the obsolete consumer-segment cue rule. v22 job `ai_17209d3f0b1046358abd200493a6206b` passed application validation but contained unsupported market/sourcing rationale. The final v23 job `ai_da6eb5dfb6b54515b2a6a63f9d5a4cc0` was also technically `COMPLETED`, but its rationale overclaimed consistent search interest, consumer awareness, and Vietnam sourcing/manufacturing/export capacity. The existing v5 result explicitly remains `INSUFFICIENT_DATA` / `INSUFFICIENT_GEOGRAPHIC_COVERAGE`. These outputs were not saved as Product Ideas. They are recorded as `PROVIDER_OUTPUT_FAILURE` plus an application claim-validation gap, not as acceptable hypotheses solely because provider status was COMPLETED.

The latest local implementation (prompt v24, schema v8, idempotency namespace v9) makes `why_this_product` an application-owned, evidence-bounded hypothesis rationale and retains the model's keyword/evidence references and structured assumptions/unknowns. This final code change passed focused tests but was not sent to a provider after the bounded LIVE attempt. Product Idea count remains 0; no new source or market facts were invented.

Filesystem readback at the latest job checkpoint: manifest ID `c96bc9af2bf6465aa06587c183bb7859`, committed head `2ad32d819c094518b4cc47ea374c43c1`, marker present, 51,204 records (1,796 keywords, 49,061 source observations, 8 Fetch runs, 10 source snapshots, 18 AI jobs, 4 Algorithm v5 results, 6 Collections, 298 memberships, 3 Top Hot reports, 0 Product Ideas). The UI remained on the same workspace and showed the same four uncommitted generations; all four remain preserved. No workspace data were removed or edited apart from persisted AI-job records.

## Workspace identity and filesystem readback

The configured local path and browser remained `F:\TrendScout\data\T10-SYNTHETIC-2026-12-15\TargetWorkspace`, manifest/workspace ID `c96bc9af2bf6465aa06587c183bb7859` (`T10 Synthetic Target`). Identity was checked from the configured runtime, `workspace.json`, current index and UI, not inferred from the matching name. No workspace was switched and no data was removed.

The latest indexed committed generation is `673ebe0ead4e416cb3e411029a6c7740`; its commit marker and generation manifest exist. The index contains 51,200 records (14,814,284 bytes; 14.13 MiB):

| Record type | Count |
|---|---:|
| Keywords | 1,796 |
| Source observations | 49,061 |
| Fetch runs | 8 |
| Source snapshots | 10 |
| AI jobs | 14 |
| Algorithm v5 results | 4 |
| Collections | 6 |
| Collection memberships | 298 |
| Collection Top Hot reports | 3 |
| Product Ideas | 0 |

The four pre-existing uncommitted generations remain present: `0b817da036d141a59f240407b1fdeae2`, `2d433a2ae9c649f88ee3b6efa3763bb3`, `6ff947abcb944f3799a4ae4748da64ad`, and `718bfd4a844548589aaca372830315ca`. This section records the earlier G08 head; the current continuation head and counts are documented above. Product Ideas remain zero. The owner-modified `Documents/DEMO_ACCEPTANCE.md` was left untouched and unstaged.

## T28 — Trend analysis and candidate screening

The indexed corpus has 1,483 LIVE keywords (1,364 Wikimedia and 119 Google Trends) plus 313 SYNTHETIC keywords. Existing Algorithm v5 was run against the LIVE `palo santo` signal and persisted as result `1d784d260cc305f1dabe2a156f31e553651ca6cbb716929a711984a92fed7f0a`, input digest `dbf60e3d7a926f275fd21d76ba7329c63bcaf765b24dfd5f799cfa6718a77dd2`. It processed 472 target observations against a 10,550-row same-source cohort. Its honest result is `INSUFFICIENT_DATA` / `INSUFFICIENT_GEOGRAPHIC_COVERAGE`, `INSUFFICIENT_COHORT`, and null trend score. The earlier LIVE `avengers doomsday rotten tomatoes` result remains `INSUFFICIENT_BASELINE` / `NOT_HOT`; neither status was reinterpreted as a product conclusion.

A generalized product-relevance screen reviewed all 1,483 LIVE keywords: 1,478 are `REVIEW_REQUIRED`; five are `POTENTIAL_PRODUCT_CATEGORY` hypotheses (one material application and four indirect consumer/seasonal links). Those five are pre-filtering hypotheses, not verified products, demand or five AI-eligible records. The existing transfer policy continues to exclude evidence that does not meet its source and scope rules. No keyword-specific exception was added. Since v5 was not calculated for the full LIVE corpus and most product links remain unknown, A01/T28 is partial.

## T29–T31 — Product discovery, scoring and export research

The Product Discovery page now reads the configured workspace, uses cached workspace keywords for search/topic/Collection filtering, selects at most ten keyword IDs, loads bounded observation evidence by keyword, and submits a projected recommendation context. A CDP read-only calculation on the selected LIVE term measured 8,578 UTF-8 bytes after projection; the earlier same-origin request to the local backend was 155,651 bytes because it unnecessarily included the full 210-DMA provider array. That local request was not sent directly to the AI provider: the backend's unchanged `PUBLIC_DATA` source allowlist projects the provider context to compact source/metric/coverage summaries and excludes raw DMA rows. The UI now excludes those arrays before the loopback request. It retains source/date/geography/metric/unit and 12 selected observation IDs. The revised body was measured without submitting another AI request and the transfer policy was not loosened.

One authorized LIVE recommendation job, `ai_4279ce0648c744b58f1064a95882f5c3`, completed as `INVALID_OUTPUT` after three provider requests recorded by the runtime. Cloudflare Workers AI lineage identifies `@cf/openai/gpt-oss-20b`, prompt `trendscout-product-discovery-v19-physicality-contract`, schema v4 and transfer policy `ai-recommendation-transfer-policy-2026-12-06-v2`. Application validation rejected `PRODUCT_NAME_NOT_RECOGNIZED` at `recommendations[0].product_name`, expected `physical_form_must_describe_material_state_or_construction`. The UI did not publish the invalid result. Its committed workspace job retains LIVE mode, provider/prompt/policy lineage, validation diagnostic, request count and 12 source observation IDs. Reports detail and reload read back those same fields. Product Ideas remains **0**, which is the correct state; no invalid output, fixture or manual idea was counted as LIVE acceptance. No AI request was repeated.

Scoring version `export-opportunity-evidence-v1` defines nine weighted dimensions: trend evidence (20), product relevance (15), use case (10), market evidence (15), manufacturing feasibility (10), export feasibility (10), competition (5), IP/regulatory readiness (10), and evidence consistency (5). A score is withheld unless at least 60% of weights have verified, cited evidence and market plus export feasibility are both scored. Unknown evidence is omitted from the numerator and denominator; a hypothesis or an absent value is not assigned an invented zero. The current valid commercial score is therefore `INSUFFICIENT_EVIDENCE` / null; there is no Product Idea on which to publish a LIVE score.

Export research output is versioned `export-research-plan-v1`. It labels Vietnam-to-US as requested research scope, keeps source-observed facts separate from AI hypotheses, and lists missing product specification, customer validation, manufacturing, sourcing, packaging, logistics, pricing, competition, import classification/duties, regulation/certification and IP research. No supplier, price, tariff, HS code, production ability or export advantage is asserted. The report builder and scoring behavior have focused fixture tests; fixtures are not LIVE business evidence.

## UI, evidence, reload and performance

CDP verified the Products UI against the same workspace and confirmed 1,796 candidates, 0 saved ideas and four retained uncommitted generations. Search for `palo santo` returned exactly two saved signals (`palo santo` and `palo santo meaning`). Collection/topic controls and the 20-row bounded result page remain local to the indexed workspace snapshot. The Reports list showed 9 recommendation jobs; the new invalid job detail rendered LIVE data mode, Cloudflare/model, prompt/policy, exact validation reason and retained source/metric/unit/evidence IDs. It explicitly said no Product Idea was published rather than mislabeling invalid output as an expired success.

The 390×844 viewport was checked in Vietnamese and English; both had `scrollWidth=390`, with no horizontal overflow. Reload restored the configured workspace and the empty Product Library. A ready state was observed about eight seconds after reload on the later Product page pass; this is not a new cold Dashboard benchmark. Generation marker reads now use batches of 24 while retaining each manifest and checksum verification. Product AI evidence retains at most 12 observations per selected keyword and an AI batch is bounded to 10 keywords; focused workspace tests exercise an indexed 5,001-observation corpus without transferring unrelated rows. The remaining 14.13 MiB index, G07 cold Dashboard 44.2 s measurement, `SHARED_CACHE_WRITE_FAILED`, four staged generations and absent per-run provider-quota ledger remain pre-production release gates. No Dashboard cold benchmark was repeated here.

Focused verification after these changes: Frontend 56/56 across AI/Product, Reports, Collections, Product Ideas, Keywords, storage and research-brief suites; Node syntax checks passed. Backend product-eligibility tests: 17 passed / 56 subtests; targeted AI evidence-limit test: 1 passed, 107 deselected. No full regression was run. No Fetch or additional AI request was made after the one recorded LIVE invalid-output job. No native picker, workspace switch, deploy or Chrome restart was used.

## Acceptance gates

| Gate | Status | Evidence / remaining limitation |
|---|---|---|
| A01 — Trend candidate analysis | PARTIAL | Generalized screening reviewed all 1,483 LIVE keywords and the scoped LIVE v5 result preserves insufficiency; v5 was not executed for the complete LIVE corpus and most product relevance remains unknown. |
| A02 — Evidence sufficiency and lineage | PASS | LIVE v5 stores its input digest and insufficiency reason. The LIVE recommendation job and Reports detail retain provider, prompt, policy, diagnostic, metric/unit and 12 observation IDs through filesystem readback/reload. |
| A03 — Generalized product discovery | PASS | Generalized material, physical-category, indirect-need and seasonal rules screened the entire LIVE keyword set; five hypotheses were found without keyword-specific exceptions. UI uses a 10-keyword cap and current-workspace filtering. |
| A04 — Valid product hypotheses | PASS | Uncached v24 LIVE UI job `ai_cd9727240e594bdd8734cd4c4b9f90cf` returned a structured physical product hypothesis with application-owned rationale. All narrative fields were reviewed; assumptions/unknowns and commercial non-validation remain explicit, while v5 insufficiency is preserved and no demand, production, price, sales or export claims are stated as facts. |
| A05 — Product Idea persistence | PASS | Saved one LIVE-linked Product Idea through UI; Reports repeated save resolves to the same source ref; Product Library stayed at 1. Filesystem hash/length, 12 observation IDs, provider/prompt/schema/policy lineage, reload and report readback passed. |
| A06 — Explainable opportunity scoring | PASS | `export-opportunity-evidence-v1` versions weights, evidence citations, unknown handling, minimum evidence threshold and null score semantics; focused tests reject AI hypotheses as scored evidence. |
| A07 — Export opportunity research | PASS | The research plan separates facts, hypotheses and unknowns and enumerates the required Vietnam-to-US diligence without unsupported commercial claims; export-brief generation has focused tests. No export opportunity is claimed as confirmed. |
| A08 — UI workflow and research reports | PASS | On 390×844 mobile viewport, Product Discovery, saved Product Library, research brief download, and Reports detail for the new job were verified. Reload retained exactly one saved idea, source lineage and v24/policy details. |
| A09 — Independent verification, bounds and regression | PASS | Current UI and configured manifest identify workspace `c96bc9af2bf6465aa06587c183bb7859`; current index has 51,206 entries and the saved idea's SHA-256/byte length match. Bounded evidence reads returned 12 relevant observations; existing four generations were byte-identical. Relevant prior focused tests were reused without rerun. |
| A10 — Report, tracker and checkpoint | PASS | Focused tests and diff checks passed; G02/G08 reports and Task Tracker are updated. The scoped commit and tag-only publication are part of this checkpoint. Owner `DEMO_ACCEPTANCE.md` and workspace data are excluded; no branch push or deploy. |

## Blockers and checkpoint

G02 A06/T12 is accepted in the v24 LIVE continuation. G08 A04/A05 are PASS. Remaining G08 limitation is A01/T28: only a scoped LIVE v5 result is available, with insufficient geographic coverage; 1,478/1,483 LIVE keywords remain review-required and a full corpus trend analysis is not accepted. Product Idea count 1 is a valid LIVE-linked hypothesis, not commercial validation; opportunity score remains `INSUFFICIENT_EVIDENCE`. T29 remains in progress pending its T28 dependency. G07 T27 remains separately `BLOCKED_EXTERNAL` on T21/T22/T23; no downstream dependency was waived. Existing shared-cache, quota-ledger and dashboard/index performance items remain separate pre-production limitations.

G08 now has **9/10 gates PASS (90%) and A01 PARTIAL (95% weighted progress)**. The Task Tracker records only independently accepted task statuses. This continuation will publish a new v24 LIVE checkpoint tag; the earlier product-contract tag remains unchanged on origin. No branch push, deploy or G09.
