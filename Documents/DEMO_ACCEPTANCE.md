# TrendScout — Demo Architecture & Final Acceptance

Cập nhật: 2026-12-06
Mục tiêu: nghiên cứu tín hiệu nhu cầu tại Mỹ để đánh giá sản phẩm hữu hình có thể sản xuất và xuất khẩu từ Việt Nam. Đây là demo heuristic, không dự báo xác suất mua hàng.

## Business requirements và luồng xử lý

Fetch bulk theo nguồn → normalize → deduplicate → validate → score/rank → classify → Collections → Top Hot → Product Recommendations → Dashboard. Thuật toán và AI chạy lại trên dữ liệu đã lưu, không phát sinh request nguồn. PostgreSQL giữ dữ liệu nguồn tối đa 7 ngày tính từ thời điểm thu thập; observation time lịch sử riêng với collection time, freshness của provider và expiry.

Search volume, relative search interest, search impressions, growth, regional popularity, pageviews và source ranking giữ nguyên định nghĩa/đơn vị. Missing/NULL, censored top-list absence, insufficient baseline, partial coverage và zero là các trạng thái khác nhau. Không cộng metric khác đơn vị. Trend Score tách biệt Product Opportunity Score; không suy ra tiềm năng thương mại chỉ từ độ hot.

## System architecture và source contracts

- **Google Trends BigQuery** (`bigquery-public-data.google_trends.top_terms`, `top_rising_terms`): SQL chọn snapshot mới nhất khả dụng, Top Terms/Rising Terms, mọi DMA trong snapshot và weekly history có sẵn. Giữ rank, percent_gain, score NULL, geography, refresh date, observation week, provenance. Compact lịch sử trước PostgreSQL; không đếm historical rows như unique keywords hay cộng lặp rank/growth qua DMA. Relative interest 0–100 không phải search volume.
- **Google Trends RSS** (`trending/rss?geo=US`): tín hiệu top list/freshness riêng, không phải search volume. Freshness tách khỏi BigQuery; BigQuery snapshot trễ không được gọi realtime.
- **Wikimedia Pageviews**: adapter hiện có được giữ nguyên. Pageviews xấp xỉ, censored top list; không phải audience duy nhất hoặc mua hàng.
- **Bing Webmaster Tools**: nguồn website-specific và yêu cầu site xác minh; không đại diện toàn Bing. Một request `GetRelatedKeywords` trả HTTP 200 nhưng không có records/metric đủ điều kiện. G2 BLOCKED EXTERNAL; không thay bằng SERP.
- **YouTube Search Trends**: chưa xác minh được hợp đồng bulk query Top/Rising cho US, 7 ngày. Video metadata không phải search query. G3 BLOCKED EXTERNAL.
- **AI transfer**: Groq primary `openai/gpt-oss-20b`, Cloudflare fallback `@cf/openai/gpt-oss-20b`. Quyền transfer fail-closed trong registry tập trung; dữ liệu Google/Bing không được gửi AI nếu chưa có quyền. Không dùng AI tính Trend Score. Wikimedia-only policy không tạo căn cứ cho product recommendation dựa trên Google.
- **Persistence**: Prisma/PostgreSQL hiện hữu; pooled runtime và direct migration connection riêng. Không reset DB, xóa nghiệp vụ hoặc sửa migration đã áp dụng.

## Hot/Trend algorithm quality

`source-trend-state` v4 phân tích cohort tương thích theo nguồn, metric/unit, cadence, địa lý và observation window. Google weekly relative interest và Wikimedia daily approximate pageviews dùng baseline riêng; cùng keyword trên nhiều nền tảng không bị cộng metric trực tiếp. Retain raw measures, baseline, coverage, algorithm version và explanation.

