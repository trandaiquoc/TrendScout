# TrendScout — Nghiệm thu Demo

Cập nhật: 2026-12-10
Nhánh: `main`
Checkpoint code Production: `e7be2870625e8988ca2a686f31c5213dfa087896`. Deployment `dpl_GrvRx7jo5NkBQtzBeCAe78Y7czed` READY trên alias `trend-scout-mu.vercel.app`; runtime PostgreSQL live.
Checkpoint ban đầu: `92a5396079de9c88bfbef28037b84c17938a4a29`
Production deployment gần nhất: `dpl_GrvRx7jo5NkBQtzBeCAe78Y7czed`, alias `trend-scout-mu.vercel.app`. Root, capabilities, dashboard, fetch receipt và persisted stage readbacks hoạt động; runtime `VERCEL_POSTGRES_LIVE`, operational state `VERIFIED`.

## Phạm vi nghiệp vụ và kiến trúc hiện hành

Pipeline demo: **Fetch dữ liệu theo lô → chuẩn hóa/khử trùng/kiểm định → thuật toán nội bộ → phân loại → Collections/Top Hot → AI product research → Dashboard**. PostgreSQL là runtime persistence; retention tối đa 7 ngày. Tính điểm và phân tích chạy trên dữ liệu đã lưu, không gọi lại nguồn chỉ để tính điểm hoặc AI.

Nguồn được nghiệm thu:

- **Google BigQuery**: `google_trends.top_terms` và `top_rising_terms`, snapshot/observation week, term, provider rank, percent gain, DMA scores và provenance. Lịch sử được compact theo term/DMA/week, không sao chép toàn bộ historical rows vào PostgreSQL.
- **Google Trends RSS US**: tín hiệu bổ sung có coverage giới hạn và timestamp Fetch; RSS không cung cấp provider observation/build time nên không được gọi là realtime.
- **Wikimedia Pageviews**: giữ adapter đã nghiệm thu; metric là pageviews xấp xỉ theo cửa sổ/ngày, không phải search volume.
- **Bing**: một `GetRelatedKeywords` trả HTTP 200 nhưng không có record/metric đủ điều kiện; không có bằng chứng LIVE phù hợp.
- **YouTube**: chưa xác minh được bulk YouTube Search Top/Rising query data theo US/7 ngày. Video metadata không được xem là keyword search.

Google Trends `relative search interest`, provider rank, `percent_gain`, RSS coverage, Wikimedia pageviews và website impressions là những metric khác nhau. Không cộng trực tiếp hoặc đổi thành search volume giả. Vắng mặt trong Top list là dữ liệu không quan sát được, không phải zero.

## Hot và Trend — chất lượng thuật toán

`source-trend-state` v5 phân tích cohort tương thích theo dataset, metric/unit, cadence, geography và observation window. BigQuery Top Terms, BigQuery Rising Terms, RSS và Wikimedia giữ nguồn metric/provenance riêng. Dữ liệu historical BigQuery hợp lệ được dùng làm baseline trong replay; retention PostgreSQL vẫn 7 ngày.

- **Provider Top/Rising, rank và percent gain** được giữ như provider evidence riêng; Provider Rising không được gắn nhãn computed historical Rising.
- **Computed Hot Score** là percentile popularity hiện tại trong cohort cùng nguồn/dataset, cần tối thiểu 5 peer hợp lệ; không đòi baseline lịch sử nếu current metric đủ điều kiện.
- **Trend Score/State** cần baseline và coverage tương thích. So sánh Google dùng median 4 tuần gần nhất với median 4 tuần baseline; DMA score coverage tối thiểu 50%. Ngưỡng heuristic: Google ±5 điểm, Wikimedia pageviews ±20%. Spike dùng median/MAD; seasonal cần đỉnh lặp theo tuần trong 2 năm.
- NULL/missing không thành 0; duplicate DMA/history không cộng lặp; thiếu baseline/geography giữ `insufficient_data`; outlier không tự tạo xu hướng. Scores là heuristic xếp hạng, không phải xác suất hay ý định mua.
- Trend Score tách khỏi Product Opportunity Score. Keyword nóng không tự tạo cơ hội thương mại; AI không thay phép tính toán học và có thể trả về không có product recommendation khi evidence không đủ.

Regression cases bao gồm popularity cao/growth thấp; popularity thấp/growth cao; tăng đều; giảm; spike rồi mất; mùa vụ; thiếu baseline; DMA duplicate; NULL; đa nền tảng; metric không tương thích; censored Top-list absence và outlier.

