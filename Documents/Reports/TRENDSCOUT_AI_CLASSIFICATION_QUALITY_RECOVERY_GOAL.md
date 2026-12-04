# TrendScout AI Classification Quality Recovery — Full Goal Objective

This file preserves the complete handoff objective so work can resume on another machine without the conversation history.

## Baseline

- GitHub baseline: `fec18ff`.
- Read `Documents/Reports/TRENDSCOUT_CLASSIFICATION_COLLECTION_TOP_HOT_QUALITY.md`.
- Read `Documents/Reports/TRENDSCOUT_AI_QUALITY_FOLLOWUP_610.csv`.

## Already completed — do not repeat

- 1,420 deterministic classification audit.
- 850/850 AI classification.
- 102 Collection integrity audit.
- 102/102 Top Hot replay.
- Nullable score persistence fix.
- PostgreSQL integration tests.

## Goal

Resolve unsuitable classification outcomes and improve Collection coverage using evidence. Do not force keywords into Collections.

## P1 — Recover 257 `NEW_COLLECTION` candidates

Prioritize the 257 keywords that have saved AI output `NEW_COLLECTION` but no Collection membership.

Reuse saved AI output. Analyze:

- Proposal rejection.
- Minimum support.
- Evidence eligibility.
- Duplicate-name filtering.
- Semantic matching.
- Membership persistence.
- Nullable score.
- Existing Collection matching.

Add per-record rejection reasons so future decisions are traceable. Do not assume `score=NULL` caused all 257 outcomes.

If the existing AI output is still eligible, recover it through the valid workflow without calling AI again. Do not fake owner approval.

## P2 — Review 278 `UNCLASSIFIED`

Assess saved context and evidence. Determine:

- Which keywords lack context.
- Which are ambiguous.
- Which fit an existing Collection.
- Which may justify a new Collection.
- Which are genuinely unsuitable.

Improve input construction and matching if implementation defects are found. Call AI inference only when the existing data are insufficient for deterministic handling. Do not rerun all 850 keywords.

## P3 — Review excluded records

Keep the 75 `EXCLUDED` records unchanged. Reconsider an individual record only if evidence shows its exclusion was wrong. Do not force every keyword into a Collection.

## P4 — AI execution

- Groq primary model: `openai/gpt-oss-20b`.
- Cloudflare fallback model: `@cf/openai/gpt-oss-20b`.
- Data profile: `PUBLIC_DATA`.
- Classification source remains Wikimedia-only.
- Reuse valid classification cache.
- Adapt batches to token budget and actual provider capacity.
- Persist checkpoints and support continuation.
- Avoid duplicate inference and blind retries.
- Do not set an application quota below provider limits.
- Do not call SerpApi or LIVE Fetch.

## P5 — Collection and Top Hot refresh

Persist only classifications and memberships confirmed valid. Preserve user-protected data and the owner approval workflow. Refresh only affected Collection and Top Hot snapshots; do not rerun the full pipeline unnecessarily. Verify PostgreSQL readback, duplicate prevention, and evidence lineage.

## P6 — Acceptance

- **G1.** Analyze all 257 `NEW_COLLECTION` candidates.
- **G2.** Recover every eligible candidate from cache.
- **G3.** Review all 278 `UNCLASSIFIED` records.
- **G4.** Complete necessary AI reclassification.
- **G5.** Persist per-record outcome/rejection reason.
- **G6.** Collection membership integrity PASS.
- **G7.** Affected Top Hot snapshots valid.
- **G8.** Regression and before/after report PASS.

Do not set an arbitrary assigned-rate target. Do not count validly rejected keywords as failures. If a provider rate-limits, persist checkpoint, `retry_at`, and pending work; continue independent deterministic work. Never report PASS for an incomplete AI batch.

## Rules

- No LIVE Fetch.
- No Bing recovery.
- No Product Analysis.
- No Dashboard redesign.
- No PostgreSQL optimization.
- Do not change AI provider/model.
- Do not expand transfer policy.
- Do not reread the whole repository.
- Do not repeat Git checks.
- Do not run unrelated full regression.
- Fix defects and test proactively; do not ask the owner about each step.
- Owner authorizes commit, push to `origin/main`, and deployment only if genuinely needed.
- Save reports under `Documents/Reports/`.
- Commit and push before closing the Goal.
- Never commit credentials.
- Never force push.
- Every progress notification begins with `[XX%]`.
- Report 100% only after every acceptance gate passes.

## Handoff checkpoint at 46% — 2026-12-04

See `TRENDSCOUT_AI_QUALITY_RECOVERY_2026-12-04.md` for verified current findings, and `TRENDSCOUT_AI_QUALITY_RECOVERY_610.csv` for per-record audit details. Current blockers and the next actions are recorded in that checkpoint. This objective remains active until all acceptance gates pass.
