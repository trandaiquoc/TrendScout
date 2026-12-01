# TrendScout Demo Goal Progress

Updated: 2026-12-01

Overall progress: 57% (work in progress; acceptance scoring is not yet complete).

## Completed

- Applied PostgreSQL migration 21 to the configured database; the migration ledger and new `fetch_jobs.policy_restricted_keyword_count` column were verified.
- Deployed commit `0e035cc` to keep Production runtime code aligned with migration 21.
- Fixed the persisted Collection job query's bound `LIKE` pattern, which had caused every job-status read to fail with a client-side `ProgrammingError`.
- Made AI batch continuation advance past invalid-output batches while preserving their failure status and retry budget.
- Verified the Production dashboard, runtime, capabilities, AI capabilities, and Collections read routes return HTTP 200.
- Completed one authorized Wikimedia LIVE Fetch with 1,000 records.
- Diagnosed Production Fetch timeouts: source work could outlive its 60-second fenced lease without heartbeat renewals; four serial source slices also shared a 300-second job lifetime.
- Added periodic lease renewal while async source handlers are running, cancellation on lease loss, and a PostgreSQL-only 600-second job lifetime migration. Migration preserves quota, job, reservation, and admission history; local/Firestore policy digests remain unchanged.
- Fixed Dashboard persisted-Collection rendering, which referenced undeclared `collectionAt` and `eligible` values.

## Checks and limitations

- `ruff` passed for changed Python files.
- `Backend/tests/test_smart_collections.py`: 66 passed; 7 subtests passed.
- `Backend/.venv/Scripts/python.exe -m unittest discover -s tests`: 1,347 passed, 7 skipped.
- `Frontend`: 117 Node tests passed; `node --check public/app.js` passed. Added a regression assertion for persisted Collection metric fields.
- `ruff check` passed for the changed backend files.
- `Backend/tests/test_postgres_collection_store.py`: 1 passed, 13 skipped because `TRENDSCOUT_TEST_POSTGRES_URL` is not configured.
- Production contains 2,367 LIVE keyword rows in the configured database. AI transfer policy restricts 858 Google records; the Wikimedia job has 1,000 available records, one invalid-output batch and 37 pending batches.
- The free OpenRouter model returned invalid output and a resumed Production request timed out at Vercel's 120-second function limit. No full AI classification or Collection completion is claimed.
- The all-source Production Fetch is not yet accepted: the earlier attempt returned timeouts/partial source outcomes. The new lease and job-lifetime fixes still need deployment and a clean Production rerun.
- Production migration from the 300-second to 600-second PostgreSQL job lifetime is intentionally deferred while unexpired jobs exist; the composition retries once the state is idle and fails closed until then.
- YouTube is retained as video evidence only; no query-demand metrics are derived from it.

## Latest verification (2026-12-01)

- Re-ran `Backend/.venv/Scripts/python.exe -m unittest discover -s tests`: 1,349 passed, 7 skipped.
- Production `/api/v1/capabilities` still fails during PostgreSQL composition with `ValueError`; the current production deployment logs do not expose the message, so the root cause is not yet verified.
- Chrome production check: the home page renders but reports PostgreSQL unavailable; `/api/v1/capabilities` is 503 while dashboard bootstrap, Collections highlights and product ideas return 200 with persisted data. The displayed dataset snapshot is marked partial/stale (2,983 unique keywords; 81 classified; 2,286 unknown), so it is not evidence of a successful current Fetch or complete classification.
- A read-only Vercel CLI environment-run could not access 23 production secret values, including database URLs; it returned `DATABASE_URL is required`. No database credentials were printed or copied to a file. Direct DB inspection from this shell remains unavailable.
- Local UI fix: the Keywords selection toolbar now keeps row-selection controls available but hides the “selected 0” text and bulk actions until at least one keyword is selected. Frontend Node suite: 120 passed; `node --check public/app.js` passed. This change is not in Production yet.
- Commit `ed6cad8` adds bounded, sanitized `ValueError` diagnostics, but it has not reached Production. Vercel CLI authentication now works and the existing `trend-scout` project is linked locally.
- Vercel rejected another deployment with `api-deployments-free-per-day` (100/day, 0 remaining; reset 2026-12-02 02:59 UTC). Deleting/recreating a project in the same team would not clear this team deployment quota; no project or database data was deleted.
- Production LIVE Fetch, full AI classification, product suggestion persistence and browser acceptance remain unverified. No timeout or partial-source run is accepted as passing.

