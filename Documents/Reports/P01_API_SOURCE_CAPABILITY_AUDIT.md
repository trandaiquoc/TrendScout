# P01 — TrendScout API & Data Source Capability Audit

**Ngày kiểm tra tài liệu bên ngoài:** 2026-12-11 (Asia/Saigon).
**Phạm vi:** research-only; không gọi API bằng credentials, không đăng ký/tạo tài khoản, không thay đổi code, ENV, dịch vụ hoặc database.
**Trạng thái báo cáo:** đánh giá khả năng và bằng chứng hiện có; không phải phê duyệt nguồn hay xác nhận tuân thủ pháp lý.

## 1. Executive Summary

TrendScout cần phát hiện ứng viên từ tín hiệu trending trước, xác minh có chọn lọc, rồi đối chiếu sản phẩm thương mại. Không có một API công khai nào vừa đại diện cho toàn bộ nhu cầu tìm kiếm Mỹ, vừa cung cấp rising keywords, vừa chứng minh khả năng bán/xuất khẩu sản phẩm.

Ưu tiên nguồn cho giai đoạn tiếp theo:

1. **Duy trì Google Trends BigQuery Public Dataset + RSS US** như lớp khám phá/continuity đã có bằng chứng LIVE trong acceptance report. BigQuery cho Top/Rising terms và chuỗi điểm theo DMA; RSS là feed hẹp, không có volume chính xác hay lịch sử. Đây là các metric riêng.
2. **Xin quyền Pinterest Trends API** để đánh giá thêm nhu cầu tìm kiếm theo khuynh hướng mua sắm. Endpoint có US, Top/Growing, growth WoW/MoM/YoY và chuỗi search volume tương đối 52 tuần. Đây là ứng viên mới có độ khớp cao, nhưng API dành cho agencies/enterprise/partner platforms; TrendScout chưa có quyền hoặc adapter.
3. **Xin quyền chính thức Google Trends API Alpha** nếu hồ sơ/use case đủ điều kiện. API hứa hẹn interest scale nhất quán, nhiều năm và geo; truy cập giới hạn theo application, không có bằng chứng TrendScout đã được mời/duyệt. Dùng làm xác minh rising sau khi nhận quyền.
4. **Chỉ dùng Microsoft Advertising Ad Insight sau khi owner xác nhận tài khoản/điều kiện thương mại.** Nó trả keyword ideas và monthly searches của Microsoft Advertising Search Network, không phải Bing toàn nền tảng hay nguồn trending.
5. **Chọn một SERP provider trả phí** cho một số ít candidate, không phải hàng nghìn từ khóa. DataForSEO đang công bố từ $0.0006/SERP trang 10 kết quả ở standard queue và $0.002 ở live queue; dùng để xác minh kết quả/xu hướng thương mại trong SERP, không coi thứ hạng là volume.
6. **eBay Browse API** chỉ nên là lớp kiểm chứng sản phẩm/listing của các keyword đã qua vòng trend. Không phải nguồn demand/trend; Amazon SP-API và Google Merchant API chủ yếu phục vụ catalog/listing của seller/merchant đã có quyền.

Các blockers cần owner lưu ý:

- `git fetch origin` thành công; `HEAD = origin/main = 3814910d1ae67a9688a96d8eaa05f3e2cec68625`, khác baseline hash `98df1dc5bbab046177a1a525454e656cc2127a33` được cung cấp. Branch không phân kỳ với origin/main. Working tree có thay đổi chưa commit tại `Documents/DEMO_ACCEPTANCE.md` (12 dòng); đã bảo toàn.
- Báo cáo acceptance hiện mô tả Production Google + PostgreSQL runtime, nhưng mục tiêu đích trong yêu cầu là Local-First File-Based Workspace, không có DB runtime. Đây là khác biệt giữa trạng thái hiện tại và kiến trúc đích; P01 không đổi hạ tầng.
- Microsoft Ads bị **BLOCKED EXTERNAL**: thiếu OAuth/app, developer token production và account authorization; chưa có guarded end-to-end Fetch/persistence. Không có LIVE call.
- YouTube Search CSV đã được parse từ export thật nhưng import/readback production trả 404; PostgreSQL runtime bị khóa/quota timeout; Google Trends API Alpha chưa có credential/access và contract công khai còn giới hạn. Đây không phải tự động Fetch LIVE.
- YouTube Data API video metadata không phải YouTube keyword search; API video-search cũ đã retire trong phạm vi target architecture. Không có bằng chứng API chính thức cung cấp bulk Top/Rising YouTube Search terms cho TrendScout.

## 2. Source Capability Matrix

**Trạng thái tách biệt:** API = API/endpoint có tồn tại; Access = yêu cầu cấp quyền và tình trạng TrendScout; Fit = phù hợp nghiệp vụ; LIVE = bằng chứng request thật được ghi trong repo. “Không xác minh” không đồng nghĩa “không thể”. Các phân loại cuối bảng là trạng thái hành động: READY TO CONFIGURE, NEEDS APPROVAL, PAID PROVIDER, RESTRICTED ACCESS, NOT SUITABLE, BLOCKED.

