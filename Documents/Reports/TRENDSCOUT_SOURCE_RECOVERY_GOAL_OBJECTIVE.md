# Goal objective — portable copy

<!-- Source: attached goal-objective.md; escaped line and Markdown markers normalized. -->

GOAL: TRENDSCOUT SOURCE RECOVERY & AI BUSINESS PIPELINE

DEADLINE:
06:30 sáng ngày 04/12/2026, giờ Việt Nam.

MỤC TIÊU:
Hoàn thiện các phần còn thiếu theo đúng thứ tự
nghiệp vụ, tận dụng tối đa thời gian còn lại.

Không làm lại các phần đã hoàn thành.
Không lập lại kế hoạch tổng thể.
Không dừng để xin owner phê duyệt từng bước.

========================================
BASELINE
========================================

GitHub: 8f531de.

Đọc báo cáo hiện có:
Documents/Reports/
PRISMA_POSTGRES_FRESH_START_HANDOFF_20261204.md

Prisma:
- PostgreSQL 17.2.
- Migrations 1–21 PASS.
- Runtime AVAILABLE.
- 1.420 keywords.
- 1.548 source evidence.
- 1.430 evidence links.
- 2 PARTIAL snapshots.
- 0 AI jobs.

Wikimedia:
- 1.000 LIVE records.
- 932 retained keywords.
- Fetch PASS.

Google:
- 488 candidates.
- 3 SerpApi requests.
- Thiếu historical baseline.

Bing:
- 14 reservations/attempts.
- FETCH_DEADLINE_EXCEEDED.
- Chưa persist Bing evidence.

YouTube:
- 50 video.
- 1 search.list.
- Sample acceptance PASS.

SerpApi:
- 144/250 remaining tại lần kiểm tra gần nhất.
- Renewal 11/12/2026.

Prisma:
- 12.500/200.000 operations theo Usage.
- Project card ghi 129.2K, chưa reconcile.
- Không giả định chắc chắn còn 187.500 operations
  cho đến khi xác minh phạm vi bộ đếm.

Đã PASS:
- Prisma compatibility.
- SQL bulk checkpoint.
- SQL bulk source-lineage.
- Groq/Cloudflare adapter implementation.
- Provider synthetic inference trước đó.
- Wikimedia LIVE.
- YouTube LIVE sample.

Không lặp lại các phần này nếu không có regression.

========================================
P1 — PRODUCTION API ROUTING
========================================

Deployment:
dpl_Bp2JWxk3apdf9gDpbGuDViJrzAcc

READY nhưng API trả SPA HTML.

Xác định nguyên nhân:
- vercel.json.
- Rewrites/routing order.
- Backend function entrypoint.
- Build output.
- SPA catch-all.
- Python runtime.
- Function packaging.

Sửa root cause.
Viết regression test liên quan.

Được phép commit, push và deploy
để sửa Production routing.

Xác minh:
- /api/v1/runtime trả JSON.
- /api/v1/capabilities trả JSON.
- Health endpoint thật trả JSON.
- PostgreSQL AVAILABLE.
- AI CONFIGURED.
- Local/Vercel cùng Prisma database.

Không coi Deployment READY là PASS.
Không deploy lặp lại khi chưa có thay đổi.

========================================
P2 — BING RECOVERY
========================================

Phân tích 14 requests/reservations trước đó.

Xác định:
- Request nào thực sự gửi provider.
- Request nào đã nhận response.
- Receipt nào còn recover được.
- Nguyên nhân worker vượt deadline.
- Vì sao không persist evidence.

Kiểm tra implementation recovery hiện có.
Tận dụng Bing pilot recovery đã PASS trên Neon.

Sửa cơ chế:
- Per-candidate receipt persistence.
- Worker execution deadline.
- Checkpoint continuation.
- Lease/fence.
- Recovery lineage.
- Idempotency.

Không để một job kéo dài làm mất kết quả
của tất cả candidate đã xử lý.

Không gửi trùng các request có kết quả hợp lệ.
Không retry mù request có outcome chưa xác định.

Tiếp tục Bing LIVE với candidate phù hợp.
Sử dụng quota thực tế.
Không tự đặt request cap tùy tiện.
Không tiêu quota vào candidate trùng.
Không mua subscription.

========================================
P3 — GOOGLE & SOURCE ALGORITHMS
========================================

Tận dụng 488 Google candidates đã lưu.

Kiểm tra khả năng tạo historical baseline
từ dữ liệu Google Trends hợp lệ.

Nếu retrieval path hỗ trợ lịch sử:
Thu thập baseline thực sự cần thiết.

Không Fetch lại toàn bộ Google discovery.

Không:
- Tạo baseline giả.
- Tạo growth rate giả.
- Coi SERP rank là search volume.

Nếu không đủ baseline hợp lệ:
Persist INSUFFICIENT_BASELINE hoặc trạng thái
đúng theo algorithm contract.

Không để việc thiếu historical observation
chặn classification của Wikimedia.

Hoàn thiện source algorithms và dataset snapshot
từ evidence đã lưu.

========================================
P4 — AI CLASSIFICATION
========================================

Sau khi dữ liệu đầu vào phù hợp đã sẵn sàng,
chạy AI Classification ngay.

Không cần chờ Bing hoặc Google hoàn tất toàn bộ
nếu Wikimedia đã đủ điều kiện xử lý độc lập.

Groq primary:
openai/gpt-oss-20b

Cloudflare fallback:
@cf/openai/gpt-oss-20b

PUBLIC_DATA.