Replay read-only trên Google LIVE PostgreSQL Fetch `913b4988568ad8f7f363df86efa66652` (không Fetch lại nguồn): 47 unique BigQuery keywords — 22 Provider Top Terms, 25 Provider Rising Terms — và 10 RSS records. Có 41 computed Hot Scores: 10 HOT, 0 computed RISING, 1 FALLING, 1 STABLE, 1 SEASONAL. 44/47 trend states chưa đủ baseline/geographic evidence (33 thiếu baseline, 11 thiếu coverage); đây không chặn Hot popularity khi current data đủ. 210 DMA/dataset và lịch sử compact được giữ trong replay. Top Hot replay cho 3 HOT item trên các Collections hiện có; số thành viên/peer nhỏ được thể hiện như coverage limit. G5 PASS: regression và PostgreSQL replay xác nhận các phân biệt metric/label trên.

## Quyền AI và product research

Owner đã phê duyệt riêng BigQuery và RSS gửi **các trường tối thiểu đã chuẩn hóa** (keyword, source/dataset, rank/percent gain, relative-interest history kể cả NULL, US/DMA coverage, observation/fetch time và provenance) đến Groq `openai/gpt-oss-20b`, Cloudflare Workers AI `@cf/openai/gpt-oss-20b` làm fallback. Credential, raw provider payload và raw DMA rows không được gửi. Policy tập trung và fail-closed; AI không tạo trend metric.

AI classification LIVE chạy trên 57 Google records, Groq primary, hoàn tất 15 provider requests; 17 keyword được đưa vào Collections hiện có, 40 còn unassigned, 0 collection proposal được tự áp dụng. Google cohort hiện chủ yếu là thể thao/sự kiện, chưa đủ căn cứ tự tạo sản phẩm xuất khẩu.

Product recommendation dương tính hiện có từ **Wikimedia-only** evidence: 2 ý tưởng sản phẩm hữu hình, trạng thái `NEEDS_REVIEW`. Đây là giả thuyết nghiên cứu xuất khẩu Mỹ, không phải bằng chứng doanh số, search demand hay product-market fit; một ý tưởng cần review IP. Kết quả `recommendations=[]` không được tính là positive acceptance.

## Nghiệm thu theo gate