Google weekly comparison dùng median 4 tuần gần nhất so median 4 tuần baseline; minimum DMA score coverage 50%. Rising/Falling là thay đổi tối thiểu ±5 điểm Google hoặc ±20% pageviews. Hot là mid-rank percentile ≥80 trong cohort có tối thiểu 5 peer đủ điều kiện. Spike so latest với median/MAD; seasonal cần đỉnh lặp theo tuần trong 2 năm. Các ngưỡng là heuristic, chưa được hiệu chỉnh với doanh số.

Expected-outcome regression bao gồm: popularity cao/growth thấp; popularity thấp/growth cao; tăng ổn định; giảm; spike rồi mất; seasonal; thiếu baseline; DMA trùng/xung đột; NULL; keyword vắng trong top list; coverage thiếu; keyword đa nền tảng; metric/unit không tương thích; outlier. Falling/Stable không được gắn Rising; missing values không đổi thành 0; `product_opportunity_score` không được suy từ Trend Score.

Replay read-only PostgreSQL trên Google bulk LIVE đã lưu: 47 unique keywords; 3 analysis đủ điều kiện, 44 `INSUFFICIENT_DATA` (33 baseline, 11 geographic coverage). Top Hot không có HOT dương tính vì không đủ 5 peer cùng cohort. Trend Rising không có kết quả; một Top Terms được gắn SEASONAL với đủ historical evidence. Kết quả không ép tạo hot keyword hoặc sản phẩm khi evidence chưa đủ. Regression và replay này đáp ứng G5; không gọi API nguồn để chỉnh thuật toán.

## Configuration and deployment

Local `.env` tối thiểu hiện còn (chỉ liệt kê tên):

- `GOOGLE_CLOUD_PROJECT` — Google Cloud project dùng bởi các consumer Cloud còn lại.
- `GOOGLE_BIGQUERY_PROJECT_ID` — billing/query project cho BigQuery; giá trị khác `GOOGLE_CLOUD_PROJECT`, vì vậy giữ tách biệt.
- `GOOGLE_BIGQUERY_CREDENTIALS_BASE64` — BigQuery service credential.
- `TREND_SCOUT_OPERATOR_TOKEN` — xác thực operator.
- `PRISMA_DATABASE_URL` — direct/migration connection.
- `DATABASE_URL_POOLED` — pooled runtime connection.
- `TREND_SCOUT_POSTGRES_RUNTIME_ENABLED`, `TREND_SCOUT_POSTGRES_SCHEMA` — bật/chọn runtime schema.
- `TREND_SCOUT_RUN_MODE`, `TREND_SCOUT_SOURCE_WIKIMEDIA_ENABLED`, `TREND_SCOUT_VERCEL_SHARED_LIVE_ENABLED` — runtime mode, source enablement và Vercel shared Fetch.
- `GOOGLE_WIF_AUDIENCE` — xác thực identity cho các consumer Firestore còn được giữ.
- `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` — Cloudflare fallback.
- `GROQ_API_KEY` — Groq primary.
- `TRENDSCOUT_AI_ENABLED`, `TRENDSCOUT_AI_DATA_PROFILE`, `TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS` — bật AI, profile và collection IDs public.

`.env.example` đã bỏ ENV model và source-transfer allowlist cố định. Local đã xóa Bing Webmaster, SerpApi, YouTube API, model override và source allowlist cũ. Vercel ENV chưa dọn vì Production replacement/deploy chưa được xác minh; không xóa key Google đang được consumer dùng. Không có giá trị secret nào được ghi trong tài liệu.

## Final demo acceptance — 2026-12-06

