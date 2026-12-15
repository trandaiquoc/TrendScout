# TrendScout Roadmap V3

**State:** owner-provided task plan; this document records scope and acceptance boundaries, not approval of every future implementation detail.
**Project objective:** help users identify and evaluate emerging keywords and trends, initially for the US market, using external signals and explainable analysis. Product research and recommendations are later phases and must remain distinct from measured trend signals.
**Management method:** 38 finite tasks. Only T18, T27, and T37 are expected to use small Goals where acceptance has dependent steps. All other tasks use ordinary prompts. Do not create a larger Goal or start a later task implicitly.

## Roadmap and task boundaries

### G01–G09 execution grouping

This index groups the existing finite T01–T38 tasks for owner reporting; it does not change their acceptance criteria or authorize starting a later task. The earlier G01 Keywords/Evidence/V5 checkpoint remains the T08–T09 subgoal within G01.

| Group | Included tasks | Boundary |
|---|---|---|
| G01 | T01–T09 | Foundations, local file storage, Fetch/Run History, keywords/evidence and Algorithm v5 |
| G02 | T10 | Collections and the owner-requested configured-workspace access/UX amendment; complete T10 acceptance before moving on |
| G03 | T11–T14 | AI jobs, product ideas, reports, dashboard and sources |
| G04 | T15–T18 | Database-free local runtime, environment cleanup, desktop packaging and local acceptance |
| G05 | T19–T26 | Provider and AI integrations |
| G06 | T27 | Multi-source LIVE Fetch |
| G07 | T28–T31 | Trend research, product discovery and opportunity analysis |
| G08 | T32–T36 | Release, architecture, production configuration, deployment and production workspace |
| G09 | T37–T38 | Production LIVE verification and final acceptance |

### Owner amendment — configured local workspace (T10 WIP)

The owner has paused T10 acceptance to replace repeated browser folder permission with a machine-persisted configured workspace path in Settings. For local runtime, the backend owns filesystem access, confines operations to the repository `data/` tree and configured root, validates workspace identity on startup, and reuses the current workspace file contract. The proposed initial path is `data/Workspace/`; existing T10 synthetic fixtures should be reused for acceptance. Vercel must not access local files. This is an owner-requested implementation amendment, not a completed acceptance or authorization to deploy. T10 remains open until the configured runtime and the two remaining Collection checks pass.

### Phase 1 — File Storage

| ID | Task | Scope and acceptance criteria | Depends on |
|---|---|---|---|
| T01 | Checkpoint Synchronization & Roadmap V3 | Synchronize Git safely; preserve owner changes; establish the selected checkpoint from commit ancestry; publish this roadmap and tracker; classify inherited evidence and legacy skips; record browser/task rules. No feature work. | — |
| T02 | File Storage Engine | Provide versioned file records, atomic commit/readback, bounded writes, locking, integrity checks and a documented recovery contract. Acceptance: deterministic focused tests cover commit visibility, limits, lock failure and corrupt/missing derived index behavior; data is not fabricated or silently discarded. | T01 |
| T03 | Workspace Manager | Manage browser-selected workspaces, identity, manifest, active workspace, reload/reopen and permission state. Acceptance: separate workspaces remain isolated and permission loss is visible; native picker actions are tested with a real folder. | T02 |
| T04 | Integrity & Recovery | Validate manifests, generations, checksums and parent chains; report incomplete/corrupt state and recover only under a defined safe rule. Acceptance: corruption/interruption evidence proves committed data remains readable or an explicit recovery state blocks writes. | T02, T03 |
| T05 | CSV/JSON/JSONL/ZIP Import Export | Import/export supported formats with schema/encoding/size validation, collision rules and relationship preservation. Acceptance: round-trip and rejection cases preserve lineage and do not overwrite unrelated workspace data. | T02, T03, T04 |
| T06 | Native File Storage Acceptance | Owner-operated real-folder acceptance of create, reopen, reload, permission/recovery, export/import and restart behavior. Acceptance: evidence identifies actual native filesystem behavior; mocked storage alone is insufficient. | T02–T05 |

### Phase 2 — Business Integration

