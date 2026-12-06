# TrendScout

TrendScout hỗ trợ đánh giá tín hiệu xu hướng tại Mỹ để tìm cơ hội cho sản phẩm hữu hình có thể sản xuất và xuất khẩu từ Việt Nam. Luồng nghiệp vụ: Fetch hàng loạt → chuẩn hóa và kiểm tra → phân tích Hot/Trend theo nguồn → phân loại và Collections → đề xuất sản phẩm → Dashboard.

## Kiến trúc demo hiện tại

- Google Trends lấy dữ liệu hàng loạt từ BigQuery `top_terms`, `top_rising_terms` và một tín hiệu RSS riêng. Relative interest, thứ hạng provider, percent gain và traffic bucket RSS giữ nguyên ý nghĩa; không metric nào được gọi là search volume.
- Wikimedia Pageviews là tín hiệu pageview riêng, gần đúng và bị giới hạn bởi danh sách top.
- PostgreSQL là kho dữ liệu bền vững. URL pooled runtime và direct migration có vai trò riêng; bằng chứng nguồn hết hạn trong tối đa 7 ngày từ lúc thu thập.
- Hot/Trend là điểm toán học có giải thích và theo từng nguồn. Product Opportunity Score tách biệt và có thể không có. AI không tạo metric và không thay phép tính.
- Bing SERP và YouTube video search đã rời luồng demo. Bing Webmaster gắn với website cụ thể. Nghiệm thu YouTube cần keyword trend từ thuộc tính YouTube Search.
- Transfer bằng chứng nguồn sang AI bị chặn mặc định nếu chưa có phê duyệt được ghi nhận.

Yêu cầu nghiệp vụ, hợp đồng dữ liệu, tình trạng nghiệm thu và nguồn tham khảo nằm trong [Demo Acceptance](Documents/DEMO_ACCEPTANCE.md).

## Chạy tại máy local

Dùng Python 3.12 trên Windows. Script sau tạo môi trường backend theo dependency đã khóa:

```powershell
.\setup.ps1
```

Local LIVE runner chỉ bind `127.0.0.1` với một worker. Dashboard mặc định tại `http://127.0.0.1:8000/dashboard/`; đặt `TREND_SCOUT_DEMO_PORT` để chọn cổng khác. Nút Fetch chỉ bật khi chính sách vận hành PostgreSQL vượt qua kiểm tra sẵn sàng fail-closed. Checkpoint nghiệm thu hiện có policy mismatch cần được xử lý an toàn trước khi Fetch nguồn.

Credentials chỉ được đặt trong `.env` gốc không theo dõi bởi Git hoặc secret store của môi trường triển khai. Dùng `.env.example` để xem tên biến. Không dán hoặc ghi giá trị secret vào log.

## Kiểm tra

Từ thư mục `Backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests
node --check ..\Frontend\public\app.js
```

Full suite được để dành cho lần regression cuối trong môi trường cách ly. Không gọi API nguồn chỉ để replay dữ liệu đã lưu hoặc tinh chỉnh thuật toán.

## Triển khai và nghiệm thu

Nghiệm thu Production cần Fetch thật, lưu PostgreSQL, chạy lại thuật toán, Collections, Top Hot, đề xuất sản phẩm và Dashboard. Trạng thái deployment hay HTTP 200 riêng lẻ không đủ. Không đổi Vercel secrets hoặc redeploy trước khi luồng nguồn thay thế vượt qua local. Xem [checkpoint nghiệm thu](Documents/DEMO_ACCEPTANCE.md) để biết evidence, giới hạn và blocker.
