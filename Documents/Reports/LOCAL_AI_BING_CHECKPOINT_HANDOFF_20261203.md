# TrendScout — Local Bing, PostgreSQL observability và AI handoff

**Ngày xác minh:** 2026-12-03 (Asia/Ho_Chi_Minh)
**Baseline trước commit:** `d61853d9fcbcb8f5055c775c33ebeff851a3e072` (`main`, khớp `origin/main` theo trạng thái local đã có; không fetch lại)
**Chế độ:** kiểm tra Neon read-only; không thay đổi database, không resume job, không Fetch/inference ngoài các probe AI đã ghi nhận trong báo cáo này.

## Phạm vi code được bàn giao

- Bing multi-candidate: xử lý nhiều candidate, checkpoint/receipt bền vững, continuation và recovery lineage; cập nhật admission, worker, candidate reads và tests.
- PostgreSQL failure observability: structured diagnostics và request correlation cho lỗi storage/coordination; tests trực tiếp.
- AI adapters: Groq gửi `max_completion_tokens`; provider schema projection loại bỏ các giới hạn mảng không tương thích; Cloudflare dùng OpenAI-compatible Chat Completions endpoint/response; tests adapter.
- Không thay đổi `.env`, credentials, Neon schema hoặc Production.

## Checkpoint và trạng thái job trên Neon

### Bing

Job `055bf69e542d3861bbbcb2fc62902d18` đang `QUEUED`, attempt `1`, không có owner/lease. Checkpoint `bing_web_serp` revision `10`; digest hợp lệ và khớp snapshot. Manifest có `1.235` candidate; `10` candidate đã hoàn tất với `10` provider requests và `10` receipt `VERIFIED`; còn `1.225` pending. Job không ở trạng thái xử lý.

### AI Classification

Parent `dd8ec6e006fd140c34743e6268e7efa6` vẫn `MODEL_UNAVAILABLE`, processed `0/2.983`, `updated_at` không đổi so với lần đọc trước. Có `219` child entries bao phủ `1.748` unique keyword IDs: `1` child `MODEL_UNAVAILABLE`, `218` child thiếu terminal status. Không tìm thấy coordination checkpoint rows cho các child IDs; trạng thái này cần được đối chiếu trước khi resume. Không có job AI nào được resume hoặc tạo mới.

## AI provider acceptance

- Runtime sau restart: `/api/health` và `/api/v1/runtime` trả HTTP 200; PostgreSQL `AVAILABLE`; LLM `CONFIGURED`; Groq primary, Cloudflare fallback.
- Root configuration được nạp: `PUBLIC_DATA`; model Groq `openai/gpt-oss-20b`; fallback `@cf/openai/gpt-oss-20b`; allowlist và transfer approval chỉ gồm `wikimedia_pageviews_top_per_country`; public collection IDs rỗng.
- Neon pooled/direct: database `neondb`, schema `trendscout`, endpoint ID `ep-delicate-pond-biephopg`; hai phép đọc ở transaction read-only.
- Synthetic adapter smoke: Groq PASS (539 input / 98 output tokens; 683 ms); Cloudflare PASS (340 / 86 tokens; 1.184 ms).
- Compact classification trên một keyword Wikimedia LIVE đủ điều kiện: Groq PASS, JSON/schema và short-ID coverage `1/1`; 537 input / 129 output tokens; 5.111 ms. Kết quả không được ghi vào Neon.
- Một probe compact hai keyword bị application validator từ chối với `UNSUPPORTED_NUMERIC_CLAIM`; không tính PASS. Một probe ban đầu đọc sai kiểu tuple trả về của adapter nên không lưu được kết quả/usage. Các lần đó không ghi database.
- **Acceptance tổng thể: PARTIAL.** Provider adapters hoạt động, nhưng có output invalid ở probe hai keyword và AI parent cũ chưa sẵn sàng recovery. Không suy rộng kết quả một keyword thành nghiệm thu toàn bộ classification.

Hợp đồng provider tham khảo: [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs), [Groq API Reference](https://console.groq.com/docs/api-reference), [Cloudflare OpenAI compatibility](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/).

## Regression và Git

- `test_ai_provider_adapters.py`: 10 passed.
- `test_ai_engine.py`: 72 passed.
- Ruff trên các file AI liên quan: PASS.
- `git diff --check`: PASS.
- Thay đổi Bing, PostgreSQL observability và AI fixes được giữ nguyên để commit/push theo handoff; không reset, fetch, commit hoặc push trước bước bàn giao này.

## Dừng backend và worker

- Trước khi dừng: đọc 22 durable job entries trên Neon; không có job `RUNNING`, `PROCESSING` hoặc `IN_PROGRESS`, và không có active lease. Bing đang `QUEUED`; AI parent đang `MODEL_UNAVAILABLE`.
- Backend Local PID `20852` (port `8013`) và launcher PID `29504` đã dừng. Port `127.0.0.1:8013` không còn listener. PostgreSQL service không bị dừng.
- Không backup/chuyển database; không thay đổi Neon hoặc `.env`.

## Hành động tiếp theo

Đối chiếu trạng thái/checkpoint của AI parent và child entries trước khi tiếp tục AI Classification.