| Source / API provider | API / quyền truy cập; US, trend & keyword | Pagination / quota / giá | Data rights / fit algorithm v5 | Hiện trạng repo / LIVE evidence / giới hạn | Recommendation |
|---|---|---|---|---|---|
| Google Trends BigQuery Public Dataset / Google Cloud | API BigQuery REST; Google public dataset có `top_terms`, US, daily Top 25 và DMA. Có từ khóa Top/Rising nhưng chỉ tập được chọn, không query tùy ý. Cần project, billing project và auth. | SQL có thể giới hạn ngày/DMA/term; quota và giá theo bytes scan. 1 TiB query/tháng miễn phí theo pricing hiện hành; sau đó từ $6.25/TiB. | Interest score/rank/gain, không phải absolute search volume. Hợp v5 khi giữ source/metric/cohort/provenance và baseline tương thích. Dataset công khai không tự cấp quyền tái phân phối dữ liệu nguyên bản. | Có adapter BigQuery; latest acceptance ghi LIVE Fetch G1/G9, 3 provider requests ở G9, 215 MB scan; acceptance ghi snapshot/provider metadata rõ. Repo hiện có PostgreSQL implementation, trái kiến trúc đích local-first. | **READY TO CONFIGURE** — duy trì nguồn khám phá đã xác minh; P02 phải quyết định local file persistence. |
| Google Trends RSS / Google | RSS feed `trends.google.com/trending/rss?geo=US`; công khai, không API key. Top/current trend feed; không tìm theo keyword tùy ý, không phải API history. | Một GET/feed poll; không có quota/SLA/pricing API được công bố. Chi phí trực tiếp không xác định; không assume unlimited. | Provider traffic bucket/relative trend signal, article links, thời điểm item; không search volume chính xác. Dùng discovery/candidate, không dùng làm baseline volume. | Có RSS adapter; acceptance ghi HTTP 200, 10 items, 1 request trong Fetch. Giới hạn feed nhỏ; thời điểm collection không đồng nghĩa provider observation time. | **READY TO CONFIGURE** — giữ ở lớp khám phá, biểu diễn coverage hạn chế. |
| Google Trends API Alpha / Google | API chính thức alpha, đăng ký tester. Tài liệu công bố rolling 5 năm, daily/weekly/monthly/yearly, country/subregion, consistently scaled interest; không công bố contract đầy đủ ở public page. US có trong geo capability chung nhưng phải xác minh khi được cấp. | Quota, pagination, giá, retention/API terms chi tiết và account quota chưa công khai trên trang alpha đã xem; không có giá được xác minh. | Tốt nhất trong các lựa chọn để đo momentum/seasonality tương đối sau khi kiểm soát comparability. Không trả absolute search count/purchase intent. | Không adapter/credential/access LIVE được xác minh; acceptance ghi chưa có Alpha env key/contract. | **NEEDS APPROVAL / BLOCKED** — owner có thể nộp đơn nếu chấp nhận quyền truy cập alpha chưa chắc chắn; chưa xây dựa trên giả định được cấp. |
| Google Search — Search Console | Official Search Analytics API; OAuth; property phải verified. Trả impressions/clicks/CTR/position theo query/country/page/date cho website của owner. | Pagination theo `startRow`/`rowLimit`, dữ liệu top rows; API quota nội bộ, không phải công cụ keyword market research. API không có phí riêng được công bố. | US country dimension cho traffic site cụ thể; đo impression/click của site, không tổng search volume toàn thị trường. Fit tốt làm first-party context, yếu cho discovery/export market. | Không adapter/use case TrendScout đã xác minh. Không có live evidence. | **NOT SUITABLE** cho market-wide discovery; nếu owner có site phù hợp, đánh giá riêng cho first-party evidence. |
| Google Search — Custom Search JSON | Official endpoint tồn tại nhưng đóng cho khách hàng mới; API key + Programmable Search Engine. | Tối đa 10k queries/day cho khách hàng còn lại; 100/day free, sau đó $5/1k. Dừng dịch vụ ngày 2027-01-01. | SERP result documents/URLs, không trend/search volume. | Không triển khai. Sắp discontinuation, không phù hợp đăng ký mới. | **NOT SUITABLE** — không đăng ký mới; chuyển sang SERP provider có hợp đồng. |
| Bing Search API / Microsoft | Official Bing Search APIs đã retired 2025-08-11; signup và instances bị decommission. Grounding with Bing Search thuộc Azure AI Agents là sản phẩm grounding cho AI, không API trả SERP keyword dataset thay thế. | Bing Search API không còn quota/pricing khả dụng cho khách mới. | Không thể làm nguồn SERP hay trend. | Không có LIVE khả dụng hiện tại. Repo acceptance ghi Bing Webmaster `GetRelatedKeywords` từng HTTP 200 nhưng không record/metric; website verification làm dữ liệu site-bound. Legacy Bing path bị retire. | **NOT SUITABLE** — không lập kế hoạch cho Bing Web Search API retired. |
| Microsoft Advertising Ad Insight | Official SOAP/REST Ad Insight; OAuth user token, developer token, Customer ID/Account ID, account authorization. `GetKeywordIdeas` nhận seed, US location, language, network, date range. | Đến 3,000 idea results/request theo tài liệu; monthly search counts và competition/CPC/bid fields tùy attributes. Tháng trước có thể trễ tới 72 giờ. Numeric call quota/account billing chưa được xác minh; không tự gán quota/pricing. | Search counts là Microsoft Advertising Search Network, network selection có thể gồm syndication; không Bing-only, không absolute Google/US market volume. Monthly cohort phù hợp v5 riêng với `searches_per_month`. Commercial demand proxy, không chứng minh giao dịch. | Adapter/request contract và parser có một phần; không admission/ledger/production persistence; không credentials/access; không gửi LIVE request. Acceptance đánh dấu G2 BLOCKED EXTERNAL. | **BLOCKED / NEEDS APPROVAL** — đăng ký/chỉ bật sau owner xác nhận tài khoản quảng cáo và quyền dùng dữ liệu; không cần trước Pinterest/Trends. |
| SERP provider: DataForSEO Google Organic | API v3 trả organic SERP theo query/location/language; credential account. US geo targeting. Candidate query only; result rank/snippets/features, not trend feed. | Standard queue ~5 min, $0.0006 per 10-result SERP; Live $0.002/SERP (pricing checked 2026-12-11); paged depth costs additional. No TrendScout quota. | Page/rank evidence useful for selective commercial-intent/category validation; rank is not volume, click, engagement or purchase. Contract/data retention terms require review. | No adapter or LIVE evidence found. | **PAID PROVIDER** — thử theo candidate đã xếp hạng; không batch hàng nghìn từ khóa. |
| SERP provider: SerpApi / provider | Commercial Google Search API. Public price page consulted exposes plan rates but full plan values can change; sales contact for higher enterprise tier. | Price depends on current plan/credit use. Do not reuse older quoted prices; obtain current quote at decision time. | Similar selective SERP confirmation; provider’s proxy/data rights and storage terms must be reviewed. | No implementation or LIVE evidence. | **PAID PROVIDER** — alternate quote if DataForSEO terms/quality fail. |
| YouTube Data API v3 / Google | `search.list` official; API key for public search, OAuth for user data. `regionCode=US` localizes results; query returns matching videos/channels/playlists, not search query volume or trending keywords. | Default 100 `search.list` calls/day (one unit/call in Search Queries bucket); page fetch is another call. Other endpoints use 10,000 units/day combined. No API call dollar price, quota increase by review. | Video metadata/view counts are platform-video metrics; not YouTube Search frequency. API policies restrict use, aggregation, storing and deletion; separate approval needed for computed metrics. | Old video-only adapter retired; YouTube excluded from keyword extraction/scoring. No API LIVE evidence in current acceptance. | **NOT SUITABLE** for keyword trend measurement; do not revive video search for this purpose. |
| YouTube Search Trends CSV / Google Trends Explore UI | Human export of `relatedQueries.csv`; no official documented bulk API contract for programmatic export. US/property/date selected in UI, but CSV itself lacks those parameters. | Manual export; no API pagination/quota/pricing. | UI CSV reports Top/Rising related queries in selected scope; useful exploratory Google Trends evidence only if operator records declared scope separately. Rights/retention terms need source policy. | Real CSV parser/import flow exists locally and prior report recorded real 676-byte export/43 unique rows, but Production latest import endpoint returned 404 and DB runtime was unavailable. Not automated LIVE Fetch. | **BLOCKED** for automation; **NEEDS APPROVAL** for future controlled manual import and data policy. |
| TikTok Research API | Official `/v2/research/video/query/`; approved researcher project/client credential, OAuth client token. Supports US registered creator region and keyword/hashtag/date filters; not open to commercial products. | Public FAQ currently states 1,000 requests/day and up to 100 records/request; cursor/search_id paging; archived index delays up to 48h and metrics may lag 10 days. No fee disclosed for approved research. | Views/likes/comments plus queryable creator region; subset of public data, not US consumer demand. Commercial/nonprofit product goal does not fit research eligibility. | No adapter or TrendScout approval. | **RESTRICTED ACCESS / NOT SUITABLE** for commercial TrendScout; avoid Research API. |
| Facebook / Meta Graph API | Graph API requires app, access token, permissions and App Review. Public Content Library/API is separate researcher product in Secure Research Environment. | Rate limits depend on app/use case; no universal request quota/pricing. Content Library approved institutions only. | General Graph API is not platform-wide public keyword search. Meta Content Library can search public post text and trend frequency but selected subset/research environment; limited/filtered representativeness. | No adapter/approval/live evidence. | **RESTRICTED ACCESS** — not a near-term commercial source. |
| Instagram / Meta Graph + Content Library | Instagram API centered on authorized professional accounts; hashtag search/Business Discovery have permissions/rate limits. Research Content Library API allows keyword search of selected public accounts with institutional approval. | Meta rate limits/app review; Content Library API has paging but no public universal quota/price. | Engagement and post frequency, not search demand; visible subset/eligible accounts, possible language/creator selection bias. | No adapter/approval/live evidence. | **RESTRICTED ACCESS** — research-only route needs institutional fit; ordinary API does not deliver market-wide trend. |
| Pinterest Trends API / Pinterest | Official `GET /v5/trends/keywords/{region}/top/{trend_type}`; US region and `top`/`growing`; OAuth and approved API app, intended for agencies/enterprise/partner platforms. | Up to 50 trends/call, today only (no historical date querying); universal limits are Trial 1,000 requests/day and Standard 100 requests/second/user/app; `trends_read` category is Trial 1,000/day and Standard 60/minute/user/app. No direct API fee published; approval/tier dependent. | Returns keyword, rounded percent growth WoW/MoM/YoY and weekly relative search volume series over ~1 year. Strong momentum/seasonality and product interest proxy, but Pinterest audience only and no absolute market size. | No adapter/credentials/approval/LIVE evidence. | **NEEDS APPROVAL** — strongest next source application for tangible-product discovery; verify Trial/Standard access and rights before integration. |
| X API | Official Posts Search endpoints; developer app/bearer auth. Recent Search covers 7 days; full archive under higher access. US geo/language filters may not prove author/audience location. | Cursor pagination and endpoint limits; pricing in current credit/pay-per-use model is consumption based and varies by endpoint/entitlement. Check console pricing before any estimate. | Post volume/engagement/momentum within X; not search demand. Severe conversation/population bias; commercial storage and redistribution terms apply. | No adapter, account or LIVE evidence. | **PAID PROVIDER / NEEDS APPROVAL** — lower priority than Pinterest/Trends. |
| Reddit Data API | OAuth app/client; public post search `/search`; account approval/access policies. US location cannot be reliably derived from post data. | Search results paginate (`after`, `before`, max 100); limits provider-controlled. Free use only within expressly allowed terms; commercial purpose needs separate agreement; no commercial price public. | Post counts, votes, comments indicate community engagement, not search demand or sales. Retention and deletion duties; no commercial data use without approval. | No adapter, credentials, commercial approval or LIVE evidence. | **RESTRICTED ACCESS / NEEDS APPROVAL** — pursue only after written commercial agreement. |
| Wikimedia Pageviews API | Official Wikimedia Analytics API; no account key commonly required, descriptive User-Agent required. US country top pages/day, not search keywords. | Daily country endpoint and limited recent/history endpoints; no guaranteed snapshot of keyword demand. Public service access; follow documented policy/rate limits; no API fee. | Pageviews, ranks, censored top-list items. In repo explicitly marked approximate `views_ceil`, top-list-only. Useful corroboration/seasonality for named entities, weak product intent. | Adapter and guarded live gateway; acceptance G4 records past LIVE snapshot (not refetched in P01). | **READY TO CONFIGURE** as corroboration only; not a primary keyword search source. |
| Google Shopping / Merchant API | Official Merchant API exposes products processed in the authenticated Merchant Center account. It is not public product search/trend discovery. Google Shopping web interface has no public general product trends API verified. | Account/project OAuth; endpoint-specific quota. No general product-discovery price is published. | Seller catalog/prices/listings, not market-wide demand; useful to owner’s own store only. | No adapter/account/LIVE evidence. | **NOT SUITABLE** for public market discovery. |
| eBay Browse API | Official `GET /buy/browse/v1/item_summary/search`; application OAuth token, eBay Developer Program; marketplace ID `EBAY_US`. Keyword/product/category search and US listings. | `limit`/`offset`; max 10,000 items. API call limits depend on production eligibility; no single universal quota/price verified here. | Listing price/condition/seller/availability/product aspects: supply/competition proxy, not demand or sales volume. eBay marketplace scope only. | No adapter or LIVE evidence. | **NEEDS APPROVAL** — optional product evidence after candidate selection. |
| Amazon SP-API / Catalog Items | Official Catalog Items API; register SP-API developer, OAuth LWA authorization from selling partner; many operations require seller/vendor roles. Search catalog/items owned by Amazon marketplace. | Operation-specific usage plans/quotas and roles; no general public keyword-trend endpoint or universal cost. | Product taxonomy/catalog/sales-rank where allowed, not public consumer keyword demand. Rights/user authorization constrain retention/use. | No adapter/account/LIVE evidence. | **NOT SUITABLE** as initial discovery source; revisit only for a seller-authorized catalog workflow. |
| Google Ads Keyword Planner API (additional alternative) | Official Google Ads API `KeywordPlanIdeaService.GenerateKeywordIdeas` and `GenerateKeywordHistoricalMetrics`; OAuth developer token and Google Ads account access. Geo/language/network targeting. | API quota/service limits depend on developer token/access level; no per-call fee documented, but advertiser account/permission requirements apply. Ideas returned by stream; bounded request and service quotas. | Monthly search estimates/competition/CPC (rounded/aggregated), useful demand validation and product category expansion; not real-time momentum and not Google Search exact counts. Keep separate metric cohort. | No implementation/ENV/LIVE evidence. | **NEEDS APPROVAL** — compare against Microsoft Ads only if account access and expected coverage justify another ad-platform source. |
| U.S. Census International Trade API (additional commercial evidence) | Official `api.census.gov/data/timeseries/intltrade/{imports,exports}/hs` and related HS/NAICS/end-use tables; public US trade time series, queryable by commodity, month, country/district/state. API key may be needed for higher-volume usage; no TrendScout access configured. | Query parameters/geography and time-series; API limits vary by Census service/key, verify before scheduled use. No per-query fee published for this endpoint. | Monthly import/export value, quantity/weight and transportation by HS code can test category market scale/trade direction and possible export saturation. It is trade-flow evidence, not retail demand, keyword trend or proof that a specific product is viable. Highly useful downstream after trend-to-HS mapping. | No adapter/ENV/LIVE evidence. | **READY TO CONFIGURE** as an official public-statistics candidate, subject to product/HS mapping; prioritize after discovery sources and before paid marketplace enrichment. |
| Nextdoor Displaying Content API (additional local signal) | Official keyword/location search for public posts, events and Marketplace listings; Trending Posts endpoint returns top 100 engaging posts per city. US server. OAuth client credentials supplied only after application; API currently closed beta/access request. | Pagination/API quotas and price not published on public pages reviewed; case-by-case access. | Local post engagement/listings can help product-category and geography research, but a city feed cannot establish national US demand. | No adapter/access/LIVE evidence. | **RESTRICTED ACCESS / NEEDS APPROVAL** — interesting local triangulation only if provider approves commercial use. |
| Threads keyword search (additional Meta API) | Official keyword search for public Threads posts with approved `threads_keyword_search` permission; otherwise scope is much narrower. OAuth/app review. | Docs in current repo research catalog report 2,200 queries/user/rolling 24h; verify against latest endpoint docs at application time. | Post frequency/engagement, not search demand or representative US market coverage. Meta terms apply. | No adapter/access/LIVE evidence. | **NEEDS APPROVAL** — lower priority than Pinterest and official search interest. |

