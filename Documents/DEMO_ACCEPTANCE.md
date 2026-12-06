# TrendScout — Nghiệm thu Demo

Cập nhật: 2026-12-07
Nhánh: `codex/trendscout-bulk-data-rebuild`
Checkpoint Git đã xác minh trước lần cập nhật bàn giao: `adcbbd7719579054a4d852bfd4e0be2697cef3a7`; nhánh công việc và `origin/main` cùng ở SHA này. Production đang chạy code commit `866059534de616bd8ba69b142dd7a7ca2ae9cf36`. Lần cập nhật handoff này chỉ sửa báo cáo, không đổi code/deployment.
Checkpoint ban đầu: `92a5396079de9c88bfbef28037b84c17938a4a29`
`origin/main` lúc tiếp tục: `52cfae9bb70432bc5ce126e71a0404543ebfd4a4`; đã fast-forward tới `e311ab55228bd1746a1be06b19129a53d001f8c8`.
Production deployment: `dpl_AX9Hsbb3YhKjzrwCRTktvUbkqSny`, READY từ commit `866059534de616bd8ba69b142dd7a7ca2ae9cf36`, alias `trend-scout-mu.vercel.app`; root/runtime HTTP 200 sau khi đồng bộ BigQuery project credentials của Production từ Local. PostgreSQL AVAILABLE. Hai Fetch LIVE Google-only kiểm chứng RSS quota recovery; BigQuery hiện bị chặn bởi admission quota nội bộ trước request nguồn.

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
| G7 Code/ENV/dependencies/docs cleanup | 15% | IN PROGRESS | Đã bỏ runtime Vercel Firestore fallback, obsolete Vercel read compositions, WIF identity/smoke/multihost scripts/tests; xóa Firebase Admin constructor và chuyển Firestore client thành optional local migration dependency. Còn Firestore storage/migration compatibility hợp lệ. Production replacement đã deploy READY; ENV Production vẫn còn biến legacy và alias DB trùng. Development/Preview chưa có ENV. Chưa xóa biến Production vì live source replacement chưa đạt. Full Ruff còn 1.080 findings (E701 429, E702 469, I001 102, E402 32, F401 29, F841 8, E731 7, E401 2, F811 2); không formatter/autofix toàn repo. |
| G8 Frontend + Dashboard | 10% | PASS | Chrome Production xác minh `/`, `/keywords`, `/collections`, `/products`, `/sources`, `/algorithms`; route/API 200, không có JavaScript errors. Mặc định VI/Light; đã đổi EN/Dark trong browser context cách ly; viewport mobile 390px không tràn ngang. Dashboard hiển thị counts, source freshness/coverage, phân loại, collections và 2 sản phẩm đã lưu. Trên Collection lưu sẵn, Top Hot POST trả 200 và hiển thị 5 Wikimedia Pageviews (approximate upper bound); 0 keyword có trend analysis trong cohort này. |
| G9 Full regression + Production E2E | 10% | FAIL | Full Backend cuối trên checkout hiện tại: 1.214 passed, 87 skipped, 0 failed, 1.008 subtests passed, 1 warning; 87 skipped không tính PASS (gồm emulator/optional integration). Frontend `node --test`: 113 passed, 0 failed, 0 skipped. Production source code chạy deployment READY `dpl_AX9Hsbb3YhKjzrwCRTktvUbkqSny` (`8660595`); root/runtime HTTP 200. Guarded Google LIVE Fetch `b15cc03a851c1e75cdd6e35863f95c9a`: terminal `PARTIAL`, BigQuery `BIGQUERY_CONFIGURATION_INVALID` / `BigQueryError` (0 request được xác nhận), RSS HTTP 200: 10 records/10 unique, 0 rejected, 1 request. Sau khi đồng bộ hai BigQuery ENV từ cấu hình Local và deploy Production mới, Fetch `a85bea38801f3612fca155e25c3b62fd` vẫn `PARTIAL`: BigQuery `BIGQUERY_QUOTA_EXHAUSTED`, `provider_request_count=0` (admission guard; không gọi BigQuery), RSS HTTP 200: 10 records/10 unique, 0 rejected, 1 fresh request. Đây là giới hạn quota nội bộ/admission; receipt không phân biệt counter bucket nào nên không kết luận quota provider hay Google BigQuery đã bị gọi. Fetch trước đó `86acfb3295c503513d2d0af7a9b641b4` và các response BigQuery `REQUEST_EXCEPTION`/RSS `QUOTA_UNKNOWN` là evidence lịch sử, không thay receipt mới. Collections job của Fetch `b15...` terminal COMPLETED: 10/10 xử lý, 341 assigned, 1.146 unassigned, 2 collections tạo. Riêng lượt phân loại LIVE trước đó trên 57 Google records dùng 15 AI requests và tạo 17 collection assignments (bằng chứng G6 hiện có). Collections/AI cho Fetch `a85...` còn `PROCESSING`: job `ai_8a32085a1fb557c695aeac08dba3baf5`, 10 processed, attempt 3; status algorithm `CACHE_ONLY`. UI không ghi JavaScript error. Chưa có chuỗi Production hoàn chỉnh Fetch → persist → algorithms → AI/Collections → Top Hot → Products → Dashboard → retention, nên G9 FAIL; không gọi thêm nguồn để chỉnh thuật toán. |

