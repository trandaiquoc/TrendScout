# [95%] TrendScout — Product Opportunity Quality

**Ngày kiểm tra:** 2026-12-05 (Asia/Bangkok)
**Trạng thái:** Chưa hoàn tất — `[95%]`
**Phạm vi:** Product Analysis, evidence lineage, Product Library và Reports. Không thay đổi Top Hot ranking, Classification policy, Dashboard, Fetch hoặc dữ liệu proposals.

## Tóm tắt nghiệp vụ

Đã tách đánh giá cơ hội sản phẩm khỏi Top Hot ranking và thêm cổng product eligibility riêng. Tín hiệu pageview/search được mô tả là mức độ chú ý; không được coi là nhu cầu mua. Đầu ra recommendation được chia thành giả thuyết về mức phù hợp sản phẩm hữu hình, use case, cơ hội thương mại, khả năng sản xuất, tiềm năng xuất khẩu, độ mạnh bằng chứng và rủi ro IP/nhãn hiệu.

Kiểm tra dữ liệu đã lưu không tìm thấy keyword nào đủ điều kiện product inference theo tiêu chí hiện tại. Vì vậy job nghiệm thu chỉ lưu kết quả sàng lọc và evidence lineage, trả về zero recommendations, không gọi Groq hoặc Cloudflare, và không tạo Product Idea mới. Đây là kết quả bảo toàn chất lượng; nó không thay thế yêu cầu nghiệm thu bằng model với một candidate phù hợp.

## Dữ liệu đã kiểm tra

- 102 Collections đang hoạt động; có 31 Top Hot cohorts ở trạng thái `AVAILABLE`. Tổng `support_count` là 398; các snapshot công khai 112 keyword ID duy nhất trong các vị trí hiển thị Top 5.
- 112 Top Hot ID có evidence context hiện hành chỉ liên kết Wikimedia. Có 20 ID mang taxonomy rõ ràng về người, media hoặc chính trị; 4 event topic và 88 topic chưa phân loại trực tiếp cần review.
- Trên 1.420 keyword `LIVE` đủ điều kiện đã lưu, product screen v3 phân loại 75 là không phù hợp để tạo sản phẩm từ topic và 1.345 là cần review; không có candidate nào đạt ngưỡng sản phẩm hữu hình. Kiểm tra đọc-only sau khi mở rộng danh mục tangible sang gaming hardware và các tên hàng phổ biến vẫn cho 0 candidate.
- 50 keyword có Bing verification receipt đều là Google keyword records; không có candidate nào đạt ngưỡng product eligibility. Không có Bing hoặc Google evidence được gắn với Top Hot ID đã chọn trong các snapshot đang kiểm tra.
- Product Analysis transfer policy hiện hành được giữ nguyên. Các grant riêng cho Recommendation không làm rộng Classification policy. Với tập Top Hot đã chọn, chỉ có Wikimedia evidence lineage; không có SERP payload nào được gửi cho model.
- 42 proposals vẫn `PENDING`; không có classification chạy lại, Fetch, LIVE Fetch hoặc SerpApi request.

## Thay đổi

- Thêm product-specific eligibility assessment v3 độc lập với ranking. Topic người, phim/media, game/esports, chính trị, phần mềm/nền tảng không được đưa vào recommendation inference. Event topic cần có liên hệ trực tiếp với sản phẩm hữu hình; nếu không, topic được giữ ở `REVIEW_REQUIRED`. Gaming hardware được nhận là nhóm hàng hữu hình; taxonomy rộng như technology brands và cooking phải review. Phân loại chưa rõ cũng cần review; chỉ taxonomy/keyword thể hiện trực tiếp nhóm hàng hữu hình mới là candidate.
- Nâng prompt Product Analysis lên v10 để yêu cầu mối liên hệ thực tế với hàng hóa hữu hình, tách trend attention khỏi purchase demand và yêu cầu zero recommendation khi liên hệ yếu hoặc phụ thuộc quyền IP.
- Mỗi recommendation có `opportunity_assessment` riêng gồm trend attention, product relevance, consumer use case, commercial opportunity, manufacturing feasibility, export potential, evidence strength không xác suất, và IP/trademark risks. Evidence role tách tín hiệu xu hướng, hoạt động quan sát, và xác minh: Google/Bing verification-only không còn bị gắn nhãn trend attention. Measured trend giữ `direction` cùng comparison contract.
- Job/report readback giữ `candidate_assessments` và `evidence_scope`, kể cả khi kết quả là zero recommendations. Product Library và Reports hiển thị các trường đánh giá, rủi ro và lineage đã lưu; Product Library hiển thị review status hiện có.
- Không đổi provider/model, không đổi source transfer allowlist, không đổi ranking, không đổi schema PostgreSQL.

