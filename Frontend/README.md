# TrendScout Dashboard

The dashboard is a browser-native HTML, CSS, and JavaScript workspace served by FastAPI at **/dashboard/**. Its primary views are Overview, Keywords, Collections, Product recommendations, Sources, and Settings; Advanced contains Run History and Algorithms. Fetch selects available sources and reports source-specific outcomes. Product recommendations use saved keyword or Collection signals and keep supporting evidence visible. Legacy paths redirect into the current views. It uses native ES modules; no frontend framework, npm install, or local bundling step is required.

## Run locally

From the repository root, run `..\start.ps1` to start the normal multi-source LIVE composition on loopback with one worker and local storage. It makes Wikimedia, Google Trends/Google Search, Bing Search and YouTube Search available when their credentials are configured. Google/Bing use `SERPAPI_API_KEY`; YouTube uses `YOUTUBE_API_KEY` from the root `.env` file. Startup does not contact providers; collection starts only after Fetch is selected. Server-owned quotas, the YouTube schedule and policy consent remain in force. Set `TREND_SCOUT_DEMO_PORT` to choose another port. This launcher selects LIVE, not synthetic fixtures. See the [Backend README](../Backend/README.md) for dependencies and the runtime boundary.

The workspace defaults to Light and Vietnamese. Theme and locale preferences persist in this browser under **trendscout.theme** and **trendscout.locale**; these keys contain only **light/dark** and **vi/en**. No credential, API key, Run ID, or user data is written to browser storage.

For reloads within the same tab, a five-minute session cache stores only aggregate keyword counts and the last-fetch timestamp. The overview labels this saved summary while it revalidates; it does not mark the backend connected from the cache. No keyword content or source records are stored there.

For reloads, the browser also keeps a versioned copy of the public capabilities response. It can render the last known Fetch readiness immediately while a background check runs; stale status is labelled, and the server still validates policy, approval, and quota on every Fetch. This cache contains no credentials, Fetch IDs, run results, or private user data. Reloading never submits a Fetch; Run History offers an explicit **Continue Fetch** action for a recovered durable job and resubmits its stored source scope so the server can join the queued job and reuse its checkpoints.

To use a different port, set `$env:TREND_SCOUT_DEMO_PORT = '8123'` before running `.\start.ps1`. Startup does not fetch provider data. Choose **Collections / Bộ sưu tập** to search and manage saved keywords. **Chưa xếp vào Bộ sưu tập / Not in a Collection** is the place for eligible keywords that have not been organized. Search, sorting, filters and paging read the local database only. **Organize saved keywords again / Sắp xếp lại từ khóa từ dữ liệu đã lưu** uses evidence already saved. Create, edit, merge and delete operate on the local Collections database; merge and delete require confirmation.

Collection counts show keywords placed directly in a Collection; parent counts include unique keywords in subcollections. Missing counts display as unavailable, not zero. Keyword details keep source records, analysis results and data limitations collapsed until opened. Wikimedia pageviews are approximate observed pageviews; they do not measure search volume or purchase intent.

Collection detail can calculate and save a **Top observed keywords** snapshot. It ranks only records with a recognized numeric metric inside the same source, unit, observation date, and provider scope, and requires at least three comparable keywords. The ranking is descriptive, not a growth score; a single observation remains `INSUFFICIENT_BASELINE`. A provider country scope such as `US` does not prove that the audience is located there or represent US demand. Source metrics without a compatible numeric measure remain unranked.

After a Fetch, source progress is shown separately from dataset materialization, algorithm processing, AI classification, and Collection updates. AI jobs can remain pending, be policy-restricted, rate-limited, or deferred; the UI shows counts and retry time when the server reports them. Product recommendations can start from saved keywords or a Collection. Opening the Products view does not request inference. Regeneration is a deliberate action and consumes shared quota; cached results are labeled. Product output is an evidence-linked hypothesis, not a validated sales or market claim.

## Frontend structure

- **public/index.html** contains the semantic workspace shell and all ten views.
- **public/styles.css** supplies the shared foundations; **public/phoenix.css** supplies the rebuilt shell and workspace layouts, Light/Dark presentation, and responsive refinements.
- **public/app.js** composes shared views and capability state; focused modules handle Fetch, AI recommendations, source details, settings tabs, and Run History.
- **public/modules/api.js** is the single HTTP boundary. It issues same-origin GET/POST requests with a bounded timeout and validates JSON/HTTP errors. Fetch submission and checkpoint-recovery POSTs use the Vercel function deadline; only the idempotent Fetch controller retries them with the same request key.
- **public/modules/capabilities.js** loads server-owned source and Fetch readiness and stores the last-known public response for immediate, stale-labelled rendering after reload.
- **public/modules/fetch.js** owns the anonymous, idempotent Fetch, bounded status polling, automatic same-key recovery after transient errors or lease expiry, and explicit recovery of a durable job. Hosted LIVE starts the first bounded source slice after enqueue acknowledgement. Each successful continuation response reports whether the slice returned the durable job to the queue, so the browser can start the next slice without an intervening status GET; deferred, concurrent, terminal, and uncertain work still uses the status endpoint.
- **public/modules/format.js** formats dates and numbers for the selected locale.
- **public/modules/theme.js** and **public/modules/i18n.js** manage display preferences.
- **public/modules/i18n/vi.js** and **public/modules/i18n/en.js** are separate user-facing copy catalogs.

The browser safely renders API values as text and only links to validated HTTPS Wikimedia-family hosts. Missing values remain distinct from zero. Run, keyword, and detail reads preserve API pagination and source evidence; stale, synthetic, partial, and failed runs remain labeled. Synthetic fixtures are not selected by the Windows launcher.

## Fetch and source readiness

The local dashboard has no account login or registration. It reads `GET /api/v1/capabilities` anonymously. The Windows launcher runs local multi-source LIVE mode; Fetch uses the bounded `POST /api/v1/fetches` contract and backend-selected source scope. Fixture-based synthetic behavior is separate from this launcher. The browser creates an idempotency key in memory and never stores provider credentials. The current hosted Production deployment is protected by SSO; provider credentials remain in the hosting environment. Keep Deployment Protection enabled for Production.

The hosting access gate protects the Production dashboard and API before requests reach the application. Local development does not use the Production access gate. Legacy operator routes retain their separate authorization requirements.

The legacy `POST /api/runs` route remains separate and still requires its operator Bearer token; its process-backed RunService is not started in hosted Functions. The bounded `POST /api/v1/fetches` route accepts an optional source selection; the backend enforces the allowed source set, query plan, request budget, and runtime mode. Current Production uses the PostgreSQL live composition for durable Fetch state, checkpoints, source cache, quota state, and Collections. It fails closed if that composition is unavailable; it does not fall back to the legacy Firestore implementation. The older Firestore composition remains in the repository for explicit legacy workflows. Production source execution is bounded and resumes from durable checkpoints; cache-only recovery reuses retained LIVE checkpoints without running provider adapters. Google and Bing refreshes honor their saved schedule, admission, and provider quota accounting. Bing may consume the completed same-job Google checkpoint while preserving Google provenance. The YouTube policy remains versioned; the user accepts or revokes it in Settings, and the browser sends only its version with YouTube Fetch requests. Local synthetic Google, Bing, and YouTube fixtures use MockTransport and do not call those providers.

Source status is deliberately limited to runtime capability and returned source evidence:

- **Wikimedia Pageviews:** normal local LIVE composition is available; individual Fetch requests can fail or return partial/cached data. The dashboard distinguishes LIVE from cached delivery.
- **YouTube, Google Search, and Bing Search:** the Windows LIVE profile enables these when the corresponding credentials are present and runtime gates pass. Capability readiness does not verify that a provider will accept a request; quota, schedule, consent and provider errors can still prevent or limit a Fetch.

Capability data distinguishes adapter implementation from approval, configuration, live verification, and source limitations. The interface does not treat a failed capability request as evidence that a provider is unconfigured. Product recommendations disclose when outputs are hypotheses and show the source evidence returned by the server.

## Static assets and Vercel

Local FastAPI serves the files under Frontend/public at /dashboard/. The Vercel build runs Backend/scripts/prepare_vercel.py and stages the same non-hidden files under Backend/public/dashboard. Vercel FastAPI static CDN is enabled and excludes those files from the Python Function bundle; Backend/vercel.json redirects / to /dashboard/. The FastAPI mount remains available for local runs and as the configured application path. Private run data stays behind its protected API boundary.

## Checks

From the repository root, run:

    .\verify_offline_readiness.ps1

This Windows-native script runs backend regressions, Golden seeds, JavaScript syntax checks, offline Chrome workspace/keyboard/mobile checks, synthetic pipeline integration, and bounded fake-storage workloads. It does not contact Wikimedia, YouTube, search providers, Firestore, or Vercel. See the [Backend README](../Backend/README.md) for API, legacy operator authorization, public Fetch limits, storage, and deployment constraints.