| Gate | Trọng số | Trạng thái | Bằng chứng và giới hạn |
|---|---:|---|---|
| G1 Google BigQuery + RSS LIVE | 15% | PASS | Fetch `913b4988568ad8f7f363df86efa66652`, PostgreSQL receipt compact và đọc lại được, `COMPLETED`, mode `LIVE`: 57 records, 0 rejected. BigQuery dùng snapshot LIVE còn hạn (refresh 2026-12-05, observation week 2026-11-29; 210 DMA mỗi dataset; 22 Top / 25 Rising terms; 12.267 compact query rows; SQL ban đầu 10 MiB, 3 BigQuery provider requests; 0 BigQuery request mới khi replay). RSS: HTTP 200, 10 records/10 unique, 0 rejected, 1 fresh request ngày 2026-12-06; feed coverage giới hạn, provider observation time không có. RSS decompression root cause đã sửa bằng `Accept-Encoding: identity`; test bao phủ status/parser/cache receipt. |
| G2 Bing keyword data LIVE | 10% | BLOCKED EXTERNAL | `GetRelatedKeywords` HTTP 200 nhưng không có record/metric đủ điều kiện; website-specific impressions không đại diện toàn Bing. Không thay bằng SERP. |
| G3 YouTube Search Trends LIVE | 10% | BLOCKED EXTERNAL | Chưa có phương thức bulk Top/Rising YouTube Search query US/7 ngày phù hợp đã được xác minh; không dùng video metadata thay keyword. |
| G4 Wikipedia compatibility | 5% | PASS | Adapter không viết lại. LIVE snapshot còn hợp lệ trong retention: 1.000 records, collected 2026-12-04, observation 2026-12-01; không Fetch lặp. |
| G5 Algorithms + PostgreSQL | 15% | PASS | `source-trend-state` v5 regression và replay LIVE đã lưu như phần Hot/Trend; PostgreSQL persistence/retention kiểm tra. Không gọi nguồn để chạy lại thuật toán. |
| G6 AI + Product Recommendations | 10% | PASS | Owner-approved BigQuery/RSS minimal-field transfer; Google classification 57 processed/15 requests, 17 collection assignments; Wikimedia-only có 2 product hypotheses `NEEDS_REVIEW`. Không tuyên bố nhu cầu mua hàng. |
| G7 Code/ENV/dependencies/docs cleanup | 15% | PASS | Giữ Firestore migration/storage compatibility có consumer; Production PostgreSQL runtime và cấu hình tối thiểu đã xác minh sau redeploy, Firebase Admin đã bỏ và Firestore client chỉ là optional local migration dependency. Ruff toàn Backend: 0 findings; một ngoại lệ E402 có scope riêng cho migration CLI vì phải thêm Backend vào `sys.path` trước import. ENV local còn 13 biến cần dùng; Vercel Production còn 15 biến active, Preview/Development trống. Đã bỏ biến Bing/YouTube/SerpApi/OpenRouter/WIF/Firestore smoke/approval flags/AI overrides/DB aliases. |
| G8 Frontend + Dashboard | 10% | PASS | Chrome Production xác minh `/`, `/keywords`, `/collections`, `/products`, `/sources`, `/algorithms`; route/API 200, không có JavaScript errors. Mặc định VI/Light; đã đổi EN/Dark trong browser context cách ly; viewport mobile 390px không tràn ngang. Dashboard hiển thị counts, source freshness/coverage, phân loại, collections và 2 sản phẩm đã lưu. Trên Collection lưu sẵn, Top Hot POST trả 200 và hiển thị 5 Wikimedia Pageviews (approximate upper bound); 0 keyword có trend analysis trong cohort này. |
| G9 Full regression + Production E2E | 10% | PASS | Một guarded Google-only LIVE Fetch `0ff931d2f8d266bb76641b9704c67201`, terminal `COMPLETED`, readback PostgreSQL 59/59, 0 rejected. BigQuery thực sự gửi 3 request, 215,288,170 bytes; snapshot refresh 2026-12-09, observation week 2026-12-06, 24 Top + 25 Rising, DMA coverage 210/210. RSS HTTP 200, 10/10 records, 1 request. Dataset mang `PARTIAL`/`RSS_LIMITED_COVERAGE` do giới hạn coverage/ledger, trong khi cả hai provider operations thành công. Ledger sau Fetch: BigQuery daily `VERIFIED` 1/10, monthly `VERIFIED` 11/300; RSS 1/30 và 13/900; 0 reservation đang hoạt động, không reset quota. Collections job cùng Fetch `COMPLETED`, 59/59, algorithm `CACHE_ONLY`, AI classification `COMPLETED`; 8 Collections được tạo, 361 membership và 1.194 unassigned trên kho dữ liệu lưu trữ. Algorithm v5 giữ raw provider rank/gain riêng với Hot/Trend: ví dụ `ucl` thuộc Provider Rising, rank 17, gain 500%, Hot 34/100; Trend Score/state `null` do coverage 46,7% dưới ngưỡng. Top Hot snapshot được lưu/đọc lại (schema v1, algorithm 1.2.0), trạng thái `INSUFFICIENT_COMPARABLE_SUPPORT`; không có HOT giả. Product Recommendations job `ai_22cdb7e3752f4158b3c11c315775667e` trả HTTP 200 và terminal `COMPLETED` (1 processed, 0 provider calls, không duplicate); kết quả rỗng vì keyword thể thao không có phân loại sản phẩm hữu hình (`NO_DIRECT_TANGIBLE_PRODUCT_CLASSIFICATION`), không tạo sản phẩm giả. Hai product ideas cũ vẫn `NEEDS_REVIEW`, evidence hiện hành. Dashboard API/UI đọc cùng dataset mới; hiển thị 59 provider records, 1.555 từ khóa lưu, 79 đã phân loại. Evidence mới hết hạn 2026-12-16 trong cửa sổ retention 7 ngày. Regression hẹp cho lỗi projection expiry: 2 passed; Ruff và `git diff --check` sạch. 87 bài test bị skip ở regression trước chủ yếu là PostgreSQL integration cần `TRENDSCOUT_TEST_POSTGRES_URL`; skip không được tính PASS. Hai integration operational-state từng timeout vẫn chưa chạy lại; live ledger, persistence, jobs và TTL đã được xác minh bằng Production readback. |

**Tiến độ acceptance: 80%** (G1 + G4 + G5 + G6 + G7 + G8 + G9). G2/G3 tiếp tục BLOCKED EXTERNAL; không đổi trọng số/phạm vi để tăng điểm.

## Regression, cleanup và cấu hình