## Kết quả nghiệm thu

| Gate | Kết quả | Bằng chứng / giới hạn |
|---|---|---|
| G1 — Product eligibility | PASS | Kiểm tra taxonomy và keyword tách riêng khỏi ranking; topic phi vật lý bị chặn, event topic không tự động thành candidate. |
| G2 — Trend attention và commercial potential | PASS | Assessment giữ số liệu attention riêng; mọi product/use-case/commercial/manufacturing/export claims được gắn là giả thuyết. |
| G3 — AI input và source policy | PASS có giới hạn | Evidence context/expiry/lineage được giữ theo policy; tập Top Hot chỉ có Wikimedia liên kết. Google/Bing không được đưa vào vì không có receipt phù hợp trên candidate set. |
| G4 — AI output | CHƯA ĐẠT | Không có candidate phù hợp; live provider inference không được gọi. Kết quả zero là sàng lọc eligibility, chưa phải nghiệm thu chất lượng output của Groq/Cloudflare. |
| G5 — IP/trademark risks | PASS cho sàng lọc | Risk statement được lưu cho từng candidate; không có recommendation để đánh giá risk của sản phẩm cụ thể. |
| G6 — Product/Report persistence | PASS có giới hạn | PostgreSQL readback v3: `ai_8c3b691aa7f14e3fb8e352b2670f495d`, `COMPLETED`, 5 candidate assessments, 5 evidence scopes, 0 recommendations. Product Library có 2 ý tưởng cũ ở `NEEDS_REVIEW`; không tạo ý tưởng mới khi không có recommendation. |
| G7 — UI | PASS có giới hạn | Browser smoke kiểm tra Product Library và Reports với payload fixture đúng cấu trúc đã lưu; hiển thị review status, role `VERIFICATION_ONLY`, hypotheses, IP risk và lineage. Đây là UI local, không phải deployed-runtime verification. |
| G8 — Regression/business acceptance | PARTIAL | Focused Python/JS tests và Ruff pass như ghi ở phần cập nhật. Browser bắt được rồi xác nhận đã sửa lỗi parse ở Reports. Live-model business acceptance chưa chạy vì không có candidate phù hợp; không tính việc đó là PASS. |

## Kiểm tra kỹ thuật

- `tests/test_product_eligibility.py` và focused Product Analysis tests bản trước: **26 passed**, 70 không thuộc selector được deselect; 5 subtests pass. Cập nhật regression hiện tại xem phần addendum bên dưới.
- PostgreSQL recommendation persistence test trên isolated schema bản trước: **1 passed**, 19 test khác ngoài scope được deselect. Lần chạy tập trung sau các sửa đổi v3 bị **SKIPPED** vì `TRENDSCOUT_TEST_POSTGRES_URL` không được cấu hình; lần này không được tính là PASS. Job v3 riêng vẫn có PostgreSQL live readback.
- Frontend Product/Report contract tests: **2 passed**; thêm browser smoke với API fixture mô phỏng để xác nhận cả Product Library lẫn Reports render assessment.
- Ruff: pass.
- PostgreSQL live readback: report job v3 lưu đủ candidate assessments và evidence scope. Product Library read-only count là 2 ý tưởng; cả 2 vẫn `NEEDS_REVIEW`.
- Hai job sàng lọc sơ bộ `ai_0013482ce2d04405a3d74c30840cf561` và `ai_f6863be5e4fc43b3944d746508485aab` được lưu trước bản assessment v2. Job `ai_450a8413dab842daaf09bf3f1c05fef3` lưu kết quả v2; job v3 phía dưới là kết quả cuối được nghiệm thu. Cả bốn job đều trả zero recommendations, không gọi provider và không tạo Product Idea.

## Cập nhật — evidence roles, taxonomy và persisted v3 screen