### Status summary (not an approval)

| Source | API_AVAILABLE | ACCESS_AVAILABLE for TrendScout | DATA_FIT | LIVE_VERIFIED in repo |
|---|---|---|---|---|
| Google BigQuery Trends | Yes | Existing config path evidenced; current credentials not probed | Yes, discovery; censored relative/top cohort | Yes, historical acceptance G1/G9 evidence |
| Google Trends RSS | Yes (public RSS) | Fetch path existed in accepted runtime | Partial discovery | Yes, historical HTTP 200/records |
| Google Trends Alpha | Yes, limited alpha | **Unverified / application required** | High potential for interest series | No |
| Microsoft Ads | Yes | **No; blocked external** | Partial: monthly ad network demand | No |
| YouTube CSV Explore export | Manual UI export | Manual source access demonstrated in prior acceptance evidence | Partial, query scope metadata external to CSV | CSV file parsed; not automatic API LIVE or production persistence |
| Pinterest Trends | Yes | **Unverified / application/tier approval** | High for Pinterest audience search interest | No |
| Wikimedia | Yes | Existing user-agent/config path | Corroboration only | Yes, historical acceptance G4 |
| Other listed social / SERP / marketplace | Yes for APIs stated above (except retired Bing API) | No TrendScout access verified | Source-specific partial | No |