**Tiến độ acceptance: 55%** (G1 + G4 + G5 + G6 + G8). G2/G3 tiếp tục BLOCKED EXTERNAL; không đổi trọng số/phạm vi để tăng điểm. G7/G9 chỉ được nâng sau khi ENV và production E2E có bằng chứng đạt.

## Regression, cleanup và cấu hình

- Full regression mới nhất trên checkout `adcbbd7`: Backend 1.214 passed, 87 skipped, 0 failed, 1.008 subtests passed, 1 warning; Frontend `node --test`: 113 passed, 0 failed, 0 skipped. 87 skipped không được tính là PASS. Kết quả Backend trước đó (1.270 passed/27 skipped) đã cũ và không dùng làm evidence hiện tại.
- Ruff trên toàn Backend còn 1.080 findings: E701 429, E702 469, I001 102, E402 32, F401 29, F841 8, E731 7, E401 2, F811 2. Các Python files còn tồn tại trong diff đều Ruff PASS; formatter toàn nhóm bị loại do churn 4.957 dòng. `git diff --check`: PASS.
- Diff từ checkpoint tới hiện tại: 55 file thay đổi, 1.043 dòng thêm, 7.700 dòng xóa; 15 tracked legacy files bị xóa. Hai file vừa xóa là prototype retention và test suite chỉ dùng FakeDatasetStore; PostgreSQL retention/policy và YouTube cleanup/deletion tests còn lại. Ruff findings giảm từ 1.359 xuống 1.080; 38 app modules đã khảo sát cho thấy formatter toàn nhóm sẽ gây churn lớn nên không áp dụng. `google-cloud-firestore` chỉ còn trong optional `local-firestore` extra cho migration; Firebase Admin runtime dependency đã bỏ. Storage migration, retention, privacy deletion và historical compatibility không bị xóa.
- ENV Local hiện cần (chỉ tên và mục đích): `GOOGLE_BIGQUERY_PROJECT_ID` (query/billing project), `GOOGLE_BIGQUERY_CREDENTIALS_BASE64` (BigQuery auth), `TREND_SCOUT_OPERATOR_TOKEN` (operator auth), `PRISMA_DATABASE_URL` (direct/migration PostgreSQL), `DATABASE_URL_POOLED` (runtime PostgreSQL), `TREND_SCOUT_POSTGRES_RUNTIME_ENABLED` (bật PostgreSQL runtime), `TREND_SCOUT_POSTGRES_SCHEMA` (schema), `GROQ_API_KEY` (AI primary), `CLOUDFLARE_ACCOUNT_ID`/`CLOUDFLARE_API_TOKEN` (AI fallback), `TRENDSCOUT_AI_ENABLED` (AI on/off), `TRENDSCOUT_AI_DATA_PROFILE` (transfer profile), `TRENDSCOUT_AI_PUBLIC_DATA_COLLECTION_IDS` (public collections). `.env.example` còn thêm `TREND_SCOUT_RUN_MODE` và `TREND_SCOUT_SOURCE_WIKIMEDIA_ENABLED` làm runtime/source setting.
- Vercel project `rakoon1/trend-scout`: chỉ Production target có biến; Preview/Development trống. Production đang có legacy Bing/YouTube/SerpApi/OpenRouter/WIF/Firestore smoke/AI model override/approval flags và DB alias trùng; không xóa trước khi bản thay thế deploy và xác minh thành công. Không ghi giá trị secret trong tài liệu.
- Giữ PostgreSQL pooled/direct distinction, không đổi hoặc xóa dữ liệu nghiệp vụ owner; test schema chỉ dùng `ts_test_*` ngẫu nhiên và tự cleanup. Không thay đổi migration đã áp dụng.

