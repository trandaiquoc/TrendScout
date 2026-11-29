# MVP progress — 5/100

Only verified acceptance earns points. Work in progress earns none.

- [ ] G1 (10): Navigation, responsive UI, keyboard, VI/EN and themes.
- [ ] G2 (10): Persisted multi-source dashboard, drill-downs and legacy UI removal.
- [ ] G3 (15): Measure and improve startup, API, PostgreSQL and navigation.
- [ ] G4 (10): Compact evidence-based Fetch progress, orchestration and cache-only behavior.
- [ ] G5 (15): Keyword, industry and Collection workflows and links.
- [ ] G6 (10): Niches, consumer topics, social and seasonal calendar.
- [ ] G7 (10): Product opportunities and saved library (4 points verified).
- [ ] G8 (10): Marketplace references, research and comparison (1 point verified).
- [ ] G9 (5): History, watchlist, sources, scheduler and settings.
- [ ] G10 (5): Full browser regression, production deployment and verification.

2026-11-29: Production baseline captured through Chrome DevTools MCP. Dashboard is Wikimedia-centric; Products is keyword-to-AI form; Research is local. The all-source CACHE_ONLY attempt was redirected to YouTube consent; a Wikimedia-only CACHE_ONLY request was accepted (HTTP 202, 15.5 s) and completed successfully with 1,000 cached records; its two observed POSTs took 15.5 s and 41.9 s. End-to-end elapsed time was not captured. One production load measured capabilities 19.5 s and dashboard bootstrap 30.5 s; these are individual browser observations, not diagnosed causes. Local work removes the transient discovery panel and source-specific summary overwrite, adds source coverage links from saved analytics, and avoids treating an invalid API response as a confirmed connection. Isolated Chrome fixture verified source links and source-filtered bootstrap; 71 existing frontend tests pass. An isolated CACHE_ONLY completion test verified that the dashboard rereads persisted bootstrap, keeps the saved count, and does not render the transient discovery list. Production acceptance remains unverified. No provider or AI request was made for testing.

## Verification checklist

- G1: [ ] route/history and filter state [ ] responsive/keyboard [ ] VI/EN and light/dark.
- G2: [ ] source coverage/freshness [ ] keywords, Collections and opportunities drill-down [ ] no transient overwrite or duplicate discovery.
- G3: [ ] cold/warm timings and bottleneck [ ] shell and lazy routes [ ] cached navigation and details.
- G4: [ ] cache-only no provider/AI calls or duplicate data [ ] partial outcomes and phases [ ] bounded durable source processing.
- G5: [ ] keyword search/filter/bulk/detail [ ] industry and Collection links and operations.
- G6: [ ] niches [ ] consumer/social evidence [ ] dated seasonal calendar and configurable lead times.
- G7: [ ] discover candidates from persisted keyword/industry/Collection/niche evidence [ ] recommendation entry points from keyword/Collection/industry/niche/event [x] save a completed recommendation by durable job reference without inference [x] reopen/search/category/status/favorite/paginate saved ideas [x] edit user fields separately from immutable AI snapshot [x] compare/delete saved ideas [x] expose evidence freshness [ ] filter by industry/Collection/created date [ ] link saved ideas to related keyword and Collection details.
- G8: [ ] marketplace references/comparison [ ] prefilled linked Research and workflow.
- G9: [ ] history and watchlist [ ] source catalog [ ] scheduler/settings reflect actual state.
- G10: [ ] full browser regression and timing comparison [ ] commit/push [ ] deployed revision and Production verification.