| Gate | Trọng số | Kết quả | Evidence / giới hạn |
|---|---:|---|---|
| G1 Google BigQuery + RSS LIVE | 15% | FAIL / PARTIAL | Local Fetch job `3542e57eef859504049a3344d1679cd5`: BigQuery SUCCESS từ cache, RSS FAILED upstream; 47 unique keywords được persist. Receipt có 3 request BigQuery provenance/cache (10,485,760 bytes processed; không tính là 3 request mới của Fetch) và 1 RSS request; RSS nhận 0 records. BigQuery refresh 2026-12-05, observation week 2026-11-29, 210 DMA; 22 unique Top Terms, 25 unique Rising Terms. Fetch PARTIAL; lần này không gọi lại. Receipt terminal ban đầu vượt 1 MB nên không lưu được; đã compact receipt và regression xác nhận giới hạn lưu trữ. G1 chưa PASS vì RSS chưa thành công và receipt lần fetch này mất trạng thái terminal. |
| G2 Bing keyword data LIVE | 10% | BLOCKED EXTERNAL | Một `GetRelatedKeywords` HTTP 200, response không có record/metric đủ điều kiện; website-specific coverage không đại diện toàn Bing. |
| G3 YouTube Search Trends LIVE | 10% | BLOCKED EXTERNAL | Chưa có bulk Top/Rising query contract khả dụng và được xác minh. |
| G4 Wikipedia compatibility | 5% | PASS | Giữ nguyên adapter. Snapshot LIVE còn hợp lệ trong retention: 1.000 records, collected 2026-12-04, observation 2026-12-01. Không Fetch lặp. |
| G5 Algorithms + PostgreSQL | 15% | PASS | Hot/Trend expected-outcome regression và replay Google bulk LIVE đã lưu đạt; 47 keywords, 3 supported / 44 insufficient, Top Hot không phát HOT giả, Trending không tạo Rising thiếu evidence. Raw metrics và lý do giữ được. PostgreSQL test service riêng không được cấu hình; replay đọc dữ liệu persisted hiện hữu. |
| G6 AI + Product Recommendations | 10% | BLOCKED | Transfer Google chưa được phê duyệt; recommendation rỗng không tính positive acceptance. |
| G7 Cleanup | 15% | IN PROGRESS | Legacy Google/Bing SERP, SerpApi, YouTube video-search flows và phần lớn tài liệu cũ đã xóa. Một commit cleanup trước đó ghi 639 files changed; lịch sử cleanup gồm 501 tracked file delete và 418 tài liệu/báo cáo cũ. Local ENV đã giảm. Còn Vercel ENV/deployment xác minh; Firestore fallback code vẫn có consumer có điều kiện, nên chưa thể xóa các adapter/runtime đó. |
| G8 Frontend + Dashboard | 10% | NOT ACCEPTED | Giao diện hiện hành tiếng Việt/light mặc định; chưa nghiệm thu end-to-end production. |
| G9 Full regression + Production E2E | 10% | FAIL | Full Backend suite chạy một lần: 1.329 passed, 89 skipped, 17 failed (fixture/quota pool cũ); Frontend 113 passed. Sau khi sửa, toàn bộ nhóm bị ảnh hưởng đạt 102 passed, 9 skipped, 26 subtests; không chạy full lần hai. Production chưa deploy/có E2E. |

**Tiến độ acceptance: 20%** (G4 + G5). Không cộng điểm cho request PARTIAL, cache-only hoặc code chỉ mới triển khai.

## Regression, cleanup và checkpoint