## 3. API Technical Analysis

### Discovery and trend signals

- **BigQuery Trends tables:** public dataset has daily US Top 25 and Rising terms, including `refresh_date`, term, rank/score and DMA data. It is the strongest currently usable broad discovery source in repository. The acceptance evidence reports 210 DMA coverage and recent, compacted query results; it does not mean every US query is present. Use daily snapshot/date and query scope; a term absent from a top list is censored/unobserved, not zero.
- **Trends RSS:** official Google Trending Now RSS provides a narrow current trend list, no user-specified keyword search, no historical curve, and no stable provider observation timestamp in the app contract. Treat its request collection time separately from provider time and use only to seed candidates.
- **Google Trends Alpha:** official announcement lists 5-year rolling data, interval aggregation, region/subregion, and consistently scaled interest to compare requests. It is an application-only alpha and does not promise absolute counts. Acceptance docs mention a limited-access Google Trends API Alpha option for YouTube Search, but public official documentation reviewed describes Trends API capabilities generally and does not publish a YouTube-property Search Trends endpoint schema, auth contract, quota or terms for this project. The public description therefore does not verify the specific YouTube Search Top/Rising integration.
- **Pinterest Trends:** currently the most direct new API match: US `top` and `growing` queries, growth periods and weekly series. It returns today’s ranked set (up to 50), not historical snapshots for arbitrary past days. Persisting future snapshots locally would create an owned observation history, subject to access/retention terms and app approval.
- **Microsoft Ads / Google Ads Keyword Planner:** validate selected seeds with monthly search counts, competition and cost signals. They are advertising-planner estimates with a particular network, geo, language, rounding and monthly cadence. Do not merge into Google Trends relative scores or describe as exact independent search volume.

### SERP and social signals

- **SERP APIs** answer “what pages/features rank for this exact query and location now?” They can identify shopping results, product pages, advertisers, brands, price ranges and content saturation. SERP rank does not say how many searches occurred. Run only on shortlisted candidates and record provider, US location, language, result depth, device, collection time and endpoint price.
- **YouTube Data API** returns videos matching `search.list` query. Result ordering and video views do not expose the volume of searches for the query. Default quota’s 100 calls/day is especially inefficient for broad candidate generation; no bulk keyword endpoint established.
- **TikTok Research API** has interesting US creator-region and keyword fields plus video engagement, but eligibility is for non-commercial, approved research. A commercial export-discovery product is outside the documented fit unless TikTok provides another commercial product/contract.
- **Meta public APIs** are mostly account/permission bounded. Content Library is the richer public-post keyword option but access is within approved research infrastructure, not general SaaS access. Instagram professional-account APIs should not be conflated with audience-wide keyword search.
- **X and Reddit** can supply public conversation volume/engagement, but platform coverage and user populations differ from searchers. X cost is now consumption-metered and should be budget-checked in console. Reddit terms require a separate agreement for commercial API use; without it, do not use API data for TrendScout commercial analysis.

