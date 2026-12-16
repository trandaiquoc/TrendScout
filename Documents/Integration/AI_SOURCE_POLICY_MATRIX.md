# AI Source Transfer Policy

Reviewed 2026-12-16. This policy governs transfer to Groq primary and Cloudflare fallback. Fetch rights, local storage, derived metrics, AI transfer and provider retention are separate decisions. Unknown sources and unapproved data fail closed.

| Source | AI classification | AI product recommendations | Notes |
|---|---|---|---|
| Wikimedia Pageviews (`wikimedia_pageviews_top_per_country`) | Allowed only through the central registry, current lineage and field projection. | Same gate; recommendations remain evidence-linked hypotheses. | Wikimedia Analytics API data is CC0; keep source ID and traceability. US pageviews do not establish US product demand. |
| Google Trends BigQuery and RSS (`google_trends_bulk`) | Allowed only through the central registry for owner-approved `PUBLIC_DATA`, current lineage and source-specific field projection. | Same gate; only minimized, evidence-linked hypotheses. | Approval is limited to normalized keyword, source/dataset, rank and percent gain, compact weekly relative-interest values including NULL state, US/DMA coverage, timestamps and provenance. No raw payload, credentials or unrelated context. Relative interest is not search volume; see G02 and the registry. |
| Legacy Google SERP (`google_web_serp`) | Denied. | Denied. | Historical SERP evidence has no transfer approval. |
| Bing legacy SERP (`bing_web_serp`) or future Webmaster data | Denied. | Denied. | Webmaster site impressions are not platform-wide search statistics. Any future source requires its own reviewed ID and explicit transfer decision. |
| YouTube Data API video search (`youtube_video_search`) | Denied. | Denied. | Retired video-only implementation; do not treat metadata as keyword data. |
| YouTube Search Trends | Denied; no accepted adapter/source contract yet. | Denied; no accepted adapter/source contract yet. | Review the Google Trends provider's data rights and scope before implementing transfer. |
| Wikimedia entity/page text (`wikimedia_entity_context`) | Denied until item-level license and attribution are verified. | Denied. | The Pageviews CC0 grant does not automatically cover article text. |

## Runtime enforcement

`Backend/app/sources/ai_transfer_policy.py` is the central source policy registry. Runtime source permissions are derived from that registry and the selected data profile; environment variables cannot grant or revoke a source. Current evidence lineage and field projection are also required. Payload construction applies a source-specific field allowlist. A source that is absent from the registry or has no approved fields is blocked; provider fallback never changes the decision.

Google Trends BigQuery/RSS has a narrowly scoped `PUBLIC_DATA` approval implemented in `Backend/app/sources/ai_transfer_policy.py`; this does not grant transfer for `STRICT_PRIVATE`, legacy Google SERP, raw provider payloads, credentials, private Collection text, or unapproved cross-source data. Environment variables cannot grant permissions. Bing legacy evidence remains denied. Any expansion requires a source-specific data contract, terms/retention review and fail-closed regression coverage.

## Provider route

The only AI providers are Groq and Cloudflare Workers AI. The intended model IDs are fixed in the application configuration; do not add provider discovery or automatic model selection. Provider privacy terms and account-level settings remain independently relevant and must be reviewed before enabling a transfer.

References: [Wikimedia Analytics API access policy](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/access-policy.html), [Google Trends data FAQ](https://support.google.com/trends/answer/4365533), [Google Terms](https://policies.google.com/terms), [Bing Webmaster API](https://learn.microsoft.com/en-us/bingwebmaster/), [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies), [Groq data use](https://console.groq.com/docs/your-data), [Cloudflare Workers AI data use](https://developers.cloudflare.com/workers-ai/platform/data-usage/).
