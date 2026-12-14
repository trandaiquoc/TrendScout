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

Local LIVE runner chỉ bind `127.0.0.1` với một worker. Dashboard mặc định tại `http://127.0.0.1:8000/dashboard/`; đặt `TREND_SCOUT_DEMO_PORT` để chọn cổng khác. Nút Fetch chỉ bật khi PostgreSQL, quota evidence và nguồn được bật vượt qua kiểm tra fail-closed.

### Local file workspace (incremental)

Entry point riêng phục vụ static UI và các stateless compute/import routes, không khởi tạo PostgreSQL, SQLite hay Firestore:

```powershell
Set-Location Backend
.\.venv\Scripts\python.exe -m uvicorn app.local_workspace_main:app --host 127.0.0.1 --port 8001 --workers 1
```

Mở `http://127.0.0.1:8001/`, chọn workspace folder trong Chrome/Edge rồi dùng các luồng local đã migrate: Google Trends/Wikimedia Fetch, AI Classification/Jobs, Collections, Product Ideas, Reports, Dashboard/Sources, Run History và Algorithm v5 replay. Workspace business records được lưu trong folder do người dùng chọn; AI job/checkpoint files dùng thư mục `data/` bị ignore. Các Fetch/AI/stateless API chỉ chấp nhận host loopback và origin cùng nguồn, từ chối proxy headers, và trả `Cache-Control: no-store`; static assets được revalidate khi tải lại. Runtime không khởi tạo database. Các route legacy chưa được chuyển trả 404 thay vì fallback vào database. Analytics và một số parity với app legacy còn thiếu. Đây là đường chạy Goal 01 đang tiếp tục hoàn thiện, không đổi entry point Production hoặc runner demo hiện tại.

Credentials chỉ được đặt trong `.env` gốc không theo dõi bởi Git hoặc secret store của môi trường triển khai. Dùng `.env.example` để xem tên biến. Không dán hoặc ghi giá trị secret vào log.

## Kiểm tra

Từ thư mục `Backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests
node --check ..\Frontend\public\app.js
```

Full suite chạy một lần ở nghiệm thu cuối trong môi trường cách ly. Không gọi API nguồn chỉ để replay dữ liệu đã lưu hoặc tinh chỉnh thuật toán.

## Triển khai và nghiệm thu

Nghiệm thu Production cần Fetch thật, lưu PostgreSQL, chạy lại thuật toán, Collections, Top Hot, đề xuất sản phẩm và Dashboard. Trạng thái deployment hay HTTP 200 riêng lẻ không đủ. Xem [nghiệm thu demo](Documents/DEMO_ACCEPTANCE.md) để biết evidence, giới hạn và blocker.