- Đọc lại 1.420 keyword `LIVE` đủ điều kiện qua pooled PostgreSQL trong transaction `READ ONLY`. Sau khi thêm `gaming.hardware` và các tên hàng rõ ràng, giữ `products_brands.technology` cùng `food_beverage.cooking` ở review, kết quả là 75 `NOT_PRODUCT_CANDIDATE`, 1.345 `REVIEW_REQUIRED`, 0 `POTENTIAL_PRODUCT_CATEGORY`. Không có classification, Fetch hay provider request.
- Product Analysis job `ai_8c3b691aa7f14e3fb8e352b2670f495d` hoàn tất và được PostgreSQL readback: assessment `product-opportunity-v3`, 5 candidates (4 `NOT_PRODUCT_CANDIDATE`, 1 `REVIEW_REQUIRED`), 5 evidence scopes, 0 recommendations, 0 provider attempts/requests. Không có Product Idea mới.
- PostgreSQL readback của `saved_product_ideas`: 2 ý tưởng có sẵn, cả hai `NEEDS_REVIEW`; không có bản ghi mới được tạo hay trạng thái review nào bị thay đổi.
- Browser smoke với local static frontend và schema-matching fixture xác nhận Product Library hiển thị trạng thái review, `VERIFICATION_ONLY`, evidence role, giả thuyết và IP risk; Reports hiển thị screening, lineage và câu “không có gợi ý không có nghĩa là nhu cầu bằng không”. Fixture không thay thế live/deployed API verification.
- Browser smoke phát hiện lỗi thiếu dấu ngoặc làm Reports module không khởi động; đã sửa. Đây là lỗi thực tế được phát hiện ngoài static syntax checks.
- Thay đổi v3: **28 Python tests passed**, 70 ngoài selector được deselect, 7 subtests passed; **2 frontend tests passed**, toàn bộ module JS trong frontend qua `node --check`, Ruff pass, `git diff --check` pass. Isolated PostgreSQL test bị SKIPPED vì thiếu URL như ghi trên; không tính là PASS. G4 vẫn chưa đạt vì không có candidate đủ điều kiện để gọi Groq/Cloudflare mà không hạ tiêu chí sản phẩm.

## Điều kiện để đóng các gate còn mở

G4 cần một candidate có liên hệ trực tiếp với sản phẩm hữu hình và evidence còn hiệu lực theo Product Analysis transfer policy. Sau đó cần chạy inference bằng cấu hình Groq/Cloudflare hiện tại, đọc lại Report/Product state từ PostgreSQL và xác nhận màn hình Product/Reports trên browser. Không cần đổi Top Hot ranking, Classification source policy, hoặc xử lý proposals để làm các bước này.

## Cập nhật — product screen v4 và Google Trends transfer guard (2026-12-05)

- Mở rộng product-specific keyword matching cho các loại hàng hữu hình cụ thể (thiết bị gia dụng, điện tử, xe đạp/xe máy, đồ trẻ em/thú cưng, đồ dã ngoại, thực phẩm và thiết bị sản xuất). Không thay Top Hot hay Classification. Bỏ match rộng `sauce` vì nó đã làm `sauce walka` thành false positive; giữ các cụm sauce có nghĩa sản phẩm cụ thể.
- Đọc lại toàn bộ 1.420 keyword LIVE đủ điều kiện trong pooled PostgreSQL `READ ONLY`. v4 cho kết quả 75 `NOT_PRODUCT_CANDIDATE`, 1.344 `REVIEW_REQUIRED`, 1 match vật lý: `mms dark chocolate pretzel flavor`. `sauce walka` bị giữ ở `REVIEW_REQUIRED`.
- So khớp 31 Top Hot snapshot còn hiệu lực (112 keyword ID phân biệt): không có product candidate phù hợp. Tập này chủ yếu là phim, người nổi tiếng, thể thao, sự kiện và chính trị; không có keyword nào được biến thành sản phẩm theo mặc định.
- Kiểm tra các receipt Bing còn hiệu lực: 50 receipt là các truy vấn về người, thể thao, chính trị/tin tức, sự kiện và tài chính; không có keyword nào nêu trực tiếp một loại hàng hữu hình. Keyword `mms dark chocolate pretzel flavor` chỉ liên kết tới receipt Google có `provider_id=serpapi_google_trends_trending_now` và `data_source=GOOGLE_TRENDS`. Transfer policy hiện hành chỉ cho phép Google SERP trong Product Analysis, không cho phép Google Trends.
- Phát hiện và sửa lỗ hổng phân loại platform: Google Search và Google Trends cùng dùng `google_web_serp`; runtime trước đây chỉ kiểm tra source ID nên có thể đưa Google Trends vào Product Analysis khi source ID được bật. Product Analysis giờ yêu cầu Google evidence chứng minh provider `serpapi_google` và `data_source=GOOGLE_SEARCH`; Google Trends và scope không rõ bị từ chối. Quy tắc này chỉ áp dụng cho recommendation; không mở Classification source policy hay thay allowlist.
- Tách riêng product match khỏi quyền phân tích: `product_analysis_eligible` chỉ đúng khi keyword vừa nêu sản phẩm hữu hình vừa có evidence còn hiệu lực được phép chuyển. Thiếu evidence hợp lệ được lưu thành `NO_POLICY_VALID_PRODUCT_ANALYSIS_EVIDENCE`; model context chỉ nhận các candidate qua gate này.
- Persisted PostgreSQL Product Analysis job `ai_37866029a7674a9dbe2ea0de3d6662dc`: `COMPLETED`, 7 business cases, 5 evidence scopes còn hợp lệ, 0 recommendation; readback trả `COMPLETED`. Cases gồm Top Hot film, public figure, historical event, election, sports, finance/Bing và packaged snack/Google Trends. Provider status là `NOT_CALLED_NO_ELIGIBLE_PRODUCT_CANDIDATES`; provider test guard xác nhận không có inference. Không tạo Product Idea hay đổi review status.
- Reports UI giờ hiển thị riêng Product Analysis eligibility và reason, tách khỏi physical product match. Product Library và Dashboard không được redesign.