### Product discovery

- **eBay Browse** can characterize listing supply and observed asking prices on `EBAY_US`; listing counts/prices cannot prove demand or completed sales. Use a few validated terms/categories, and inspect API usage/partner limits before scale.
- **U.S. Census International Trade API** is a useful additional official source for downstream commercial context: monthly import/export totals by Harmonized System (HS) code include value and quantity/weight. It can help identify whether a category is already heavily imported or which districts/trading partners matter, but HS classes are broad and trade flow is not consumer demand. It does not discover keywords.
- **Amazon SP-API** and **Google Merchant API** access seller/merchant catalogs and related authorized product records. Neither is a general public marketplace search-volume API. For broader product demand, require a separately licensed marketplace/commercial dataset or transaction/sales-rank source with documented scope.
- **Wikimedia** offers US top pageviews and entity interest. A rise may reflect news or a page view, not product purchases; it is useful as corroboration for recognized topics only.

## 4. Quota & Pricing

Checked 2026-12-11 against currently published provider pages. Quotas and price pages can change; account-specific entitlements, tax, currency, enterprise quote and billing profile are not verified.

| Provider | Published limits/cost relevant to one fetch | Planning note |
|---|---|---|
| BigQuery | 1 TiB query processing/month free; thereafter current on-demand baseline $6.25/TiB. No per-keyword fee. Existing acceptance G9 says a LIVE run processed 215,288,170 bytes (about 0.20 GiB) across 3 provider requests. | At that scan size, one fetch/day ~6.3 GiB/month; far below 1 TiB free tier *assuming same scanned bytes and no other account workloads*. In this pattern query cost expected $0; cost risk is unbounded scans, not row count. Use partition filters, dry-run bytes and maximum bytes billed. |
| RSS | No published API quota/price or SLA found. | One feed call per scheduled discovery cycle; avoid tight polling. Model third-party terms/availability as a risk. |
| Google Trends Alpha | Public alpha page does not state quota, price or access entitlement. | No cost estimate until acceptance terms/limits are supplied. |
| Microsoft Ads | `GetKeywordIdeas` max 3,000 ideas/response; recent-month data lag up to 72h. Numeric call quota/pricing and account billing applicability not verified. | No fetch/month estimate should be treated as approved. One seed batch per selected source cycle only after account confirmation and call quota documented. |
| YouTube Data API | `search.list` 100 calls/day, 1 unit/call in its own default bucket; additional pages cost additional calls. | E.g., 10 queries + 1 page each = 10/100 daily; this buys video results, not search-volume metrics. No useful initial spend recommendation. |
| Pinterest Trends | `trends_read`: Trial 1,000 requests/day; Standard 60 requests/minute/user/app, plus universal Trial 1,000/day or Standard 100/second/user/app. Endpoint up to 50 trends; no past-date retrieval. | A single US `growing` + `top` request per day = 2 calls/day, about 60/month. These are rate limits by tier, not confirmed TrendScout entitlement or billing quota. Direct fee not published. |
| X | Current credit-based pay-per-use, no fixed monthly cost/cap per public landing page; endpoint rates and purchased credit price depend on console. | Cannot estimate without exact endpoint mix and developer console unit prices. No scraping fallback. |
| SERP DataForSEO | From $0.0006 per standard 10-result Google Organic SERP; $0.002 Live. | 10 candidates/run = $0.006 standard or $0.02 live; once/day: $0.18 or $0.60 per 30-day month. 100 candidates/run/day: $1.80 / $6.00 monthly. Excludes additional result pages, operators and optional fields. |
| Google Custom Search JSON | Closed to new customers; existing access 100 free queries/day then $5/1,000; discontinuation 2027-01-01. | Not a viable new API selection. |
| TikTok Research / Reddit / Meta Library | Access-limited; quotas/fees depend on approved research/contract. Reddit says commercial use requires separate agreement. | No responsible monetary projection until approval and terms. |
| eBay / Amazon / Merchant API | Official docs expose operation-level limits or entitlement; no general all-customer transaction cost/market-data price established in this review. | Verify production key quota, partner eligibility and data use before including in any plan. |

### Example collection budget, not a quota cap

For one discovery cycle/day, a **candidate operating model** is: 1 BigQuery scoped job (historical acceptance used 3 API requests internally), 1 RSS GET, optionally 2 Pinterest calls (top + growing), then 10 selective standard SERPs. Indicative direct provider cost is **$0.006/day, ~$0.18/30-day month** for SERPs; expected BigQuery on-demand scan cost stays in free tier if scans remain close to the reported acceptance volume and account-wide usage stays below 1 TiB/month. Pinterest/RSS cost is not publicly priced, and no access entitlement is assumed. This is not a quota policy or an owner-approved cadence.

## 5. US Data Availability

| Signal | What “US” means | What it does not prove |
|---|---|---|
| BigQuery Trends | US-labeled Top/Rising snapshots, including DMA-level scores in documented table scope. | Complete census of all Google queries, user demographics, purchase intent, or every searcher’s residence. |
| Google Trends API | Country/subregion selection supported by alpha description. | Absolute volume; underlying geography/identity beyond provider’s aggregated scope. |
| Trends RSS | Feed geo parameter `US`. | US-authored stories, exact US traffic count, or national representativeness. |
| Ads planners | US target location, with selected language/network. | Search volume across every engine/network; Microsoft `OwnedAndOperatedOnly` is not a clean Bing-only measure as acceptance notes document. |
| SERP APIs | Request can specify US location/language/device. | Rank as demand, local coverage as national user population, or actual clicks. |
| Social | Some APIs include content/account country, location or language fields. | US viewers/readers, audience geography, or representative consumer sample. TikTok’s Research `region_code` is creator account registration country. |
| Wikimedia | Top pages for country `US`. | Search traffic or buying behavior. |
| Product marketplaces | US marketplace and sometimes delivery location. | US demand across other platforms; listings are supply and asking price. |

TrendScout should store geography as provider-specific scope fields (`requested_market`, provider geo code, measurement/population basis where documented), never flatten them into a single “US users” assertion.

## 6. Data Rights & Retention