| ID | Task | Scope and acceptance criteria | Depends on |
|---|---|---|---|
| T07 | Fetch & Run History | Connect user-triggered source Fetch to workspace receipts/history, status, idempotent retry and resume. Acceptance: source scope, provenance, partial/failure state and readback survive a browser interruption without duplicate runs or false success. | T02, T03 |
| T08 | Keywords & Evidence | Provide workspace keyword/evidence access with source, metric, unit, query/cohort, collection/observation time and geography where available. Acceptance: missing/zero/partial values remain distinct, and linked source/query relationships survive deduplication. | T02, T03, T07 |
| T09 | Algorithm v5 | Integrate the existing v5 contract with workspace evidence. Acceptance: compatible metric cohorts only, deterministic versioned results, minimum-data/baseline rules, explainable evidence, and no unsupported probability or universal-market claim. | T08 |
| T10 | Collections | Integrate workspace collection CRUD, membership, search and relevant import/reconciliation flows. Acceptance: memberships and source lineage remain consistent, user choices are protected, and writes are atomic/read back. | T08, T09 |
| T11 | AI Classification & Jobs | Integrate AI classification/recommendation jobs, bounded approved context, job state, resume and apply. Acceptance: no secret exposure, workspace scope is enforced, user membership is protected, and synthetic/provider modes are explicit. | T08–T10 |
| T12 | Product Ideas | Store separate product-idea records and evidence lineage. Acceptance: ideas are not represented as measured demand; manual, AI and unverified evidence are labeled accurately and references are validated. | T08–T11 |
| T13 | Reports | Report workspace evidence, jobs, ideas and data modes. Acceptance: report values trace to saved evidence and distinguish LIVE, SYNTHETIC, MIXED, UNKNOWN, partial and unavailable states. | T07–T12 |
| T14 | Dashboard & Sources | Surface workspace summaries, source status, metrics, units and observation history. Acceptance: incompatible measurements are not merged and unsupported geographic coverage is not claimed. | T07–T13 |

### Phase 3 — Local Application

| ID | Task | Scope and acceptance criteria | Depends on |
|---|---|---|---|
| T15 | Database-Free Runtime | Provide the local application runtime without a business database dependency. Acceptance: runtime composition and representative workflows work with database URLs absent; database libraries/stores are not loaded on the target path. | T02–T14 |
| T16 | ENV & Legacy Cleanup | Inventory and safely remove obsolete runtime configuration/dependencies only where consumers and retention duties are resolved. Acceptance: no secrets are exposed or data deleted; legacy import/recovery paths still have an explicit disposition. | T15 |
| T17 | Security & Performance | Review local input, origin/host, filesystem, resource bounds and performance for the new runtime. Acceptance: focused evidence covers relevant protections and documented limits; no unrestricted credentialed proxy or unbounded work is introduced. | T15, T16 |
| T18 | Local E2E Acceptance | Small Goal with dependent local end-to-end steps. Acceptance: complete real-browser/CDP workflow against a real native workspace, including restart/recovery, required business flows, security and performance criteria; no skipped check counts as PASS. | T06–T17 |

### Phase 4 — Live Integration

| ID | Task | Scope and acceptance criteria | Depends on |
|---|---|---|---|
| T19 | Google Trends BigQuery | Integrate authorized BigQuery Trends evidence. Acceptance: documented dataset/query/window/geography, provider quota and data mode; a credentialed LIVE result is persisted and read back. | T18 |
| T20 | Google Trends RSS | Integrate RSS observations with source and freshness limitations. Acceptance: parser/fetch behavior, provider time availability, deduplication and LIVE persistence/readback are evidenced. | T18 |
| T21 | Google Trends Alpha | Integrate only after current official access, scope, quota and terms are verified for the account. Acceptance: authorized LIVE call and persisted/readback evidence; no synthetic or legacy substitute. | T18 |
| T22 | Microsoft Ads | Integrate authorized Microsoft Advertising evidence with explicit Search Network scope, US/English settings and monthly metric semantics. Acceptance: entitlement/quota/billing constraints, LIVE call and persistence/readback are verified. | T18 |
| T23 | YouTube Search Trends CSV | Import provider-exported CSV with provenance and declared observation window/property/geography. Acceptance: the limitations of CSV scope are retained; file import is not described as automatic LIVE Fetch. | T18 |
| T24 | Wikimedia | Integrate Wikimedia pageview evidence as its own metric and scope. Acceptance: provider window, project/access scope, collection time, LIVE persistence/readback and non-search-volume interpretation are clear. | T18 |
| T25 | Groq AI | Integrate Groq under approved data-transfer policy and secret handling. Acceptance: provider mode, bounded/minimized input, failure behavior and any LIVE job evidence are explicit. | T18 |
| T26 | Cloudflare AI | Integrate Cloudflare AI under approved data-transfer policy and secret handling. Acceptance: provider mode, bounded/minimized input, failure behavior and any LIVE job evidence are explicit. | T18 |
| T27 | Multi-Source LIVE Fetch | Small Goal for dependent live-source steps. Acceptance: approved sources produce a real multi-source run with separate compatible evidence, quotas, partial/failure lineage and workspace readback; synthetic replay is not LIVE. | T19–T26 |

### Phase 5 — Product Research