2026-11-29: Product Library API saves an immutable recommendation snapshot by completed AI job reference, supports idempotent save, search/category/status/favorite filters, paging, separate user edits, compare, delete, and evidence-expiry labels. From a saved idea, the UI creates a prefilled DRAFT in Research with the single related durable keyword (when present), evidence IDs, AI lineage, risks and research steps. API tests (70), frontend tests (77), Ruff and offline Chrome interaction fixtures across 320–1920 px pass; fixtures used a synthetic in-page response, with no provider Fetch or AI inference. Production Chrome DevTools MCP baseline is still the previous deployment: Products has no library yet; the loaded tab reports 2.46 s navigation and 13.51 s capabilities resource (one browser observation, not a controlled cold-load measure). This earns 4/10 G7 and 1/10 G8; candidate discovery, industry/Collection/date filters and direct cross-links remain open. No product record was written to Production.

2026-11-29: Production deployment 4d3811b is READY. Chrome DevTools MCP confirmed the library renders on the direct `/products` route, its persisted-list GET returns HTTP 200 with an empty Production library, and the console has no errors. The first load exceeded the 15 s client timeout while capabilities took 25.2 s; after raising the library read to a bounded 65 s cold-start allowance and adding loading/retry states, a Production read completed in 25.9 s. This correlates with backend startup latency but does not isolate Vercel initialization, database wake/pool, SQL, or transfer time. The failed first read and later manual read were GET-only; no Production records, provider quota or AI inference were used. Candidate discovery, Industry/Collection/date filtering, full browser flows and causes of slow startup remain open.

2026-11-29: A cache-only continuation transferred about 221 KB and spent most time before the first response byte; the subsequent Collections recovery retried and returned 503. An opt-in compact status projection now omits transient discovery for the shared frontend; legacy clients retain the default response. Offline projection, API and frontend tests pass. Production size and latency after deployment are not yet measured; recovery failure cause remains open.

2026-11-29: Production alias is READY at 179ce84. A subsequent reload measured capabilities 16.6 s and bootstrap 21.4 s (single observation); persisted coverage showed Wikimedia and Google. A stale Collections job remained at ANALYZING_SEMANTIC_MEANING after two logged 120 s function timeouts. Local work adds a five-minute session-only aggregate overview cache; a delayed-bootstrap Chrome fixture verified cached display and replacement by the server response. Production deployment 39ebb56 is READY. Chrome showed the previously saved 2,076-keyword aggregate immediately on reload, labeled cached while backend was checking; the preceding bootstrap took 21.8 s and capabilities 12.6 s. No provider Fetch or AI inference was used.

2026-11-29: Collections recovery reached ANALYZING_SEMANTIC_MEANING before the 120 s runtime timeout. Local work reuses taxonomy IDs within each processing pass and logs bounded cache-processing phase durations without records or credentials; it does not yet prove the timeout cause. A Chrome fixture verified that an unsuccessful saved-data update is shown separately from successful source completion, with a Run History link.

2026-11-29: Local CACHE_ONLY processing now carries the job mode into Collections, suppresses AI inference, and reuses unchanged inputs without resuming pending algorithms. Existing LIVE recovery still permits its prior analysis path. Offline tests cover both paths; production verification and the timeout diagnosis remain open.

2026-11-29: After deployment 244c4a4 became READY, Chrome DevTools MCP verified a Wikimedia-only CACHE_ONLY request in Production: 1/1 source completed, 1,000 records came from cache, and the technical receipt reported 0 provider requests. This confirms the provider boundary for this run. Production did not expose a model-call counter, and the Collections recovery endpoint was not invoked, so this does not independently verify the AI-inference guard or resolve the stale LIVE Collections timeout; G4 and G10 remain open.

2026-11-29: Product hypothesis cards now have an explicit action to save their rationale, market framing, risks, research steps, and source evidence as a DRAFT in the existing editable Product Research library. A single known related keyword remains linked; multi-keyword hypotheses keep keyword names in evidence notes without inventing a single relationship. Offline payload tests pass (4/4), the complete frontend Node suite passes (77/77), JavaScript syntax checks and `git diff --check` pass, and Vercel static staging matches the edited source. No provider or AI inference was used. The save interaction has not yet been browser-verified, and G7/G10 remain open; overall verified acceptance remains 0/100.
