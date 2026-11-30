# Bing and YouTube Production Fetch Repair — 2026-11-30

## Status

Local implementation and focused offline verification are complete. Production deployment and the two owner-authorized LIVE acceptance Fetches are still pending. The MVP score remains **69/100**; this work has not earned acceptance points yet.

The owner reported that the Production backend environment was repaired. That change has not yet been confirmed by a successful post-change Production readiness read. An earlier GET `/api/v1/capabilities` returned 503, and the corresponding Vercel runtime log recorded `PostgresConnectionError` in `sin1`; this was a database connection failure, not evidence of a missing provider key or exhausted provider quota.

## Root causes addressed

- The Fetch route could append Google Search to a Bing-only request when its preflight candidate lookup returned false. That could turn Bing verification into unrequested Google discovery.
- PostgreSQL Google candidate read failures could be converted to an empty candidate list, obscuring a storage outage as missing evidence.
- The frontend did not recognize `APPROVED_FOR_VERCEL_POSTGRES_RUNTIME` for YouTube defaults and did not filter a source explicitly marked operationally blocked.
- The source catalog's formal `production_readiness` was the only readiness field shown beside current operation status, while provider quota status was not shown consistently on the source card.

## Changes

- Bing requests now retain exactly the selected source IDs. Missing or ineligible retained Google candidates produce `NO_ELIGIBLE_GOOGLE_CANDIDATES`; an unavailable PostgreSQL candidate read produces `GOOGLE_CANDIDATE_STORE_UNAVAILABLE`. Both outcomes report zero Bing provider requests.
- The PostgreSQL Bing candidate loader propagates read failures to the handler rather than silently converting them to an empty successful read. The unused route-level candidate probe was removed.
- Capabilities now distinguish runtime operational availability from the unchanged formal catalog `production_readiness`. Bing and YouTube provider quota remain `UNKNOWN` unless actual provider evidence changes that state; internal budgets remain separate.
- Frontend source selection and defaults recognize the PostgreSQL YouTube approval, exclude blocked or unapproved YouTube, submit the effective selected source list, and display operational and provider quota statuses in VI/EN.

## Local verification

- Backend: `Backend/.venv/Scripts/python.exe -m pytest -q tests/test_bing_handler.py tests/test_vercel_shared_live_fetch.py` — **78 passed, 69 subtests passed**.
- Ruff: focused checks for the six changed Python modules/tests — **passed**.
- Python compileall: focused changed Python modules/tests — **passed**.
- Frontend: `node --test tests/fetch-source-defaults.test.mjs tests/fetch-source-selection.test.mjs` — **41 passed**.
- JavaScript syntax checks for `app.js`, capabilities and both locale modules — **passed**.
- `git diff --check` — **passed**.

These checks use local tests and fixtures. They do not verify Production connectivity, provider credentials, internal admission state, or persisted Production evidence.

## Production acceptance gate

After the tested change is deployed, use the existing authenticated Chrome Production tab and first confirm GET-only readiness, quota/admission state, YouTube policy consent `d6-youtube-v2`, and a fresh eligible LIVE Google candidate persisted in PostgreSQL. If readiness or admission denies the operation, stop and record its exact reason. If ready, run at most one explicitly selected Bing Fetch and one explicitly selected YouTube Search Fetch. Do not retry a provider request; do not run Google discovery, Wikimedia, AI, or Algorithms as part of this acceptance.

For each run, verify the HTTP response, provider request count, accepted/rejected rows, PostgreSQL persistence and lineage/timestamps, Run History, Source Center, Dashboard, and browser Console/Network. Keep the score at **69/100** until that evidence is recorded.