- **Google Trends and BigQuery:** retain source attribution, query/metric provenance and terms review. BigQuery Public Dataset access means Google hosts public data and bills query processing to the consumer; it does not itself settle TrendScout’s right to redistribute raw provider data. Confirm Google Trends data-use terms before exposing snapshots or derived results externally. Derived scores must preserve provider measure and formula/version; do not imply Google endorses TrendScout.
- **YouTube:** Developer Policies impose specific storage, refresh, deletion, consent, attribution and aggregation constraints. Repository’s November 2026 YouTube audit marks the seven-day SQLite cache and absence of an in-app policy acceptance/deletion workflow as owner-review blockers. The YouTube API data deletion runbook says the video API integration was retired. Do not use video API data as keyword signal; any later YouTube Trends product path needs its own rights/retention review.
- **Social platforms:** TikTok Research Tools terms support approved public-interest research, not commercial product use; Reddit commercial use needs a separate written agreement and data deletion on termination; Meta Content Library access requires approved research agreement/secure environment. X and Pinterest require source-specific terms review before persistence/derived use.
- **Wikimedia:** follow Wikimedia Analytics access policy, identify application in User-Agent and honor service limits. Save normalized pageview evidence, not claim it is search data.
- **SERP and marketplaces:** review provider license, provider attribution, raw result retention, caching, derived analytics, customer display and downstream commercial use before retaining. A paid endpoint does not automatically grant unrestricted raw-result resale rights.
- **Local-first target:** a local file workspace can simplify user control and portability, but does not remove provider restrictions. Define per-source maximum retention, deletion semantics, data export and optional source-record minimization before collection. Keep receipts/errors/provenance separate from payloads; never write credentials into workspace artifacts.

## 7. ENV Inventory

Inventory source: current `.env.example`, names present in local `.env`/`Backend/.env.local` without reading values, source configuration and direct environment access in code. Secrets were not printed or copied into this report. `Required/Optional` below describes actual runtime behavior/configuration, not what the future local-first product should require.

| ENV name | Provider / purpose | Code location | Required? | Secret? / actual presence evidence |
|---|---|---|---|---|
| `GOOGLE_BIGQUERY_PROJECT_ID` | Google Cloud; billing/query project for public Trends dataset | `Backend/app/sources/google_trends/bigquery.py`; `Backend/app/local_credentials.py` | Required for BigQuery LIVE | Non-secret project identifier; in local `.env` and example; acceptance reports live path. |
| `GOOGLE_BIGQUERY_CREDENTIALS_BASE64` | Google Cloud; service credential material for BigQuery LIVE | same | Required for BigQuery LIVE | **Secret**; key name in local `.env` and example; value not inspected. |
| `WIKIMEDIA_USER_AGENT` | Wikimedia; descriptive HTTP User-Agent/contact | `Backend/app/settings.py`, `Backend/app/sources/wikimedia/adapter.py` | Optional; default exists, valid identifying value recommended/guarded in live composition | Public/non-secret contact/config string; not listed in `.env.example`; no credentials. |
| `MICROSOFT_ADS_OAUTH_CLIENT_ID` | Microsoft Ads OAuth app ID | `Backend/app/sources/microsoft_ads/ad_insight.py` config contract (documented in `Documents/DEMO_ACCEPTANCE.md`) | Required only if Ads is enabled | Identifier, not secret. **Not** in current `.env.example`/local config. |
| `MICROSOFT_ADS_OAUTH_CLIENT_SECRET` | Microsoft Ads OAuth app secret | same config contract | Required only if Ads is enabled | **Secret**; absent from current config. |
| `MICROSOFT_ADS_REFRESH_TOKEN` | Microsoft Ads OAuth refresh token | same config contract | Required only if Ads is enabled | **Secret**; absent from current config. |
| `MICROSOFT_ADS_DEVELOPER_TOKEN` | Microsoft Ads API developer token | same config contract | Required only if Ads is enabled | **Secret**; absent from current config. |
| `MICROSOFT_ADS_CUSTOMER_ID` | Microsoft Ads manager/customer ID | same config contract | Required only if Ads is enabled | Non-secret account identifier; absent from current config. |
| `MICROSOFT_ADS_ACCOUNT_ID` | Microsoft Ads advertising account ID | same config contract | Required only if Ads is enabled | Non-secret account identifier; absent from current config. |
| `MICROSOFT_ADS_US_LOCATION_ID` | Microsoft Ads location criterion ID for US target | same config contract | Required only if Ads is enabled | Non-secret numeric setting; absent from current config. |
| `TREND_SCOUT_OPERATOR_TOKEN` | TrendScout operator authentication for guarded fetches | `Backend/app/settings.py`, launchers/API | Optional locally; required for protected operator actions by deployment policy | **Secret**; in `.env.example` and local config. |
| `TREND_SCOUT_RUN_MODE` | TrendScout run mode (`live` etc.) | `Backend/app/settings.py` | Optional (default exists) | Non-secret setting; in example and local config. |
| `TREND_SCOUT_SOURCE_WIKIMEDIA_ENABLED` | Wikimedia source feature flag | settings/source configuration | Optional (default/config dependent) | Non-secret setting; in example and local config. |
| `TREND_SCOUT_SOURCE_GOOGLE_ENABLED` | Google source feature flag | `Backend/app/settings.py` | Optional (default/config dependent) | Non-secret setting; not in `.env.example`; source config may use default. |
| `TREND_SCOUT_SOURCE_MICROSOFT_ADS_ENABLED` | Microsoft Advertising source feature flag | `Backend/app/settings.py` | Optional; source remains disabled unless enabled and credentials valid | Non-secret setting; not in `.env.example`/local config. |
| `TREND_SCOUT_POSTGRES_RUNTIME_ENABLED` | TrendScout current PostgreSQL runtime switch | `Backend/app/settings.py`, launchers | Optional; false/default unless enabled | Non-secret setting; in example and local config. Conflicts with future “no runtime DB” target if retained. |
| `DATABASE_URL_POOLED` | Prisma/PostgreSQL pooled runtime URL | `Backend/app/settings.py`, DB runtime | Required only for current PostgreSQL runtime | **Secret**; present in local config/example. Not part of external-source discovery. |
| `PRISMA_DATABASE_URL` | Prisma/PostgreSQL direct/migration URL | settings/migration scripts | Required only for current DB migration/direct contract | **Secret**; present in local config/example. |
| `TREND_SCOUT_POSTGRES_SCHEMA` | PostgreSQL schema selector | settings/runtime | Optional (default `trendscout`) | Non-secret setting; example/local config. |
| `GROQ_API_KEY` | Groq AI classification | `Backend/app/ai/runtime.py` | Optional unless AI primary enabled | **Secret**; local/example. Not a data source API. |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare Workers AI fallback account | `Backend/app/ai/runtime.py` | Optional | Identifier; local/example. |
| `CLOUDFLARE_API_TOKEN` | Cloudflare Workers AI fallback | same | Optional | **Secret**; local/example. |
| `TRENDSCOUT_AI_ENABLED` | TrendScout AI feature switch | `Backend/app/ai/runtime.py` | Optional (default false) | Non-secret setting; local/example. |
| `TRENDSCOUT_AI_DATA_PROFILE` | AI input transfer policy | same | Optional (default `PUBLIC_DATA`) | Non-secret setting; local/example. |
| `TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS` | AI allowlist of public collection IDs | same | Optional | Non-secret setting; local/example. |
| `TREND_SCOUT_ENVIRONMENT`, `TREND_SCOUT_APP_NAME`, `TREND_SCOUT_QUERY_PLAN_ID`, `TREND_SCOUT_LOCK_PATH`, `TREND_SCOUT_READ_PASSWORD`, `TREND_SCOUT_HTTP_CONNECT_TIMEOUT_SECONDS`, `TREND_SCOUT_HTTP_READ_TIMEOUT_SECONDS`, `TREND_SCOUT_HTTP_TOTAL_TIMEOUT_SECONDS`, `TREND_SCOUT_HTTP_MAX_RETRIES`, `TREND_SCOUT_HTTP_MAX_RETRY_WAIT_SECONDS`, `VERCEL`, `VERCEL_ENV`, `CHROME_BIN`, `LOCALAPPDATA` | Runtime/platform/HTTP/test/desktop settings read in code | `Backend/app/settings.py`, HTTP policy, launch/test scripts | Optional/platform-defined | Mostly non-secret; `TREND_SCOUT_READ_PASSWORD` is **secret**. Not all are provider settings or in `.env.example`. |

