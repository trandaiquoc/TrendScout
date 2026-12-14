# TrendScout Dashboard

Browser-native HTML, CSS and JavaScript served by FastAPI at `/dashboard/`. The interface defaults to Vietnamese and Light, supports English and Dark mode, and is responsive. API responses are displayed as untrusted text; missing values remain distinct from zero.

Main views: Overview, Keywords, Collections, Product Recommendations and Sources. Fetch is user-triggered and the server controls which sources are available. The UI shows source status and evidence; it must preserve source metric, observation window, freshness, coverage and limitations. Hot popularity, Trend momentum and Product Opportunity remain separate. Fetch readiness does not imply a positive product recommendation.

Fetch readiness comes from the backend's PostgreSQL operational state. No browser credential input or source API key is required. Gate evidence and current limitations are in [Demo Acceptance](../Documents/DEMO_ACCEPTANCE.md).

## Local workspace migration (in progress)

The dashboard now offers a browser folder workspace in secure Chrome/Edge contexts. It stores versioned records in files, uses commit markers and SHA-256 readback, and supports JSON, JSONL, CSV and ZIP record transfer. The ZIP backup has a manifest and per-file hashes; restore is logical record restore into the selected workspace. The existing YouTube Search Trends Explore CSV is parsed by the current official parser and v5 classifier through a stateless endpoint, then its US scope, Top/Rising metrics, provenance and result are written into the selected folder as an explicit manual import. With a workspace selected, the Collections route switches to local Collection and keyword-membership CRUD while retaining keyword evidence records. In the local loopback runtime, a user-triggered Fetch uses the existing Google Trends BigQuery/RSS and Wikimedia pipeline, admission, quotas and checkpoints; the browser stores per-source snapshots, fetch receipts, keyword evidence and observation lineage in the selected workspace. Google relative interest, RSS traffic buckets and Wikimedia approximate pageviews remain distinct metrics. The new local composition stores operational admission/checkpoint state in private JSON files and digest-checked snapshot blobs, not a database. Fetch stays disabled when that local runtime capability is absent, including the hosted Vercel app. Saved Product Ideas can be searched, edited, favorited, deleted and linked to manually checked HTTPS marketplace references. The Overview reads saved workspace counts, source-record coverage, Collections and product/report highlights without calling the legacy dashboard bootstrap; YouTube Top relative interest and Rising provider growth remain distinct. The Keywords route reads local records with bounded search/filter/paging and local detail; cross-source views/rank sorting is disabled because the values are not comparable. The Algorithm v5 replay panel sends only the selected bounded observation series to a same-origin stateless compute endpoint and stores the returned result in the selected folder.

This remains an incomplete migration. AI classification previews, recommendation jobs and job checkpoints use the local file-backed AI runtime; Reports lists recommendation jobs attached to the active workspace, opens their file-backed results and saves recommendations as workspace Product Ideas. Workspace Dashboard and Sources show saved Fetch, AI job and source-observation summaries; several Collections behaviors and full Dashboard analytics remain incomplete. Local Run History covers saved workspace Fetch receipts/snapshots/observations only. ZIP archive and workspace tests run against an in-memory filesystem; native browser folder E2E, restart and crash recovery have not been accepted. See [Goal 01 progress](../Documents/Reports/GOAL_01_PROGRESS.md). Reopen the folder after browser restart; no browser handle or workspace data is stored in browser databases.

## Structure

- `public/index.html`: application shell and routes.
- `public/modules/`: route views, source details, dashboard, i18n and theme modules.
- `public/styles.css` and `public/phoenix.css`: global and workspace styles.
- FastAPI serves `public/` locally. `Backend/scripts/prepare_vercel.py` stages the static site for Vercel deployment.

## Checks

```powershell
node --check .\public\app.js
```

Provider calls, synthetic fixtures, and saved-data replay are backend responsibilities; reloading the dashboard must not cause a new Fetch.
