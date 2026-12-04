# TrendScout — Product Opportunity Quality

**Ngày kiểm tra:** 2026-12-05 (Asia/Bangkok)
**Trạng thái:** Chưa hoàn tất — `[88%]`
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