`Backend/.env.local` contains a `VERCEL_OIDC_TOKEN` key (secret); it is not a TrendScout provider API key and was not read. `.env.youtube-audit-owner` contains policy/owner metadata keys, not API credential names; values were not read. Legacy DB aliases (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `POSTGRES_URL`) and test-only ENV names also appear in code/tests; they are not current approved source-provider configuration. No YouTube Data API key, Pinterest token, X token, Meta app credential, TikTok research client, Reddit OAuth, SERP vendor key or marketplace credential is configured in the current `.env.example`.

## 8. Recommended Source Architecture

Proposed, aligned with Local-First File-Based Workspace; **not implemented or approved architecture detail**:

1. `discovery`: one batch per source/time window, starting with provider-native trending lists (BigQuery Top/Rising, RSS; Pinterest if access approved). Persist a source snapshot manifest with provider, source dataset/endpoint, requested/observed geography, provider date, collection time, completeness and freshness.
2. `candidate queue`: canonicalize/deduplicate candidate terms while retaining all source/query relationships, rank with explainable evidence and a bounded exploration policy. Store source metric cohorts separately; no cross-source sum/average of incompatible values.
3. `expansion`: only for selected candidates; limited seed/query expansion with per-source request accounting and stop conditions. Ads planners can return many ideas, but their max response size is not a reason to request all candidates every run.
4. `verification`: selective SERP requests for the highest-scoring candidates only. Save price/category/product observations separately from demand signals and retain exact locale/result scope.
5. `product evidence`: marketplace/ecommerce APIs only after a trend candidate passes discovery and demand checks. Track listing availability, price, shipping, seller count, sales rank or completed-sale fields as distinct evidence types.
6. `file workspace`: immutable raw/minimized source snapshots only when permitted; normalized JSONL/CSV + manifest + versioned algorithm outputs; atomic writes; local index/cache can be rebuilt. Source-specific retention/deletion metadata applies to every file and backup. No database runtime dependency is assumed.
7. `quota ledger`: source/account/endpoint/day window; request, response, retry and bytes scanned counters; preflight estimates, provider response headers, hard provider caps, and a stop before quota. Do not infer quota from observed sample success.

## 9. Recommended Initial Source Set

**Prioritize**

- Google Trends BigQuery Top/Rising US + RSS US as initial broad discovery (existing adapter and accepted historical LIVE evidence). Retain the exact source metric and caveats.
- Request access to Google Trends API Alpha (potentially general Trends and YouTube Search scope only if official application documentation confirms it). Treat approval, quota and rights as unresolved until documented.
- Apply for Pinterest Trends API access; highest expected incremental product-category and interest signal for tangible products. Confirm whether TrendScout qualifies as agency/enterprise/partner platform and permitted data retention.
- Wikimedia US pageviews as optional corroboration for topics/entity names; never as search volume.
- One paid SERP provider for selective verification; DataForSEO pricing currently lends itself to a low-call sample. Compare against a second vendor only after results and data terms are reviewed.
- eBay Browse as optional downstream listing/price context after a candidate is already selected.

**Do not prioritize yet**

- Microsoft Ads: strong possible monthly commercial-intent evidence but account + production developer token + OAuth authorization + applicable quota/billing facts are blockers. Resume only if owner already has eligible account and accepts Microsoft Ads Search Network scope.
- Google Ads Keyword Planner API: alternative/companion to Microsoft Ads for monthly search estimates; requires Ads account/developer token and overlaps in role. Decide one ad-planning provider before implementing both.
- YouTube Data API, TikTok Research API, Meta Content Library, Reddit Data API, X: metric/population or commercial-access limitations outweigh value as initial broad trend sources; some require research agreement or paid access.
- Google Custom Search JSON: closed to new customers and scheduled to discontinue 2027-01-01.
- Bing Search API: retired. Bing Webmaster Tools remains site-verification specific and is not a replacement.
- Google Shopping/Merchant API and Amazon SP-API: not public market-wide search/discovery interfaces. eBay or a licensed commerce data provider is more appropriate for selective supply-side verification.

## 10. Cost Optimization Strategy

- Discover from the smallest number of broad trend snapshots first; ingest provider’s ranked list and its metadata rather than issuing one query per keyword.
- Use date/region filters and byte estimates in BigQuery; retain only accepted fields and the smallest useful time scope. Establish an explicit maximum bytes processed after observing legitimate queries; do not set an arbitrary call quota in this audit.
- Candidate selection should require evidence and a data sufficiency check. Expand a few selected seed clusters, deduplicate, then stop at a recorded limit approved for the run.
- SERP-check only top candidates or candidates with conflicting evidence. Prefer standard queue for normal confirmation; use live execution only when freshness materially affects a decision.
- Use provider pagination only while candidates/results add decision value; record cursor/page and stop at provider policy/entitlement limits. Do not repeatedly fetch pages to simulate broad-market coverage.
- Cache only where terms allow, with clear source freshness and expiry. A cache hit cannot be presented as a new provider observation.
- Forecast one fetch/day/30 days only for planning illustration (see Section 4); monthly cadence/cost is owner decision. Keep quota and spend budgets in provider console; no CAPTCHA/rate-limit bypass.

