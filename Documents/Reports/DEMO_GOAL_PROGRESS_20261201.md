# TrendScout Demo Goal Progress

Updated: 2026-12-01

Overall progress: 47% (work in progress; acceptance scoring is not yet complete).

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

## Remaining

- Verify resumed Wikimedia classification and Collection persistence in Production.
- Complete authorized one-click live Fetch acceptance for Wikimedia, Google, Bing and YouTube, keeping source-policy restrictions visible.
- Exercise product suggestions and saved-product persistence.
- Finish UI acceptance, inspect DataForSEO references and remove only unused implementation artifacts, run the relevant suites, and update this record with verified results.