Chỉ gửi source/evidence đủ điều kiện theo policy.
Không mở rộng source allowlist tùy tiện.

Xử lý regression từng gặp:
UNSUPPORTED_NUMERIC_CLAIM
khi classification nhiều keyword.

Phân biệt false positive với claim thiếu căn cứ.
Sửa đúng nguyên nhân.
Không vô hiệu hóa validator.

Sử dụng compact classification:
existing
new
excluded
unclassified

Yêu cầu:
- Validated JSON.
- Short ID mapping chính xác.
- Full coverage của batch.
- Không duplicate.
- Durable cache.
- Adaptive batch sizing.
- Checkpoint recovery.
- Không mất keyword.

Không gọi lại keyword đã có valid result
khi input identity không thay đổi.

Tối ưu payload và số SQL operations.

Tôn trọng provider Retry-After.
Sử dụng fallback khi phù hợp.
Không retry vô hạn.
Không tự đặt quota thấp hơn provider.

========================================
P5 — COLLECTION
========================================

Sau classification hợp lệ:

- Persist classification.
- Existing Collection matching.
- New Collection proposals.
- Membership persistence.
- Duplicate prevention.
- Parent/child reconciliation.

Fresh Start chưa có Collection.

Thực hiện đúng workflow tạo Collection hiện hành.

Không giả mạo owner approval.
Không ghi đè user-protected data.

Kiểm tra readback từ Prisma.

========================================
P6 — TOP HOT
========================================

Sau khi có Collection hợp lệ:

- Chạy thuật toán Top Hot.
- Ranking theo Collection.
- Source metrics tương thích.
- Evidence lineage.
- Persist ranking.
- Đọc lại từ database.

Không dùng AI thay thế ranking.
Không tạo metric hoặc baseline giả.

========================================
P7 — AI PRODUCT ANALYSIS & REPORT
========================================

Sau khi Top Hot sẵn sàng:

Phân tích cơ hội sản phẩm vật lý có thể
nghiên cứu sản xuất và xuất khẩu sang Mỹ.

Không chỉ đề xuất keyword.

Sử dụng evidence và AI input hợp lệ.

Phân biệt:
- Evidence-backed findings.
- AI hypotheses.
- Market research questions.
- Commercial limitations.

Validate output.
Persist product ideas.
Persist product analysis.
Persist reports.
Kiểm tra reopen từ Prisma.

========================================
P8 — DASHBOARD & E2E
========================================

Sau khi nghiệp vụ đã có dữ liệu:

Kiểm tra UI thật:
- Dashboard.
- Keyword statistics.
- Source statistics.
- Collection filters.
- Top Hot.
- Product Opportunities.
- Reports.
- Run History.
- Job progress và recovery.

Kiểm tra VI/EN, Light/Dark, responsive.

Không redesign giao diện ngoài phạm vi lỗi.

Xác minh persistence sau reload.
Không coi HTTP 200 đơn thuần là PASS.

========================================
RESOURCE MANAGEMENT
========================================

Tận dụng toàn bộ optimization đã hoàn thành.

Theo dõi:
- Prisma SQL operations.
- SQL payload growth.
- Vercel Active CPU.
- Provider usage.
- AI token usage.

Nếu phát hiện bottleneck mới:
Sửa trực tiếp trong phạm vi công việc.

Không quay lại tối ưu tổng thể PostgreSQL
khi chưa có evidence regression.

Không chạy benchmark lớn trên Prisma Free.
Không Fetch lại Wikimedia hoặc YouTube đã PASS
chỉ để tạo snapshot mới.

========================================
TIẾT KIỆM TOKEN CODEX
========================================

- Đồng bộ Git một lần khi cần.
- Không kiểm tra Git giữa từng bước.
- Không đọc lại toàn bộ repository.
- Không lập lại kế hoạch.
- Không lặp lại preflight đã PASS.
- Không chạy full suite sau mỗi file sửa.
- Focused tests sau thay đổi.
- Integration tests theo nhóm.
- Full regression cuối Goal bằng fixture phù hợp.
- Không báo cáo dài dòng hoặc lặp lại baseline.

Chủ động xử lý lỗi và tiếp tục.

Một gate bị BLOCKED EXTERNAL không được
chặn những gate độc lập còn thực hiện được.

========================================
COMMIT, PUSH, DEPLOY & HANDOFF
========================================

Owner cho phép commit và push origin/main.

Được phép deploy để nghiệm thu Production
sau khi code liên quan đã được kiểm thử.

Không force push.
Không reset hoặc overwrite working tree.
Không commit .env hoặc credentials.
Không mua subscription.
Không tạo database mới.
Không xóa Neon hoặc Prisma.

Trước 06:30:

- Hoàn thành công việc đang xử lý đến
  checkpoint an toàn.
- Lưu báo cáo mới vào Documents/Reports/.
- Cập nhật acceptance evidence thực tế.
- Ghi job IDs, dataset IDs, coverage,
  provider usage và Prisma operations.
- Ghi rõ gate PASS, FAIL, PARTIAL, BLOCKED.
- Commit toàn bộ thay đổi hợp lệ.
- Push origin/main.
- Xác minh remote đã nhận commit.

Không đánh dấu 100% nếu còn gate chưa PASS.

Mọi thông báo tiến độ bắt đầu bằng [XX%].

BẮT ĐẦU NGAY TỪ P1.
Hoàn thành đến đâu chuyển tiếp đến đó.
Không dừng ở mỗi giai đoạn để hỏi owner.