- Focused regression cuối cho policy, Fetch, PostgreSQL, migration và các adapter liên quan: **102 passed, 9 skipped, 26 subtests**; Ruff trên file sửa đổi và `git diff --check` PASS. Full-tree Ruff vẫn báo **1.351 findings** ở legacy files; không chạy auto-fix hàng loạt.
- Full Backend suite chạy một lần trên trạng thái trước sửa fixture: **1.329 passed, 89 skipped, 17 failed, 1.137 subtests**. Các lỗi được khoanh vào quota pool fixtures/legacy SERP assertions, đã sửa và nhóm ảnh hưởng focused PASS. Theo giới hạn nghiệm thu, không chạy full suite lần hai; G9 vì vậy FAIL.
- Frontend `node --test tests/*.test.mjs`: **113 passed, 0 failed**.
- Final code commit: `7e50a19` (`Finalize bulk TrendScout pipeline acceptance fixes`), branch `codex/trendscout-bulk-data-rebuild`, đã push lên `origin`. Tài liệu acceptance hiện hành được cập nhật sau commit. `origin/main` vẫn là base `52cfae9bb70432bc5ce126e71a0404543ebfd4a4` khi nhận task. Commit code: 40 files, **1.193 insertions / 530 deletions** gồm code, tests, docs và config; tổng tracked cleanup so với base gồm 501 file delete. Optional dependency `fastembed==0.9.1` và các SerpApi adapters/tests đã loại bỏ. Không tính số dòng này là LOC production.
- Documents được rút gọn về 4 tài liệu còn hiệu lực; acceptance hiện tập trung trong trang này. Một commit cleanup trước ghi 639 files changed; lịch sử tổng hợp gồm 418 tài liệu/báo cáo cũ đã xóa. Giữ rights, security, deletion và migration evidence cần thiết.
- Vercel project hiện chỉ có ENV target Production; các key/model/source approval và Firestore smoke variables cũ vẫn còn. Integration MCP không hỗ trợ xóa Vercel ENV; Vercel CLI chưa cài. Chưa xóa biến trước khi bản cutover đạt LIVE acceptance.
- Production domain: https://trend-scout-mu.vercel.app/. Chưa redeploy hoặc xác minh flow production; HTTP 200/deployment READY một mình không đủ nghiệm thu. Browser CDP `127.0.0.1:9223` lần kiểm tra trước không kết nối được. Không deploy lên Production vì credential BigQuery đã bị lộ trong output công cụ ở một bước trước; chưa thể xác minh việc owner rotate key và cập nhật Vercel secret.
- PostgreSQL retention giữ 7 ngày. Historical provider observations chỉ được giữ tính từ lúc thu thập và theo source policy.
- Source credential đã từng xuất hiện ngoài repo trong output của phiên làm việc trước; trước LIVE/redeploy tiếp theo phải thay key tại owner/provider và cập nhật secret manager. Không ghi lại hoặc sử dụng giá trị đó trong báo cáo.

## Limitations và blocker còn lại

- Google RSS upstream failure khiến G1 chưa PASS; không dùng request cache làm bằng chứng fetch mới.
- Bing/YouTube chưa cung cấp hoặc chưa xác minh được contract phù hợp; không tạo dữ liệu giả.
- G6 cần source-transfer rights được chấp thuận cho dữ liệu thích hợp và product evidence đủ mạnh.
- Production chưa deploy cutover; Vercel Development/Preview/Production ENV inventory cần được xác minh khi replacement ready.
- Firestore request-scoped fallback còn được main/router gọi khi PostgreSQL runtime flag tắt; Production hiện được cấu hình PostgreSQL, nhưng fallback này phải được gỡ trước khi có thể nghiệm thu yêu cầu loại bỏ Firebase runtime.
- G9 cần final isolated full regression, deployed production Fetch và E2E đến retention cleanup.

## References

- [Google Trends data FAQ](https://support.google.com/trends/answer/4365533) — relative interest không phải search count/purchase intent.
- [Google Trends BigQuery dataset](https://support.google.com/trends/answer/12764470) — định nghĩa dataset/chuẩn hóa.
- [BigQuery public datasets](https://cloud.google.com/bigquery/public-data) — project billing và quota.
- [Bing Webmaster API](https://learn.microsoft.com/en-us/bingwebmaster/) và [GetRelatedKeywords](https://learn.microsoft.com/en-us/dotnet/api/microsoft.bing.webmaster.api.interfaces.iwebmasterapi.getrelatedkeywords?view=bing-webmaster-dotnet) — API/website scope, kiểm tra 2026-12-06.
- [Google Trends API alpha](https://developers.google.com/search/apis/trends) và [SerpApi Google Trends API](https://serpapi.com/google-trends-api) — phương án YouTube đã khảo sát, chưa chứng minh bulk keyword phù hợp.
