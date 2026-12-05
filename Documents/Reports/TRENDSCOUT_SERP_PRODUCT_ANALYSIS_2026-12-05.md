# TrendScout — SERP Product Analysis (2026-12-05)

## Kết luận

**Không có candidate đủ cả product relevance và SERP evidence được phép chuyển sang Product Analysis. Không gọi Groq hoặc Cloudflare trong lần nghiệm thu này; không có Product Idea/Report mới.** Đây không phải LIVE SERP acceptance. Không Fetch SerpApi, không chạy Classification, không quét Wikimedia, không sửa 42 pending proposals hoặc Top Hot.

## Coverage và chất lượng evidence đã lưu

- PostgreSQL được đọc qua pooled URL đã resolve từ `.env`; pooled/direct xác minh cùng database. Toàn bộ truy vấn nằm trong `REPEATABLE READ READ ONLY`.
- Có **488 Google candidate rows**, nhưng 488/488 là discovery từ Google Trends (`serpapi_google_trends_trending_now`, `data_source=GOOGLE_TRENDS`, cửa sổ 24 giờ, provider-reported approximate bucket). Historical Google Trends baseline có **302 `AVAILABLE`**, **181 `INSUFFICIENT_BASELINE/ZERO_BASELINE`**, và **5 `INSUFFICIENT_BASELINE/PROVIDER_PARTIAL_ERROR`**. Đây là normalized Google interest timeseries, không phải SERP results hay purchase demand; Google Trends không được transfer theo guard hiện hành.
- Trong 488 candidate, hai keyword có Google Search verification được lưu: `swiss glacier human remains unidentified` (8 kết quả) và `toluca vs cruz azul` (9 kết quả). Cả hai không phù hợp hàng hóa hữu hình. Google Search có 17 kết quả trong DB, nhưng không có Google Search verification phù hợp với candidate sản phẩm.
- Có **50 Bing receipts**, tất cả `VERIFIED`, US market localization, còn hạn tới 2026-12-10. Chúng liên kết 50 keyword; JSON lưu 494 kết quả, 488 URL phân biệt, đầy đủ title/URL và rank 1–10. Mỗi kết quả mang cờ `QUERY_SCOPED_POSITION_NOT_SEARCH_VOLUME`. Đây là bằng chứng xác minh nội dung/kết quả trong mẫu, không phải search volume hoặc purchase demand. Các query hiện có chủ yếu là người nổi tiếng, thể thao, tin tức, giải trí và tài chính.

## Eligibility và candidate phù hợp nhất

- Trước false-positive fix, 488 keyword cho 1 direct opportunity (`mms dark chocolate pretzel flavor`) và 2 indirect matches (`snoop dogg christmas special`, `nfl thanksgiving eve game ratings`). Sau khi đối chiếu ngữ nghĩa SERP, hai match indirect là media/sports topics, không phải cơ hội hàng hóa mùa vụ.
- Trong 50 Bing-linked keywords, không có direct physical-product query. `nfl thanksgiving eve game ratings` là seasonal-word false positive; 49 keyword còn lại là topic không đủ liên hệ sản phẩm hoặc cần review.
- Candidate direct duy nhất là `mms dark chocolate pretzel flavor`, nhưng evidence của nó chỉ là Google Trends; `serp_verification=NOT_CONFIGURED`, không có Bing receipt. Chuyển nó sẽ vi phạm Google Trends transfer guard. Chính xác evidence còn thiếu là một Google Search hoặc Bing verification receipt mới, gắn với keyword này, có provider/source scope rõ, `LIVE`/`VERIFIED`, query và market localization, result URLs/titles/ranks, collection/expiry timestamps. SERP vẫn không đủ để xác nhận nhu cầu mua hay tiềm năng xuất khẩu; cần market/trade evidence trong một scope được duyệt riêng.

## Điều tra lần zero trước

- Job `ai_49f27e3d623c40f9a91bf097da4e7ec1` (`2026-12-04`) là lần SERP Product Analysis trước được lưu trong PostgreSQL: candidate `post quantum cryptography`, 1 Groq request thành công với `openai/gpt-oss-20b`, prompt v9, job `COMPLETED`, `recommendations=[]`.
- Đây là output rỗng do model, không phải provider bị bỏ qua hay schema validator từ chối output. Nhưng candidate là chủ đề mật mã/phần mềm, không nêu mặt hàng hữu hình; evidence role là verification và Google Trends attention, không phải volume. Persisted lineage cũng gắn cùng evidence ID `e083273b…` với platform `google_search`, trong khi readback `source_evidence` chứng minh ID đó là `serpapi_google_trends_trending_now` / `GOOGLE_TRENDS`. Job lưu transfer-policy v1, trước guard recommendation riêng hiện hành. Persisted evidence scope còn có giới hạn `Offline mock transport only` dù job hiển thị `data_mode=LIVE`; provenance cũ vì vậy không đủ nhất quán để chứng nhận LIVE SERP. Prompt v9 chưa có direct/indirect product gate hiện tại. Output validation không phải nguyên nhân. Job không lưu lý do suy luận bằng ngôn ngữ tự nhiên, nên kết luận về business cause dựa trên candidate, evidence role và lineage, không phải lời giải thích do model trả về.
- Input construction hiện hành đã projection SERP thành metadata/evidence references theo allowlist; raw snippets/page content không được transfer. Cách này giữ giới hạn quyền dữ liệu nhưng không cung cấp chi tiết snippet cho model. Không nới allowlist để “sửa” zero.

## Sửa lỗi và kiểm tra

- Sửa product eligibility để sports/rating queries và holiday media specials không được admitted chỉ vì chứa từ mùa lễ. Keyword có tên hàng hữu hình cụ thể vẫn qua direct-product path. Source allowlist, transfer policy, Top Hot và Classification không đổi.
- Regression: `tests/test_product_eligibility.py` và `tests/test_ai_recommendation_transfer_policy.py` — **13 passed, 34 subtests passed**; Ruff pass.
- Sau gate hiện tại, direct candidate duy nhất thiếu SERP verification hợp lệ; hai SERP-verified Google topics không phù hợp sản phẩm; Bing receipts không còn candidate đủ điều kiện. Vì vậy không gọi provider và không tạo Product Idea giả.
