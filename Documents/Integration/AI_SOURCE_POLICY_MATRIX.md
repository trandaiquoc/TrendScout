# AI Source Transfer Policy

Reviewed 2026-12-06. This policy governs transfer to Groq primary and Cloudflare fallback. Fetch rights, local storage, derived metrics, AI transfer and provider retention are separate decisions. Unknown sources and unapproved data fail closed.

| Source | AI classification | AI product recommendations | Notes |
|---|---|---|---|
| Wikimedia Pageviews (`wikimedia_pageviews_top_per_country`) | Allowed only through the central registry, configured server allowlist, transfer approval, current lineage and field projection. | Same gate; recommendations remain evidence-linked hypotheses. | Wikimedia Analytics API data is CC0; keep source ID and traceability. US pageviews do not establish US product demand. |
| Google Trends BigQuery and RSS (`google_web_serp`) | Denied. | Denied. | The shared legacy ID must not grant transfer. Relative-interest, historical scores and RSS evidence remain outside AI until rights and transfer approval are documented. |
| Bing legacy SERP (`bing_web_serp`) or future Webmaster data | Denied. | Denied. | Webmaster site impressions are not platform-wide search statistics. Any future source requires its own reviewed ID and explicit transfer decision. |
| YouTube Data API video search (`youtube_video_search`) | Denied. | Denied. | Retired video-only implementation; do not treat metadata as keyword data. |
| YouTube Search Trends | Denied; no accepted adapter/source contract yet. | Denied; no accepted adapter/source contract yet. | Review the Google Trends provider's data rights and scope before implementing transfer. |
| Wikimedia entity/page text (`wikimedia_entity_context`) | Denied until item-level license and attribution are verified. | Denied. | The Pageviews CC0 grant does not automatically cover article text. |

## Runtime enforcement

`Backend/app/sources/ai_transfer_policy.py` is the central source policy registry. `PUBLIC_DATA` transfer is the intersection of that registry, server configuration, transfer approval and current evidence lineage. Payload construction applies a source-specific field allowlist. A source that is absent from the registry or has no approved fields is blocked; provider fallback never changes the decision.

Google Trends and Bing legacy evidence are denied for both tasks in this version. Do not add either source to an environment allowlist to enable transfer. A future grant requires review of the source terms and retention, a source-specific data contract, and regression tests proving fail-closed behavior. Credentials, raw provider payloads, private Collection text and unapproved cross-source data are never eligible.

## Provider route

The only AI providers are Groq and Cloudflare Workers AI. The intended model IDs are fixed in the application configuration; do not add provider discovery or automatic model selection. Provider privacy terms and account-level settings remain independently relevant and must be reviewed before enabling a transfer.

References: [Wikimedia Analytics API access policy](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/access-policy.html), [Google Trends data FAQ](https://support.google.com/trends/answer/4365533), [Google Terms](https://policies.google.com/terms), [Bing Webmaster API](https://learn.microsoft.com/en-us/bingwebmaster/), [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies), [Groq data use](https://console.groq.com/docs/your-data), [Cloudflare Workers AI data use](https://developers.cloudflare.com/workers-ai/platform/data-usage/).