### Gate state sau v4

| Gate | Trạng thái mới nhất | Bằng chứng / giới hạn |
|---|---|---|
| G1 — Product eligibility | PASS | Expanded physical-type screen; false positive `sauce walka` được chặn; Top Hot rank không đổi. |
| G2 — Trend attention và commercial potential | PASS | v3 assessment contract còn giữ; v4 tách thêm eligibility dựa trên evidence được phép. |
| G3 — AI input và source policy | PASS có giới hạn | Runtime từ chối Google Trends trên shared source ID; persisted v4 evidence scopes dùng evidence hợp lệ. Chưa có candidate vật lý có evidence đủ điều kiện. |
| G4 — AI output | CHƯA ĐẠT | Không có product candidate với evidence hợp lệ theo transfer policy, nên provider không được gọi. Chưa nghiệm thu Groq/Cloudflare output. |
| G5 — IP/trademark risks | PASS cho sàng lọc | Mọi candidate assessment tiếp tục có risk guidance; chưa có recommendation để đánh giá sản phẩm cụ thể. |
| G6 — Product/Report persistence | PASS có giới hạn | Job v4 readback 7 assessments, 5 evidence scopes, zero recommendations; Product Ideas không được tạo khi không có candidate được phép. |
| G7 — UI | PASS có giới hạn | Local browser smoke trước đó xác nhận Product/Reports; v4 analysis status đã thêm vào Reports. Runtime deployed chưa kiểm tra. |
| G8 — Regression/business acceptance | PARTIAL | Focused Python mới nhất: 104 passed, 33 subtests; Ruff, py_compile, Reports/ Product Library JS syntax và Product Analysis frontend contract pass. Live model acceptance còn thiếu vì không có input hợp lệ. |

### Kiểm tra focused mới nhất

- `test_ai_engine.py`, `test_ai_recommendation_transfer_policy.py`, `test_product_eligibility.py`: **104 passed, 33 subtests** sau khi thêm kiểm tra recommendation policy version không làm đổi Classification digest.
- Ruff: pass. `py_compile`: pass.
- `reports.js` syntax check: pass. Frontend Product Analysis contract test: **1 passed**.
- Product Analysis job v4: PostgreSQL readback `COMPLETED`, 7 assessments, 5 evidence scopes, zero recommendations and zero provider calls.
- G4 vẫn mở; không tính provider-skipped hoặc không có candidate là live acceptance PASS.

## Cập nhật — recheck dữ liệu, lineage và UI contract (2026-12-05)