- Root cause for the live AI continuation stall: the analysis pipeline yielded after 100 keywords at `ANALYZING_SEMANTIC_MEANING_CONTINUATION`, while frontend polling only auto-resumed `CLASSIFYING_AI_CONTINUATION`; the resume endpoint also only advanced AI batches. The service/API now resumes persisted analysis before classification without refetching sources, and the frontend resumes that stage automatically.
- Regression coverage verifies a 101-keyword job completes analysis after resume and the UI poller advances the analysis continuation. Backend suite: 1,349 passed, 7 skipped; Frontend suite: 120 passed; `node --check public/app.js` and Ruff passed. These fixes remain local until deployment.
- Commit `946c4b3` deployed READY as `dpl_Botw3qvHVP31iRdx57tADs8Aahww`. Production browser test confirms capabilities remains HTTP 503; bounded runtime log now reveals the exact guard failure: `NORMAL_GOOGLE_LIVE_REQUIRES_ITS_SEPARATE_LOCAL_POLICY_AND_STATE`.
- Root cause traced to PostgreSQL composition's intentional 600-second LIVE job lifetime while `DistributedPublicFetch` validated against the default 300-second policy digest. Aligning the facade's expected Vercel PostgreSQL policy to the configured 600-second lifetime; this follow-up still needs regression run and deployment.
- Commit `8a3333d` deployed READY and restored Production `/capabilities` to HTTP 200 with PostgreSQL storage and AI configured. Its resumed analysis timed out at Vercel's 120-second limit; that run is not accepted. The first local recovery draft at batch size 40 still timed out in Production. The stable-cursor fix reconstructs analysis input from exact snapshot evidence links in PostgreSQL (SQLite test fallback scopes by saved collection instant) and recovers expired pages. Initial 10-keyword Production resume took 68.4 seconds and returned HTTP 200; it also exceeded the browser API client's old 65-second timeout. The final local change skips Wikidata enrichment during snapshot recovery, raises the page size to 20, gives resume requests a 110-second client allowance, retries transient poll errors, and discovers a persisted processing Fetch on Production page startup. Targeted regressions pass; full backend suite: 1,350 passed, 7 skipped; Frontend: 122 passed; Ruff and `node --check` pass. The optimized version still needs Production deployment and timing verification.
- On the deployed `300ccad` version, Production runtime and capabilities returned HTTP 200 with PostgreSQL and 2,983 keyword rows. One transient PostgreSQL pool `OperationalError` caused HTTP 503; a subsequent runtime probe recovered to HTTP 200. The current analysis job remains at cursor 10/1,740. No timeout or incomplete analysis is accepted as complete.

## Remaining