- Regression đầy đủ gần nhất trước thay đổi chức năng: commit `c3b10d2`, Backend 1.215 passed, 87 skipped, 1 warning, 1.008 subtests passed; frontend 113 passed, 0 skipped. Không chạy lại toàn bộ suite; regression mới tập trung vào Recommendation PUBLIC_DATA. 87 skipped được báo riêng, không tính PASS.
- Rà soát skip markers cho thấy phần lớn PostgreSQL integration yêu cầu `TRENDSCOUT_TEST_POSTGRES_URL`; đây là integration coverage cho AI, collections, analysis, operational state và retention, không được tính PASS chỉ vì suite có 1.215 passed. Nhóm focused chạy trên schema kiểm thử ngẫu nhiên: AI08 synthetic-to-recommendation và 3 retention tests PASS; 2 PostgreSQL operational-state integration tests không kết nối được tới direct test endpoint (timeout trước khi tạo schema). Production ledger đã được xác minh riêng qua PostgreSQL, nhưng các test concurrency/round-trip này vẫn chưa PASS.
- Ruff check toàn Backend: `All checks passed`; per-file E402 ignore chỉ cho migration CLI bootstrap. `git diff --check`: PASS.
- Diff cleanup hiện tại: 79 Backend files, gồm Ruff readability/import/unused-code cleanup và safe admission diagnostics; trước đó checkpoint đã xóa 15 tracked legacy files. Ruff check toàn Backend không còn findings; một ngoại lệ E402 per-file có lý do và scope riêng. `google-cloud-firestore` chỉ còn trong optional `local-firestore` extra cho migration; Firebase Admin runtime dependency đã bỏ. Storage migration, retention, privacy deletion và historical compatibility không bị xóa.
- ENV Local tối thiểu hiện tại (tên và mục đích): `GOOGLE_BIGQUERY_PROJECT_ID` (query/billing project), `GOOGLE_BIGQUERY_CREDENTIALS_BASE64` (BigQuery auth), `TREND_SCOUT_OPERATOR_TOKEN` (operator auth), `PRISMA_DATABASE_URL` (direct/migration PostgreSQL), `DATABASE_URL_POOLED` (runtime PostgreSQL), `TREND_SCOUT_POSTGRES_RUNTIME_ENABLED` (bật PostgreSQL runtime), `TREND_SCOUT_POSTGRES_SCHEMA` (schema), `GROQ_API_KEY` (AI primary), `CLOUDFLARE_ACCOUNT_ID`/`CLOUDFLARE_API_TOKEN` (AI fallback), `TRENDSCOUT_AI_ENABLED` (AI on/off), `TRENDSCOUT_AI_DATA_PROFILE` (transfer profile), `TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS` (public collections). `.env.example` còn `TREND_SCOUT_RUN_MODE` và `TREND_SCOUT_SOURCE_WIKIMEDIA_ENABLED` làm runtime/source setting.
- Vercel `rakoon1/trend-scout`: Production có 15 biến: `GOOGLE_BIGQUERY_PROJECT_ID`, `GOOGLE_BIGQUERY_CREDENTIALS_BASE64`, `DATABASE_URL_POOLED`, `PRISMA_DATABASE_URL`, `TREND_SCOUT_POSTGRES_RUNTIME_ENABLED`, `TREND_SCOUT_RUN_MODE`, `TREND_SCOUT_SOURCE_WIKIMEDIA_ENABLED`, `TREND_SCOUT_VERCEL_SHARED_LIVE_ENABLED`, `TREND_SCOUT_OPERATOR_TOKEN`, `GROQ_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `TRENDSCOUT_AI_ENABLED`, `TRENDSCOUT_AI_DATA_PROFILE`, `TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS`. Preview/Development không có biến; không ghi giá trị secret.
- Giữ PostgreSQL pooled/direct distinction, không đổi hoặc xóa dữ liệu nghiệp vụ owner; test schema chỉ dùng `ts_test_*` ngẫu nhiên và tự cleanup. Không thay đổi migration đã áp dụng.

## Blocker và bước còn lại

1. G9 đã hoàn tất. Owner override đã được áp dụng cho một Fetch; không chờ lịch 15:00, không thay đổi quota hoặc reservation ngoài admission bình thường.
2. G2/G3 tiếp tục BLOCKED EXTERNAL; không tạo dữ liệu giả hoặc khôi phục SERP/video-only adapter.

## Tham chiếu

- [Google Trends data FAQ](https://support.google.com/trends/answer/4365533) — relative interest không phải search count/purchase intent.
- [Google Trends BigQuery dataset](https://support.google.com/trends/answer/12764470) — dataset/chuẩn hóa.
- [BigQuery public datasets](https://cloud.google.com/bigquery/public-data) — project billing và quota.
- [Bing Webmaster API](https://learn.microsoft.com/en-us/bingwebmaster/) và [GetRelatedKeywords](https://learn.microsoft.com/en-us/dotnet/api/microsoft.bing.webmaster.api.interfaces.iwebmasterapi.getrelatedkeywords?view=bing-webmaster-dotnet) — quyền và website scope.
- [Google Trends API](https://developers.google.com/search/apis/trends) — nguồn chính thức được kiểm tra cho YouTube Search Trends; chưa xác nhận được bulk query contract.