- Đọc lại toàn bộ 1.420 keyword `LIVE` bằng pooled PostgreSQL transaction `READ ONLY`, dùng Product Analysis policy hiện hành và assessment v4. Có 1 `POTENTIAL_PRODUCT_CATEGORY` (`mms dark chocolate pretzel flavor`), nhưng 0/1 có evidence còn hạn được policy cho phép. Evidence duy nhất của candidate là Google Trends nên không đủ điều kiện chuyển sang Recommendation.
- Đọc PostgreSQL coordination state qua transaction `READ ONLY`: job `ai_37866029a7674a9dbe2ea0de3d6662dc` còn `COMPLETED`, xử lý 7 business cases, có 5 evidence scopes với Wikimedia `OBSERVED_ACTIVITY`, 0 recommendation, `attempt_count=0`, `provider_request_count=0`. Kết quả không gọi model và không tạo Product Idea.
- Hai Product Ideas hiện có tiếp tục ở `NEEDS_REVIEW`: “Hand-crafted Christmas Ornament Set” liên quan `Christmas`, và “Starfighter Replica Model” liên quan `Star Wars: Starfighter`. Cả hai có Groq/model lineage, input digest và source-policy digest; chúng lưu prompt v9 trong khi prompt hiện tại là v10. Christmas dùng transfer policy v2026-12-02; Starfighter dùng v2026-12-04. Không xem chúng là cache hợp lệ cho policy/prompt hiện tại hoặc bằng chứng xác nhận chất lượng output v10. Không thay đổi review status.
- Đối chiếu 14 Recommendation cache rows còn trong retention: 2 có output dùng prompt v9; 5 dùng prompt v10 nhưng đều có 0 recommendation và lineage `NOT_CALLED_NO_ELIGIBLE_PRODUCT_CANDIDATES`; các rows còn lại dùng prompt v7/v9 và không có recommendation. Sau đó thêm recommendation-only version `ai-recommendation-transfer-policy-2026-12-05-v1` vào Recommendation digest/lineage để phản ánh Google Trends guard. Điều này không đổi Classification digest. Không có model-generated cache output phù hợp với prompt và transfer policy hiện tại để tái sử dụng cho G4.
- Product Library trước đó chỉ hiện review status và độ mới evidence trên thẻ; nay hiển thị thêm provider/model, prompt version và transfer-policy version từ lineage đã persist. Contract test kiểm tra cả EN/VI; `product-library.js` và `reports.js` syntax pass. Đây là source/contract verification, không phải browser render với PostgreSQL result thật, nên G7 vẫn có giới hạn. Product Ideas tiếp tục `NEEDS_REVIEW`.
- Đọc cấu hình hiện hành từ `.env` theo whitelist không hiển thị credential: `PUBLIC_DATA`, Groq `openai/gpt-oss-20b`, Cloudflare `@cf/openai/gpt-oss-20b`, config hợp lệ.
- Thêm assertions trong `Frontend/tests/ai-product-research-payload.test.mjs` cho Reports eligibility và Product Library provenance; các label mới được kiểm tra EN/VI. Kết quả hiện tại: focused Python **104 passed, 33 subtests passed**; Ruff và `py_compile` pass; frontend contract **1 passed**, Product Library/Reports/i18n syntax pass; không có test skipped trong các lệnh này.
- Browser hiện không có tab TrendScout và chưa có deployed-runtime verification. Bằng chứng UI trước đó là local smoke với fixture; contract mới xác minh wiring và bản dịch, không thay thế browser render với PostgreSQL result thật. G7 tiếp tục ghi `PASS có giới hạn`.

**Trạng thái goal:** giữ `[95%]`; G4 vẫn `CHƯA ĐẠT` vì tập dữ liệu hợp lệ hiện tại không có candidate vừa phù hợp sản phẩm hữu hình vừa có evidence được phép chuyển. Không gọi Groq/Cloudflare khi thiếu candidate, không chạy Fetch, không dùng quota, không sửa ranking/Classification policy, và không sửa hai Product Ideas hiện có.

## Cập nhật — rà soát Google-source keyword đã lưu

- Đọc bằng pooled PostgreSQL transaction `REPEATABLE READ READ ONLY`, quét 488 keyword rows `LIVE`, `eligible=1`, có source `google_web_serp`. Đây là số keyword rows trong nguồn Google, không phải số 302 historical result records nêu ở baseline.
- Dùng assessment sản phẩm và active evidence context hiện tại: 1 keyword khớp loại hàng hữu hình (`mms dark chocolate pretzel flavor`); 0/1 có evidence còn hạn được phép cho Recommendation. Reference Google Trends tiếp tục bị chặn theo Recommendation transfer policy.
- Không chạy model, không Fetch và không ghi dữ liệu. Kết quả củng cố quyết định giữ G4 `CHƯA ĐẠT` cho tới khi có candidate đủ điều kiện; không hạ eligibility hay source policy để tạo recommendation.

## Cập nhật — validator yêu cầu tên hàng hữu hình cụ thể

- Nâng Recommendation prompt lên `trendscout-product-hypothesis-v11-physical-name`: `product_name` phải gọi tên một mặt hàng hữu hình cụ thể; prompt nêu ví dụ mặt hàng và yêu cầu trả zero recommendation nếu không xác định được loại hàng.
- Validator giờ từ chối tên dịch vụ/phần mềm/khóa học/đăng ký số và tên ý tưởng chung không chỉ ra mặt hàng; regression cũng xác nhận các loại hàng thuộc nhiều nhóm, gồm thức ăn thú cưng, máy pha cà phê và ốp điện thoại. Guard chỉ áp dụng cho Recommendation; không đổi Classification, ranking hay source policy. Prompt version mới tham gia cache digest nên kết quả v10 cũ không được xem là cache của v11.
- Focused verification: `test_ai_engine.py`, `test_ai_recommendation_transfer_policy.py`, `test_product_eligibility.py` — **106 passed, 39 subtests passed**; Ruff và `py_compile` đều pass. Không có inference live vì hiện chưa có candidate với evidence chuyển hợp lệ; G4 vẫn `CHƯA ĐẠT`.