- Verify resumed Wikimedia classification and Collection persistence in Production.
- Complete authorized one-click live Fetch acceptance for Wikimedia, Google, Bing and YouTube, keeping source-policy restrictions visible.
- Exercise product suggestions and saved-product persistence.
- Finish UI acceptance, inspect DataForSEO references and remove only unused implementation artifacts, run the relevant suites, and update this record with verified results.
- Latest local changes: increased Product recommendation response budget from 2,048 to 4,096 tokens and tightened the prompt to one concise recommendation per keyword group. Two Production recommendations had previously failed output validation at exactly 2,048 output tokens; rerun after deployment is required to confirm the fix.
- Frontend API timeout now allows up to 110 seconds for long-running AI recommendation submit/resume calls. Backend full suite: 1,350 passed, 7 skipped; Frontend: 122 passed; Ruff passed. Changes are committed/pushed only after final review.
- Vercel deployment is blocked by the team daily deployment limit until the reported reset at 2026-12-02 02:59 UTC. Do not delete/recreate the project: Vercel documents that deletion removes deployments, domains, environment variables and settings, while the exhausted quota is account/team scoped. Retry deployment in the existing project after reset.
- Production follow-up on deployment `dpl_EeSf55Hh8Su6n6jCsc1GRYAYtavU` confirmed the 110-second client allowance does not prevent Vercel's 120-second function timeout. Logs show ingestion 10.9s, algorithm analysis 17.8s, Google Trends analysis 4.5s, classification-input load 8.5s, and taxonomy then ran for over 52s before timeout. The retry returned in 27.8s after partial taxonomy writes. The PostgreSQL taxonomy membership writer has now been changed from per-keyword SELECT/INSERT loops to one guarded `INSERT ... SELECT FROM unnest(...)`, preserving active/auto-match checks, removal feedback and conflict idempotency. Regression test checks a 1,000-row batch uses one database roundtrip and deduplicates repeated pairs. Production verification is still pending.
- Follow-up checks: `Backend/.venv/Scripts/python.exe -m unittest discover -s tests`: 1,350 passed, 7 skipped; `python -m pytest -q tests/test_postgres_collection_store.py`: 2 passed, 13 skipped (test PostgreSQL URL not configured); Ruff and `git diff --check` passed.
## Production follow-up (deployment `911c30f`, 2026-12-01)

- Vercel deployment `dpl_DD8Ko3HwVy4p9EByKM2tGfWAXK6C` is READY and owns `trend-scout-mu.vercel.app`; it includes the batched PostgreSQL taxonomy membership writer.
- Chrome-authenticated Production checks: `/api/v1/capabilities` and `/api/v1/runtime` both returned HTTP 200. Runtime reports PostgreSQL AVAILABLE with 2,983 keyword rows; OpenRouter is configured with `particle-ai/particle-1:free`.
- The 30-minute deployment log window showed successful health requests (capabilities ~3.0s, runtime ~13.7s total) and no taxonomy run. Therefore the earlier per-keyword taxonomy query storm has a deployed mitigation, but Production timing of a complete taxonomy batch has not yet been verified.
- Existing classification job `2ec14c4133cd9023569d3e247cbc85d3` remains PROCESSING: its parent counter reported 30/2,367, with two invalid-output batches, 37 total child batches with many still pending, and `AI_RATE_LIMITED`/`MODEL_UNAVAILABLE`. Because the same snapshot reports 858 policy-restricted rows, 2,367 is not the count eligible for AI transfer. This is not accepted as full classification or successful Collection persistence.
- A Production product recommendation was generated and saved in the existing product library, then confirmed after reload (saved product idea `391e9cfd197d4f6a9dbeef02ccd2f65e`). This passes the product persistence check only.
- No data or Vercel project was deleted. Deleting/recreating the project is not a remedy for the team deployment quota and would remove its project configuration.
- Current acceptance remains 57%; no timeout, partial Fetch, or incomplete AI job is counted as passing.

## Local AI continuation fix (2026-12-01)

