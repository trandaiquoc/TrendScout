# Backend

Ứng dụng FastAPI dùng Python 3.12. Runtime giữ nguyên PostgreSQL schema hiện có cho dữ liệu LIVE, admission/quota, checkpoints, cache nguồn, Collections và phân tích. Kết nối pooled runtime và direct migration tách biệt. Readiness fail-closed; không tự chuyển sang database khác.

## Chạy local

Tạo môi trường đã khóa từ thư mục gốc bằng `setup.ps1`, sau đó chạy `start.ps1`. Google Trends bulk runner chỉ bind loopback và dùng một worker. Nút Fetch chỉ bật khi PostgreSQL, quota evidence và nguồn được bật vượt kiểm tra fail-closed.

Ứng dụng không gọi provider khi khởi động. Một lần Fetch nhận snapshot nguồn đã chọn và chuẩn hóa kết quả đã lưu. Thuật toán, Collections, Top Hot và AI phải replay bằng chứng đã lưu, không gọi provider lần nữa. Credentials ở server.

## Local file workspace (in progress)

Có entry point thử nghiệm riêng, không compose các legacy database stores:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.local_workspace_main:app --host 127.0.0.1 --port 8001 --workers 1
```

Entry point này phục vụ `Frontend/public`, SPA routes và các API stateless cho Algorithm v5/YouTube CSV. Khi cấu hình local LIVE hợp lệ, nó còn khởi tạo Fetch đa nguồn Google Trends BigQuery/RSS + Wikimedia bằng composition hiện có; Fetch chỉ bắt đầu sau thao tác của người dùng, qua API loopback. Admission, quota receipt, job checkpoint và source blobs dùng private JSON files (`FileAtomicStateStore`/`FileSnapshotBlobs`), không SQLite/PostgreSQL/Firestore; business records được browser commit và đọc lại từ workspace folder. RSS và BigQuery giữ metric/provider riêng; Wikimedia `views_ceil` là pageview xấp xỉ, không phải search volume. Runtime không khởi động Fetch nền hoặc gọi provider khi startup. Vercel/production profile không expose API Fetch này. Nếu composition chưa khả dụng, capability endpoint trả `fetch.available=false` và UI giữ nút Fetch disabled. Chạy entry point này không làm đổi `app.main:app`, Vercel entrypoint hoặc cấu hình nguồn.

## Hợp đồng nguồn

- Google Trends BigQuery dùng partition mới nhất đã xác minh và SQL có điều kiện ngày cho bảng `top_terms` và `top_rising_terms`. Giữ relative interest, rank, khoảng percent gain, độ phủ DMA, lịch sử, refresh date và observation week. Google Trends RSS có freshness và traffic bucket riêng.
- Wikimedia giữ adapter Pageviews hiện có; metric này không phải search volume hay nhu cầu sản phẩm.
- Normal Google LIVE admission, RSS transport, BigQuery adapter, source pipeline, checkpoints and cache are reused. The local workspace composition replaces operational SQLite state and SQLite snapshot blobs with owner-private JSON state files and digest-checked compressed blobs. This code path has not been verified with a provider LIVE request in Goal 01.
- Bing SERP và YouTube video search không thuộc hợp đồng dữ liệu mục tiêu. Bing Webmaster impressions theo website, không phải thống kê toàn nền tảng. YouTube cần query từ Search Trends, không phải metadata video.
- Hot popularity và Trend momentum chỉ so sánh nguồn, metric, đơn vị, cadence và địa lý tương thích. Thiếu dữ liệu và vắng mặt trong danh sách top không phải zero. Product opportunity tách khỏi trend score.
- Observation lịch sử chỉ được giữ tối đa 7 ngày từ lúc thu thập, theo source policy. Expiry tính từ collection time, không phải observation time.

## Cấu hình

Secrets được đặt ở environment phía server. Source, model và transfer policy cố định được quản lý trong cấu hình ứng dụng. Không hiển thị hoặc log credentials. Dữ liệu Google vẫn bị loại khỏi AI transfer cho đến khi quyền transfer được phê duyệt. Xem root [`.env.example`](../.env.example) và [Demo Acceptance](../Documents/DEMO_ACCEPTANCE.md) để biết inventory và blocker.

## Kiểm tra

Chạy focused tests trong quá trình sửa. Full regression dành cho lần nghiệm thu cuối trong môi trường test cách ly:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests
node --check ..\Frontend\public\app.js
```

Không xem code đã sửa, tài liệu provider, deployment READY hoặc HTTP 200 là LIVE acceptance. Ghi số request và record, freshness, coverage, quota, PostgreSQL persistence và bằng chứng Dashboard trong [Demo Acceptance](../Documents/DEMO_ACCEPTANCE.md).