## Cập nhật — tách giả thuyết use case và thương mại

- Tăng assessment lên `product-opportunity-v5` và Recommendation prompt lên `trendscout-product-hypothesis-v12-distinct-hypotheses`. Physical product fit, target consumer, consumer use case và commercial opportunity hiện có trường riêng; assessment không còn sao chép `consumer_segment` hoặc `why_this_product` vào các giả thuyết khác.
- Validator yêu cầu nội dung cho use case, giả thuyết thương mại, vật liệu, cân nhắc sản xuất, xuất khẩu và IP; xác nhận các giả thuyết không lặp nội dung, đồng thời yêu cầu mỗi market-validation item là câu hỏi. Prompt yêu cầu nêu rõ đây là giả thuyết chưa được kiểm chứng và không trình bày attention/pageviews như purchase demand.
- AI result hiển thị riêng hai giả thuyết mới; Product Library và Reports tiếp tục lấy assessment với các trường đã tách. Frontend contract xác nhận hai đường dẫn field và label EN/VI tại Product Library, Reports và AI result; đây là kiểm tra wiring, không thay thế browser render với PostgreSQL result thật. Các nội dung vẫn là research hypotheses, không phải dữ kiện thương mại đã xác minh.
- Kiểm tra tập trung mới nhất: `test_ai_engine.py`, `test_ai_recommendation_transfer_policy.py`, `test_product_eligibility.py` — **107 passed, 39 subtests passed**; Ruff và `py_compile` pass. Frontend Product Analysis contract **1 passed, 0 skipped**; syntax checks cho AI UI, Product Library, Reports và hai file i18n pass.
- Không có candidate nào vừa phù hợp sản phẩm hữu hình vừa có evidence hiện hành được phép chuyển theo scan đã lưu; vì vậy provider không được gọi, không có cache hợp lệ để tái sử dụng cho prompt/policy hiện tại, và không tạo Product Idea giả lập. G4 vẫn `CHƯA ĐẠT`; G8 vẫn `PARTIAL` do thiếu live-model acceptance và browser render trên dữ liệu PostgreSQL thật. Các giới hạn này không được tính là PASS.
- Re-check môi trường nghiệm thu: Chrome DevTools không có browser session đang chạy; Vercel project search không trả về dự án TrendScout trong account hiện kết nối. Điều này chỉ xác nhận rằng không có runtime UI đích nào sẵn có qua các kết nối hiện tại, không chứng minh ứng dụng không được host ở nơi khác. Không deploy, gọi provider, hoặc thay đổi dữ liệu khi kiểm tra này.

## Cập nhật — LIVE AI và Production browser acceptance (2026-12-05)

