# TrendScout Source Recovery — Portable Checkpoint

**Checkpoint date:** 2026-12-04 (Asia/Bangkok)
**Goal state at handoff:** BLOCKED / incomplete. Resume only when the owner continues the goal on the office machine.
**Canonical objective:** [TRENDSCOUT_SOURCE_RECOVERY_GOAL_OBJECTIVE.md](TRENDSCOUT_SOURCE_RECOVERY_GOAL_OBJECTIVE.md)
**Detailed evidence:** [SOURCE_RECOVERY_HANDOFF_20261204.md](SOURCE_RECOVERY_HANDOFF_20261204.md)

## Repository handoff

- Handoff began from clean `main` at `65a967b61df7a5609ad98730ae01f6dab594dce1`; `origin/main` matched that SHA.
- Application changes are in `d5e4a44af0365f74000ca728f01df060ba0feffb`; recovery implementation, tests and English source-filter localization fix are pushed.
- The detailed handoff report and prior docs-only pushes are also on `origin/main`. Vercel canceled the docs-only deployments; production remains on the READY application deployment `dpl_9WsJxBXGkZdYcFJ96ppsD3Yv63Gz` for code commit `d5e4a44`.
- This handoff adds only Markdown objective/checkpoint documentation. It does not change runtime code, database state, provider state or credentials.
- `.env` and provider credentials are intentionally not copied. On the office machine, use its private environment configuration and verify it resolves to the same Prisma database; never commit it.
- Prisma rows, the Bing archive/checkpoint, AI job and provider receipts are durable in the shared Prisma database. No database export or Neon import was made.

## Acceptance snapshot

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
- Latest dataset ID: `edbbe87b047b9dfd4fd4234d66cc63ae`, PARTIAL. UI shows 1,420 keywords: 79 classified, 3 needs review, 1,338 unresolved. Wikimedia retains 932 keywords; Google has 488 candidates; YouTube has 50 videos; no Bing evidence was persisted.
- Bing parent job: `ed5470976430368c2126a03581629d6e`, status PARTIAL, reason `JOB_DEADLINE_EXPIRED`.
  - Parent reservations: 17 total (14 Bing and 3 Google).
  - Bing checkpoint revision 13; 13 verified records and 13 completed candidate IDs.
  - Fourteenth Bing candidate has unknown provider outcome: `c260e39153b7720fa796c80e7e58ea2760bae40011cd255abba89d60e58adfff`. Never retry without authoritative proof it was not submitted and without a valid quota window.
  - Durable archive digest: `e0fcfe7950c9f349e8ae8d21641b5c4ada3412ad2a0833696ff346aff3e32b84`.
- AI job: `ai_7129b638ec754a22bc9d32999712c52c`, `DEFERRED`, 0/200, `AI_RATE_LIMITED`, two provider attempts, `retry_at=null`, `can_resume=true`. An earlier 850-ID request was rejected before job creation due to body size. Remaining chunks were not launched.
- Last known eligible Wikimedia AI set: 850 `UNKNOWN` records. Provider quota/status is unknown; do not interpret the prior job’s `can_resume` as permission to retry.

## Configuration and quota evidence

- Vercel Production model IDs were corrected to `openai/gpt-oss-20b` for classification and recommendations. Runtime reported GroqCloud primary and Cloudflare Workers AI fallback (`@cf/openai/gpt-oss-20b`). Credentials were preserved.
- Vercel Marketplace owns `DATABASE_URL_POOLED`, `DATABASE_URL`, `POSTGRES_URL`, and `PRISMA_DATABASE_URL`; these were not modified. The shared resolver supports pooled/direct naming for Prisma and legacy Neon conventions.
- Actual Prisma Marketplace Free plan: **100,000 operations/month**, **2 GB** included storage. Last usage returned: 12,367 operations at 2026-12-03 18:13:30 UTC; prior project-card figure 129.2K remains unreconciled. Do not assume a remaining quota from the stale card. Current DB size is about 0.03 GB.
- SerpApi internal counter last showed 106/244 monthly units used and 138 remaining; provider account status was not checked, with 89 unattributed external requests/cost units. This is not verified provider-account quota.
- YouTube and AI provider quotas remain UNKNOWN. Production capabilities currently block Fetch with `QUOTA_UNKNOWN`; no quota reset is assumed.

## Immediate next action on office machine

1. Fetch/switch to the remote `main` containing this checkpoint; use `git pull --ff-only` and inspect the latest report before resuming.
2. Set up the office machine’s private ENV without copying or committing home-machine `.env`; verify pooled and direct connections identify the same Prisma database.
3. Reconcile the local PostgreSQL operational-policy mismatch without disabling fail-closed checks. Obtain authoritative current provider quota/rate-limit evidence before any provider request.
4. Resume only safe, idempotent work: do not repeat the ambiguous Bing candidate; honor Retry-After; do not re-submit already valid AI classifications. Keep the AI allowlist Wikimedia-only.
5. Preserve Google’s insufficient-baseline state unless a supported historical source path is established. After valid AI output exists, continue P5 → P6 → P7, then finish data-backed P8 E2E.

## Handoff limits

This checkpoint does not claim the goal is complete. During this handoff step, no Fetch, AI call, tests, deployment or Prisma mutation was performed. Prior test results are recorded in the detailed report; do not rerun them just to transfer machines.
