# TrendScout Dashboard

Browser-native HTML, CSS and JavaScript served by FastAPI at `/dashboard/`. The interface defaults to Vietnamese and Light, supports English and Dark mode, and is responsive. API responses are displayed as untrusted text; missing values remain distinct from zero.

Main views: Overview, Keywords, Collections, Product Recommendations and Sources. Fetch is user-triggered and the server controls which sources are available. The UI shows source status and evidence; it must preserve source metric, observation window, freshness, coverage and limitations. Hot popularity, Trend momentum and Product Opportunity remain separate. Fetch readiness does not imply a positive product recommendation.

Current blocker: Local dashboard renders, but Fetch is disabled while PostgreSQL reports `POSTGRES_OPERATIONAL_STATE_POLICY_MISMATCH`. No browser credential input or source API key is required. The current gate evidence and remaining work are in [Demo Acceptance](../Documents/DEMO_ACCEPTANCE.md).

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