## 11. Risks & Blockers

1. **Access uncertainty:** Alpha/Pinterest access gates mean API existence does not establish TrendScout entitlement.
2. **LIVE evidence age and scope:** Acceptance reports are historical evidence on prior repository/deployment state. This audit did not re-fetch providers or verify current production deployment/credentials; use current acceptance as recorded evidence only.
3. **Architecture conflict:** current repo and acceptance report rely on PostgreSQL while declared target is local-first file-based without runtime DB. Source retention and fetch receipts need a future explicit file contract.
4. **Metric comparability:** relative Trends interest, provider Top rank/gain, Pinterest normalized search series, ad-platform monthly count, RSS traffic buckets, Wikimedia pageviews, SERP rank, video views, social engagement and marketplace listings measure different phenomena. Algorithm v5 must keep source, metric, units, cadence, geography and compatible observation windows distinct.
5. **Trend-to-product inference:** trends may be news, sports, entertainment or events. Product classification and export feasibility need separate evidence (tangible category, supplier/source, price/margin, shipping, compliance, US import restrictions, seasonality). A rising term alone is not commercial opportunity.
6. **Commercial rights:** TikTok/Meta Research restrictions and Reddit commercial terms block several attractive sources; paid SERP data also requires license/retention review.
7. **Data freshness:** Google RSS lacks provider time; Ads monthly values lag; TikTok research index/metrics lag; Pinterest only current-date trend response. Do not label all as real-time.
8. **Baseline drift:** given baseline hash differs from fetched remote HEAD. Existing uncommitted acceptance edits were preserved; this report is based on current fetched checkout state and documents available there.

## 12. Decisions Required From Owner

1. Confirm whether the stated Local-First File-Based Workspace is an approved architecture requirement that supersedes the repository’s current PostgreSQL runtime for future source fetching and retention.
2. Decide whether to apply for **Pinterest Trends API** access and whether TrendScout’s commercial use qualifies for the intended access tier.
3. Decide whether to apply for **Google Trends API Alpha**; obtain written/public access terms, accepted property scope (especially YouTube Search), quota, pricing and retention before calling it an available source.
4. Decide whether an existing Microsoft Advertising account and production API access are worth pursuing for monthly Microsoft Advertising Search Network evidence; confirm no account creation, campaign or payment action is authorized by this audit.
5. Select one SERP provider for a limited paid evaluation (suggested starting point: DataForSEO standard queue), and approve a per-fetch candidate budget only after reviewing terms and measured utility.
6. Decide whether to use eBay Browse as downstream product listing/price evidence; define what sales/demand signal is sufficient before claims of export opportunity.
7. Approve source-specific raw data retention, derived metric policies, deletion handling and future P02 acceptance criteria before saving social/provider payloads locally.

## Official References (checked 2026-12-11)

### Google and Microsoft

- [Google Trends API Alpha](https://developers.google.com/search/apis/trends)
- [Google Trends API announcement](https://developers.google.com/search/blog/2025/07/trends-api)
- [Google Trends public dataset listing](https://cloud.google.com/datasets)
- [BigQuery public datasets access and pricing](https://docs.cloud.google.com/bigquery/public-data)
- [BigQuery pricing](https://cloud.google.com/bigquery/pricing)
- [Google Trends FAQ](https://support.google.com/trends/answer/4365533)
- [Google Search Console Search Analytics API](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)
- [Custom Search JSON API availability/pricing/discontinuation](https://developers.google.com/custom-search/v1/overview)
- [Bing Search APIs retirement](https://learn.microsoft.com/lifecycle/announcements/bing-search-api-retirement)
- [Microsoft Ads `GetKeywordIdeas`](https://learn.microsoft.com/en-us/advertising/ad-insight-service/getkeywordideas?view=bingads-13)
- [Google Ads Keyword ideas](https://developers.google.com/google-ads/api/docs/keyword-planning/generate-keyword-ideas)

### YouTube and social

- [YouTube Search list](https://developers.google.com/youtube/v3/docs/search/list)
- [YouTube API quota calculator](https://developers.google.com/youtube/data/determine_quota_cost)
- [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies)
- [TikTok Research API eligibility](https://developers.tiktok.com/products/research-api)
- [TikTok Research API FAQ/quota](https://developers.tiktok.com/docs/en/research-api-faq)
- [TikTok Query Videos endpoint](https://developers.tiktok.com/docs/en/research-api-specs-query-videos)
- [Meta Content Library/API](https://developers.facebook.com/documentation/meta-content-library)
- [Meta Graph API rate limits](https://developers.facebook.com/docs/graph-api/overview/rate-limiting)
- [Pinterest Trends API](https://developers.pinterest.com/docs/analytics-and-reports/trends/)
- [Pinterest API rate limits](https://developers.pinterest.com/docs/reference/rate-limits/)
- [X API developer platform](https://developer.x.com/)
- [X Posts Search](https://docs.x.com/x-api/posts/search/introduction)
- [Reddit Data API Terms](https://redditinc.com/policies/data-api-terms)
- [Reddit API documentation](https://www.reddit.com/dev/api)

### SERP, Wikimedia, products

- [DataForSEO Google Organic SERP pricing](https://dataforseo.com/pricing/google-serp/google-organic-serp-api)
- [SerpApi pricing](https://serpapi.com/pricing)
- [Wikimedia Analytics API pageviews](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/)
- [Google Merchant API overview](https://developers.google.com/merchant/api/overview)
- [eBay Browse API Search](https://developer.ebay.com/develop/api/buy/browse_api/item/search)
- [eBay marketplace support](https://www.developer.ebay.com/api-docs/buy/ref-marketplace-supported.html)
- [Amazon SP-API registration](https://developer-docs.amazon.com/sp-api/lang-en_EN/docs/sp-api-registration-overview)
- [Amazon SP-API Catalog Items](https://developer-docs.amazon.com/sp-api/lang-en_EN/docs/catalog-items-api-v2022-04-01-reference)
- [U.S. Census International Trade time-series API](https://api.census.gov/data/timeseries.html)
- [Nextdoor API overview](https://developer.nextdoor.com/reference/introduction)
- [Nextdoor API application and availability](https://developer.nextdoor.com/reference/applying-for-access), [closed beta / regions](https://developer.nextdoor.com/reference/sharing-availability)