| ID | Task | Scope and acceptance criteria | Depends on |
|---|---|---|---|
| T28 | Trend Keyword Analysis | Analyze candidates using recorded source metrics, windows, baselines and algorithm version. Acceptance: sufficiency, missing data, incompatible cohorts and uncertainty remain visible; no trend claim exceeds evidence. | T27 |
| T29 | Product Discovery | Explore product categories/opportunities separately from trend measurements. Acceptance: each candidate has traceable product evidence and clearly labeled assumptions/unknowns. | T28 |
| T30 | Product Opportunity Scoring | Score product opportunities with an explainable versioned method. Acceptance: inputs, weighting, minimum evidence and uncertainty are documented; score is not presented as guaranteed sales or probability. | T29 |
| T31 | Export Opportunity Analysis | Analyze export feasibility, constraints and supporting evidence. Acceptance: market, logistics, compliance, pricing and source limitations are represented where evidence exists; gaps remain explicit. | T30 |
| T32 | Product Research Acceptance | Validate the complete research path and output claims. Acceptance: independent evidence review confirms traceability, limitations and reproducibility. | T28–T31 |

### Phase 6 — Production

| ID | Task | Scope and acceptance criteria | Depends on |
|---|---|---|---|
| T33 | Vercel Architecture Readiness | Assess whether the target application and persistence model fit Vercel and documented resource behavior. Acceptance: a reviewed architecture decision, limits, storage/workspace model and unresolved provider blockers are recorded. | T18, T27, T32 |
| T34 | Production Configuration | Prepare production configuration/secrets/observability without publishing. Acceptance: validated settings, secret boundaries, rollback and data/retention plan; no credential values in source. | T33 |
| T35 | Vercel Deployment | Deploy only after explicit authorization. Acceptance: deployment/build evidence, target ref and rollback path are recorded; no unapproved production deployment. | T34 |
| T36 | Production Workspace | Provide a production workspace and persistence path appropriate to the accepted architecture. Acceptance: isolation, durability, access and restore behavior are verified on production. | T35 |
| T37 | Production LIVE Verification | Small Goal for dependent production checks. Acceptance: authorized LIVE fetch/job, source-specific limits, persistence/readback, monitoring and failure handling are verified on production; no synthetic data counts as LIVE. | T35, T36, T27 |
| T38 | Final Acceptance | Review all required roadmap evidence and known limits. Acceptance: every required gate has evidence, blockers are resolved or explicitly excluded by owner decision, and no skipped test is reported as PASS. | T01–T37 |

## Rules for each task

- Work only on the assigned task. Do not begin a later task or widen scope without explicit instruction. Avoid rewriting working modules and avoid edge-case expansion beyond business, security and data-integrity needs.
- Keep acceptance criteria finite. Optional improvements go to a backlog. Reuse evidence while implementation is unchanged; do not repeat tests needlessly or run full regression after every file edit.
- Code presence, focused synthetic evidence, skipped checks and historical results are not equivalent to acceptance PASS. Record implementation, evidence, gaps, dependencies and blockers distinctly.
- If blocked by a provider or owner action, record what is missing, do not claim PASS, finish the task report, and suggest an independent task that can proceed.
- Preserve existing code, tests, commits, owner changes and historical acceptance records unless the assigned task explicitly requires a scoped change. Do not delete historical data or change public contracts silently.

## Browser automation

- Chrome DevTools Protocol (CDP) is the only permitted browser automation for TrendScout. Endpoint: `http://127.0.0.1:9223`; health check: `http://127.0.0.1:9223/json/version`.
- Do not use Computer Use, desktop UI automation, OS mouse/keyboard automation or another browser automation tool as a replacement. Do not start Chrome or browser tests for T01/documentation-only work.
- If CDP is unavailable, ask the owner to open Chrome with the required configuration. For a native folder picker or permission dialog, the owner performs the native action; verify the remaining browser behavior through CDP. Mocked filesystem acceptance is not a substitute for native filesystem acceptance.

## Git and checkpoint policy

- Fetch and inspect HEAD, remotes, branch, status, unstaged/staged diff, untracked files, checkpoint tags and commit ancestry before selecting a baseline. Select by actual commit history, not tag name/date. Do not merge already present commits, duplicate cherry-picks, reset, force-pull or force-push.
- Preserve owner-authored changes. Do not stage or commit them without explicit instruction. Before handoff inspect diffs, staged files, secrets, file integrity and ownership.
- For a completed authorized task, commit and publish a checkpoint safely. Never overwrite an existing tag. If pushing the working branch triggers an unplanned Vercel Preview, publish a new checkpoint tag instead. Record the exact commit SHA and remote ref. Never deploy Production unless explicitly authorized.
- Never commit `.env`, credentials, tokens, workspace data or generated caches.