## Blocker và bước còn lại

1. BigQuery Production ENV đã được đồng bộ từ cấu hình Local và deployment mới READY. Receipt hiện cho biết `BIGQUERY_QUOTA_EXHAUSTED`, provider request count 0; xác định internal admission guard đã chặn trước BigQuery nhưng receipt không cho biết bucket/counter nào. Không thử lại đến khi có bằng chứng an toàn về quota ledger/admission state hoặc cửa sổ quota phù hợp. RSS quota recovery đã chạy trên Production thành công: mỗi guarded Fetch tạo đúng 1 HTTP 200 request, 10 records/10 unique, coverage giới hạn.
2. Khi Google + RSS production replacement có LIVE thành công, mới xóa ENV Vercel chứng minh không còn consumer; giữ pooled/direct PostgreSQL và credential đang dùng. Kiểm tra Production/Preview/Development; Preview/Development không được dùng Production schema.
3. Tại máy công ty: đồng bộ Git an toàn tới `adcbbd7719579054a4d852bfd4e0be2697cef3a7`, đọc checkpoint này, đồng bộ các ENV cần thiết ngoài Git bằng phương thức an toàn, rồi điều tra internal admission ledger cho `BIGQUERY_QUOTA_EXHAUSTED` theo hướng read-only và kiểm tra trạng thái AI job `ai_8a32085a1fb557c695aeac08dba3baf5` của Fetch `a85bea38801f3612fca155e25c3b62fd`. Không gửi request nguồn/AI khi chưa có quota evidence rõ ràng. Sau đó mới lập bước tiếp theo cho Production E2E. G8 đã kiểm tra routes, tương tác Top Hot từ dữ liệu lưu, JS, dark/English và responsive; G9 vẫn FAIL.
4. Xử lý Ruff theo module, không auto-fix mù; G2/G3 tiếp tục chờ provider trả dữ liệu đúng hợp đồng, không tạo dữ liệu giả hoặc khôi phục SERP/video-only adapter.

## Tham chiếu

- [Google Trends data FAQ](https://support.google.com/trends/answer/4365533) — relative interest không phải search count/purchase intent.
- [Google Trends BigQuery dataset](https://support.google.com/trends/answer/12764470) — dataset/chuẩn hóa.
- [BigQuery public datasets](https://cloud.google.com/bigquery/public-data) — project billing và quota.
- [Bing Webmaster API](https://learn.microsoft.com/en-us/bingwebmaster/) và [GetRelatedKeywords](https://learn.microsoft.com/en-us/dotnet/api/microsoft.bing.webmaster.api.interfaces.iwebmasterapi.getrelatedkeywords?view=bing-webmaster-dotnet) — quyền và website scope.
- [Google Trends API](https://developers.google.com/search/apis/trends) — nguồn chính thức được kiểm tra cho YouTube Search Trends; chưa xác nhận được bulk query contract.
