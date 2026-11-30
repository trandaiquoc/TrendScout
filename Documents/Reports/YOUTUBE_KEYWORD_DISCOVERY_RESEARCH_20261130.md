# YouTube Keyword Discovery — Read-Only Research

**Status:** Research draft; no source or implementation approved  
**Access date:** 2026-11-30  
**Phase boundary:** This note is separate from MVP acceptance. YouTube discovery implementation remains deferred until the current MVP is complete and separately scoped.

## Question

Can TrendScout add a compliant, explainable source for finding and evaluating emerging YouTube search keywords, especially for the US market?

## Findings

### YouTube Data API v3

`search.list` accepts a supplied `q` string and returns matching video, channel, or playlist resources. It is a query-seeded result search, so it does not discover the candidate query universe by itself and does not report YouTube keyword search volume or a historical demand series. `regionCode=US` asks for results viewable in the US; it does not establish that the authors or viewers are US-based. Each `search.list` call currently costs one unit in its own Search Queries quota bucket, which has a default 100 calls per day; retrieving more pages costs additional calls. [Search: list](https://developers.google.com/youtube/data/reference/rest/v3/search/list), [Quota calculator](https://developers.google.com/youtube/data/determine_quota_cost)

The Data API's public video statistics include fields such as views and likes, not query-level search interest. Search result order and public video statistics should not be relabeled as keyword demand or used to derive a TrendScout score without policy review. YouTube's current general Developer Policies prohibit using API Data to create new or derived metrics unless the client has the required audited analytics use case and explicit permission; permitted data also has retention and refresh rules. [Video resource](https://developers.google.com/youtube/data/reference/rest/v3/videos), [Developer Policies](https://developers.google.com/youtube/terms/developer-policies), [Derived metrics and data storage](https://developers.google.com/youtube/terms/derived-metrics-policy)

**Assessment:** Useful only as a query-seeded video evidence adapter if a separately approved product need exists. It is not a standalone source for keyword discovery or search demand. It requires credentials and quota planning. No credentials or live API calls were used in this research.

### YouTube Studio Trends

YouTube Studio's Trends tab shows audience interest, top searches based on a creator's audience and saved searches, breakout videos, and Shorts content gaps. The documented view is audience-tailored and covers recent periods, so it is not a general population measure of US YouTube demand and may not be available in every country, language, or device context. The public help documentation describes Studio UI usage, not a general-purpose API for this dataset. [Explore trends on YouTube](https://support.google.com/youtube/answer/11962757)

**Assessment:** A useful first-party manual research surface for creators, but not presently evidenced as an automated multi-tenant TrendScout source. Any future integration would need an officially supported API and permission model.

### Google Trends

Google's Trends API is currently an alpha with limited early access. Its published overview advertises a rolling five-year window, regular interval aggregation, geographic and subregional comparisons, and consistently scaled series. The public overview does not establish whether the alpha exposes YouTube Search as a selectable property; that point remains unverified and would need confirmation from Google before any design depended on it. [Google Trends API Alpha](https://developers.google.com/search/apis/trends)

Google Trends help distinguishes searches on YouTube as a search type in the Trends experience. This indicates a potentially relevant data surface, but does not establish API availability, credentials, quota, contractual rights, or export/retention terms for the alpha. [Compare search terms and topics](https://support.google.com/trends/answer/17309543)

**Assessment:** Investigate further only if alpha access is granted and Google confirms the YouTube Search property and terms. Do not treat public UI availability as proof of API access.

### Independent keyword data vendors

DataForSEO documents keyword suggestions and volume/trend metrics based on Google, Bing, Google Ads, and its own data products. Its public documentation describes the data as specific to the requested location/language and endpoint; it does not establish that the metrics represent YouTube searches. [Keywords Data API overview](https://docs.dataforseo.com/v3/keywords_data/overview/), [Google keyword ideas](https://docs.dataforseo.com/v3/dataforseo_labs/google/keyword_ideas/live/)

**Assessment:** Could complement general web-search signals, but must remain labeled as such. It does not satisfy a YouTube-native discovery requirement on the evidence reviewed. No vendor account, pricing, license, or data sample was evaluated.

## Comparison

| Candidate | Candidate discovery | Search demand signal | US interpretation | Access and policy status | Fit for YouTube keyword discovery |
|---|---|---|---|---|---|
| YouTube Data API `search.list` | No; requires a seed query | No query-volume series | Region filters viewable results, not US authorship/audience | API credentials; 100 calls/day in Search Queries bucket by default; derived-metric restrictions apply | Low by itself; possible video-evidence adapter |
| YouTube Studio Trends | Audience/saved-search suggestions in Studio | Audience interest and recent top searches | Audience-dependent; coverage can vary | First-party UI documented; no general public API confirmed | Potentially useful for a creator-owned workflow, not a general US market feed |
| Google Trends API alpha | User supplies terms; related-query details not confirmed by overview | Trends search-interest series | Country/subregion capability documented | Alpha application and access required; YouTube property and terms unconfirmed | Conditional; strongest candidate to investigate if alpha confirms YouTube Search |
| DataForSEO keyword products | Suggestions for documented search sources | Search volume and trends for Google/Bing products | Location/language parameters available | Commercial vendor; price, license and retention not assessed | Not YouTube-native based on reviewed docs |

## Recommendation for a later phase

Keep YouTube keyword discovery as a distinct source and product workflow. First verify whether Google Trends alpha access can provide YouTube Search data and obtain its applicable usage terms. In parallel, assess any proposed vendor using first-party documentation for source attribution, US measurement meaning, query/suggestion coverage, observation window, refresh policy, licensing, retention, cost and API quotas. If using YouTube Data API results, scope them as query-seeded content evidence, preserve provider provenance and retrieval time, and obtain a policy review before creating or storing derived analytics.

Do not combine YouTube result rank, video views or generic web search volume into TrendScout's existing trend score without separately defined and validated metrics. The available evidence does not support calling any reviewed source a complete US YouTube keyword-demand feed.

## Scope and evidence limits

- This was read-only documentation research performed on 2026-11-30; no external API was called.
- No provider credentials, quota, commercial terms, user-specific Studio access, or Google Trends alpha access were available or tested.
- The Google Trends alpha overview does not specify supported search properties or detailed retention terms; those remain open questions.
- This note is not a product approval, an implementation requirement, or a change to MVP scope.