- Production traces showed a persisted 40-keyword AI child could spend about 95 seconds in one resume request, then the browser aborted at its 115-second deadline; the child still had invalid structured output. The abort is not accepted as success.
- New Fetch AI jobs are now persisted in groups of at most 8 keywords. Oversized legacy jobs are deterministically repartitioned when their AI lease is resumable; completed or actively leased jobs remain intact, and successful classifications are recovered from the existing result cache. The parent Fetch continues one child per HTTP request.
- Regression checks: Backend full suite 1,352 passed, 7 skipped; Frontend 122 passed; Ruff and `git diff --check` passed. The first full-suite invocation used the repository root and could not import the `scripts` package; rerunning from `Backend/` completed successfully.
- These changes are local and not deployed. Production classification remains incomplete. The last verified snapshot contained 2,367 LIVE keyword rows, of which 858 Google rows were restricted from AI transfer; the resulting AI-permitted population was 1,509 rows. The team deployment quota reset is still required before deployment. Acceptance remains 57%.
- Clean-code audit: no DataForSEO references or named artifacts remain under `Backend/` or `Frontend/`; no provider code was deleted in this pass because there is nothing left to remove there.
- Fallback audit: `Backend/app/ai/openrouter.py` explicitly allowlists only Particle AI's pinned endpoint for PUBLIC_DATA. No fallback model is configured. OpenRouter's current free-model documentation (checked 2026-12-01) states free variants are limited to 50 requests/day and 20/minute, and failed attempts count. For the 1,509 AI-permitted rows, the theoretical minimum is 189 provider requests when each request contains eight rows, or four daily quota windows at 50 requests/day. This is an estimate, not a completion guarantee: cache hits may reduce it, while smaller physical batches and retries may increase it. The 858 policy-restricted Google rows are excluded from AI inference and remain unclassified by this job unless an allowed workflow handles them. [OpenRouter free-model limits](https://openrouter.ai/collections/free-models/)
- I did not enable an unreviewed fallback: OpenRouter documents that LFM3-1.7B free prompts/outputs may be retained and used to train Liquid models, while the TrendScout PUBLIC_DATA adapter currently pins and policy-checks only Particle AI. [LFM3-1.7B free endpoint](https://openrouter.ai/liquid/lfm-3-1.7b:free/)
- Production diagnosis follow-up: the live parent job remains PROCESSING at a reported 59/2,367, with 3 INVALID_OUTPUT children and pending work. The same snapshot lists 858 policy-restricted rows, so the parent counter does not equal the AI-permitted population (1,509). The child job API returned only the status/error code even though sanitized validation diagnostics are persisted internally. The local API now exposes those diagnostics after re-sanitizing them, without provider text or raw responses; this is not yet deployed, so the precise Production schema failure is still unknown.
- Regression verification after the diagnostic API change: Backend full suite 1,352 passed, 7 skipped; Ruff and `git diff --check` passed. Production runtime log queries confirmed the prior 95.3-second resume and two successful model HTTP responses; a one-hour query was rejected by Hobby retention, then the accepted 30-minute window returned the relevant logs.
- Production UI accessibility audit found low contrast in light-theme muted text and a visible brand label that did not match its `aria-label`. Updated the light-theme muted tokens to `#5f6a80` (contrast 4.94:1 against the page canvas) and removed the conflicting logo `aria-label`. Local Lighthouse snapshot on Settings now scores 100 for Accessibility, Best Practices, SEO and Agentic Browsing on desktop and mobile (34 checks passed, 0 failed); Frontend suite: 122 passed and `node --check public/app.js` passed. These UI fixes are local and await Production deployment.
- Production Lighthouse snapshot on Collections independently reproduced the same shared navigation/text contrast and brand accessible-name issues (Accessibility 96; Best Practices, SEO and Agentic Browsing 100). The shared-token/logo correction covers those nodes; post-deploy verification must rerun both Settings and Collections.
- Local Lighthouse snapshot after the shared fix: Collections scored 100 for Accessibility, Best Practices, SEO and Agentic Browsing on desktop and mobile (37 checks passed, 0 failed), matching the Settings result. These were static UI snapshots; they do not replace authenticated Production workflow acceptance.
- Further Production desktop snapshots on Overview, Products, Sources, Runs, Keywords and Algorithms all reproduced the same 96 Accessibility score from the old shared muted-text token and logo name. Products also flagged its info notice; Sources flagged its ready/locked group labels and source status descriptions, all using the muted token. Local snapshots after the fix scored 100 in all four Lighthouse categories on Products (36 checks) and Sources (32 checks), with no failed audits. Final Production UI acceptance still requires post-deploy checks.