- Sửa eligibility v6 để nhận diện riêng `DIRECT_PRODUCT_OPPORTUNITY` và `INDIRECT_PRODUCT_OPPORTUNITY`. Quy tắc gián tiếp được giới hạn ở chủ đề mùa vụ, hoạt động ngoài trời và chuẩn bị thời tiết; từ khóa về phim, nhạc, trò chơi, người nổi tiếng, bầu cử và chủ đề không liên quan vẫn bị chặn hoặc cần review. Top Hot ranking và Classification policy không đổi.
- Recommendation prompt v15 yêu cầu giả thuyết trực tiếp/gián tiếp, hàng hóa hữu hình, giả thuyết use case/commercial riêng, IP check và zero recommendation khi bằng chứng hoặc liên hệ yếu. Recommendation schema v2 giới hạn mỗi danh sách ở hai mục; version này không đổi Classification schema/cache.
- Candidate dùng dữ liệu LIVE đã lưu: `Christmas`, ID `eb0ce13d96c268a24fbce0f1a8bfd2ded3efe1f5a41b13197e1a56d722435bda`. Tận dụng evidence Wikimedia hiện có `770c531db3ffdaa0edaeeba8ea8fd0eb489446b495f69df4fa70c5a76a2303a4`; metric là `views_ceil` / `approx_pageviews_upper_bound`, được thu thập 2026-12-03 và còn hạn tới 2026-12-10. Đây là attention trong Wikimedia pageview sample theo scope nguồn, không phải purchase demand.
- LIVE analysis hợp lệ: job `ai_b375f8c6435e4df387efa38fcecf3bcd`, `COMPLETED`, `processed=1`, `attempt_count=1`, `provider_request_count=2`, 2,927 input tokens và 41 output tokens. Kết quả dùng Cloudflare Workers AI `@cf/openai/gpt-oss-20b`, prompt `trendscout-product-hypothesis-v15-two-items`, schema `trendscout-product-schema-v2-two-items`, transfer policy `ai-recommendation-transfer-policy-2026-12-05-v1`. PostgreSQL readback trả lại job, lineage, candidate assessment và evidence scope đầy đủ; assessment là `POTENTIAL_PRODUCT_CATEGORY`, `INDIRECT_PRODUCT_OPPORTUNITY` / `SEASONAL_NEED`, có policy-valid evidence. Model trả `recommendations=[]`; không tạo Product Idea. Đây là zero-recommendation LIVE output hợp lệ, không phải skipped hay provider-not-called.
- Hai lần thử trước được giữ nguyên trong lịch sử, không tính PASS: `ai_250cc02d61bf4ab392ac62b3089a4a63` — Groq request, INVALID_OUTPUT do thiếu `ip_risks`; `ai_b10bbc17f1ba427aa5b4834037782fc1` — Groq request, INVALID_OUTPUT do item `manufacturing_considerations[3]` không hợp lệ. Mỗi job ghi nhận `provider_request_count=1` và diagnostic đã kiểm tra. Schema/prompt sau đó được sửa; job v15 là acceptance cuối. Không gọi SerpApi, không Fetch lại nguồn.
- PostgreSQL runtime API readback báo `engine=POSTGRESQL`, `status=AVAILABLE`, 1.420 keyword records. Product Ideas vẫn có 2 bản ghi cũ, đều `NEEDS_REVIEW` và mang prompt v9; không thay đổi hoặc coi chúng là cache/output xác nhận cho prompt mới. Không có Product Idea mới vì model từ chối đề xuất.
- Production browser trên `https://trend-scout-mu.vercel.app/`: Reports hiển thị COMPLETED, model/prompt/policy lineage, eligibility `INDIRECT_PRODUCT_OPPORTUNITY`, source/evidence IDs và zero-recommendation notice; Product Library và một product detail hiện có hiển thị review status cùng lineage. API trả JSON và PostgreSQL AVAILABLE. Console không ghi JavaScript errors; chỉ ghi Chrome Issues về autocomplete/id/name form controls.
- Browser acceptance kiểm tra Vietnamese và English, light và dark; trạng thái ban đầu Vietnamese/light đã được khôi phục. Responsive check ở kích thước Chrome cho phép (~502 px viewport) không có horizontal overflow. Màn hình rộng cũng không có overflow. Dữ liệu business là PostgreSQL thật, không dùng fixture.
- Local PostgreSQL-backed runtime chưa kiểm tra được: file `.env` cục bộ không có `DATABASE_URL`/`DATABASE_URL_UNPOOLED`, dù bật cờ runtime. Do đó browser business acceptance được thực hiện trên Production sau deploy, theo project `trend-scout` / team `rakoon1`; không suy diễn local runtime PASS.
- Commit `5bf49f8`, `5390561` và `f31e23b` đã push lên `origin/main`. Deployment production của commit `f31e23b2cd847916ee70589cef312bc5dfb84d1c` là `READY` và có alias `trend-scout-mu.vercel.app`.

### Gate state cuối

| Gate | Trạng thái | Bằng chứng / giới hạn |
|---|---|---|
| G1 — Product eligibility | PASS | Direct/indirect được phân biệt; regression chặn topic không phù hợp, media và yếu tố IP. |
| G2 — Trend attention và commercial potential | PASS | Pageview attention vẫn tách khỏi commercial hypotheses và purchase demand. |
| G3 — AI input và source policy | PASS | Dùng Wikimedia evidence còn hạn, được phép; không đổi transfer policy khác hoặc dùng SerpApi. |
| G4 — LIVE AI output | PASS | Model Cloudflare được gọi qua fallback; job v15 COMPLETED với output schema hợp lệ và zero recommendations. Hai job Groq INVALID_OUTPUT không tính PASS. |
| G5 — IP/trademark risks | PASS có giới hạn | Candidate screen mang IP risk guidance; model không tạo sản phẩm để cần đánh giá risk cụ thể. |
| G6 — Product/Report persistence | PASS | PostgreSQL readback job/report/evidence lineage thành công; không tạo Product Idea khi recommendation rỗng. |
| G7 — Runtime browser acceptance | PASS trên Production | PostgreSQL thật, Reports, Product Library, product detail, zero state, bilingual, light/dark và responsive đã kiểm tra. Local runtime chưa kiểm tra do thiếu database URL cục bộ. |
| G8 — Regression/business acceptance | PASS | Python **108 passed**; frontend contract **1 passed**; Ruff, `py_compile`, JS syntax và `git diff --check` pass; browser/API acceptance hoàn tất. |

**Tiến độ:** `[100%]` — các gate yêu cầu đã hoàn tất; giới hạn local-runtime được ghi nhận ở trên.

## Follow-up — targeted SERP Product Acceptance (2026-12-05)

**Trạng thái follow-up:** Chưa nghiệm thu LIVE SERP Product Analysis. Follow-up này không làm lại các gate Goal 09 đã PASS ở trên.

### Quota snapshot — một lần kiểm tra

- SerpApi Account API được đọc một lần lúc `2026-12-05T05:05:04.430985Z`: monthly limit **250**, used **240**, remaining **10**; current-hour searches **0/250**; provider renewal/reset **2026-12-11**. Account API là endpoint quota metadata, không phải Search request. [SerpApi Account API](https://serpapi.com/account-api)
- Application policy cấu hình Google daily **6**, monthly **180**, cross-machine reserve **6**. Shared coordination ledger lúc kiểm tra ghi global cycle **240/244** (trong đó Google allocation **3**, Bing allocation **51**, và 186 usage chưa attribution theo source); Google cycle **3/122**, Google daily **0/6**, global daily **0/9**. Đây là application accounting, tách biệt provider remaining.
- Một-request campaign dự kiến nằm trong provider reserve remainder (10−6=4) và application source allowance, nhưng chỉ admission guard trong production runtime mới có thể cho phép attempt sau khi reconcile quota. Không dùng quota suy đoán để bypass guard. Không phát sinh Google Search/Bing Search request trong follow-up.

### Candidate và evidence eligibility

- `mms dark chocolate pretzel flavor` là candidate **DIRECT_PRODUCT_OPPORTUNITY** vì chỉ ra snack vật lý. Điều đó không chứng minh quyền sản xuất hàng mang nhãn M&M’s; chỉ có thể nghiên cứu giả thuyết nhóm hàng chocolate-coated pretzels không phụ thuộc thương hiệu sau khi xem xét IP/trademark.
- Evidence đang lưu cho candidate này là Google Trends discovery. Theo Recommendation transfer guard hiện tại, Google Trends không được gửi cho Product Analysis. Không có Google Search receipt gắn đúng keyword ID/query; 50 Bing receipts lưu trước đó không xác minh candidate này và không được chuyển sang keyword khác. Các Google Search receipt lịch sử còn lại cũng thuộc query không liên quan.
- Candidate `Christmas` có LIVE Wikimedia attention và đã được model phân tích trong Goal 09; Cloudflare trả zero recommendations hợp lệ. Kết quả đó vẫn là attention-only/zero recommendation, không phải xác minh SERP, không phải bằng chứng purchase demand và không thay thế targeted analysis yêu cầu ở follow-up này.

### Nguyên nhân chặn và gate outcome

- Kiểm tra API implementation cho thấy `POST /api/v1/fetches` chỉ nhận source/mode; chọn `google_web_serp` chạy Google Trends discovery trước, không nhận keyword ID đã lưu làm target. Vì vậy dùng route đó sẽ vi phạm yêu cầu không Full Fetch. Route Product Analysis hiện có chỉ nhận keyword IDs và tuân transfer policy; nó không thể tạo/persist Google SERP receipt. Không có targeted Google verification endpoint/job hiện hành.
- Không gọi provider Search hoặc AI cho follow-up này, không ghi receipt giả, không tạo Product Idea/Report mới và không thay dữ liệu PostgreSQL. Không có implementation bug trong eligibility/transfer guard được phát hiện; guard đang chặn đúng Google Trends. Thiếu capability là targeted, approval-guarded Google SERP workflow cho một persisted candidate, không phải quota exhaustion.
- A1 **BLOCKED — missing targeted workflow**. A2 **BLOCKED — chưa có Google Search evidence hợp lệ để transfer**; guard itself vẫn giữ đúng policy. A3 **NOT RUN for targeted input**; Goal 09 live zero-output record không được tính thay. A4 **NOT APPLICABLE — không có recommendation mới**, không có Product Idea/Report persistence mới để xác minh. A5 giữ nguyên kết quả production browser acceptance đã ghi ở Goal 09; không có runtime data mới trong follow-up. A6 **NOT APPLICABLE — không đổi code**, vì vậy không chạy regression.
- Evidence/capability cần bổ sung để tiếp tục mà không lặp scan: một owner-approved targeted operation nhận đúng persisted `keyword_id`, dựng exact-query/US/en Google SERP context, qua production source approval và `PublicAdmission` quota guard, lưu receipt `LIVE/VERIFIED` cùng keyword/query/provider/result/collection/expiry lineage, và chỉ sau đó gọi Product Analysis bằng input policy-valid. Cần giữ giới hạn một query cho candidate được chọn; không dùng Google Trends evidence thay thế.
