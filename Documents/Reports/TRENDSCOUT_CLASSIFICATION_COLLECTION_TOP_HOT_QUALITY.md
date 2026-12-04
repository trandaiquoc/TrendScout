# TrendScout Classification, Collection & Top Hot Quality Report

**Ngày audit:** 2026-12-04 (Asia/Saigon)  
**Baseline Git do owner cung cấp:** `287b975`  
**Phạm vi:** dữ liệu PostgreSQL hiện có, kết quả classification đã lưu, Collections, snapshots Top Hot, code mapping/persistence, regression liên quan.  
**Không thực hiện:** live fetch, AI inference, gọi provider, tiêu quota, thay source policy, thay PostgreSQL architecture/indexes, deploy.

## Kết luận nghiệm thu

Tám acceptance gates đạt sau khi sửa một lỗi persistence xác định được: adapter ghi AI membership đã từ chối `score = NULL`, dù schema/compact output contract cho phép không có score. Adapter nay giữ NULL và không tự tạo confidence. Không ghi lại dữ liệu production; so sánh before/after vì vậy giữ nguyên các số liệu nghiệp vụ. Test PostgreSQL regression chứng minh đường ghi này bằng schema thử nghiệm tách biệt.

## Classification

### Toàn bộ dữ liệu lưu

- 1,420/1,420 keyword hiện có có `classification_results`. Replay deterministic bằng context và classifier hiện hành cho digest khớp 1,420/1,420; toàn bộ trường kết quả khớp 1,420/1,420.
- Kết quả taxonomy: 79 `CLASSIFIED`, 3 `AMBIGUOUS`, 1,338 `UNKNOWN`, 0 `INELIGIBLE`. Có 79 kết quả gắn category hợp lệ; các trạng thái còn lại không bị gán category.
- 1,338 `UNKNOWN` có method `INSUFFICIENT_EVIDENCE`; 72 có method `CONTEXT_TITLE_RULES`; 10 có method `WIKIDATA_P31_P106_AND_CONTEXT_RULES`. Chỉ 10 record có cached entity context.
- Diễn giải: `UNKNOWN` là thiếu bằng chứng/context; `AMBIGUOUS` cần phân biệt/review; `INELIGIBLE` là loại khỏi scope; chúng không đồng nghĩa và không biến thành membership. Không có explicit user decisions, feedback hay exclusion decisions hiện lưu.

### Baseline AI classification (850 records)

| Saved outcome | Before | After | Diễn giải |
|---|---:|---:|---|
| Đã xử lý | 850 | 850 | 5 job hoàn tất (200, 200, 200, 200, 50); không overlap, không skipped |
| Assigned | 240 | 240 | Mỗi assignment khớp đúng keyword–Collection `LOCAL_AI` membership đã lưu |
| Unassigned | 610 | 610 | Không mặc định đây là lỗi |
| `UNCLASSIFIED` trong nhóm unassigned | 278 | 278 | AI output không xác định Collection |
| `EXCLUDED` trong nhóm unassigned | 75 | 75 | Output loại trừ tường minh; không đưa vào Collection |
| New-Collection candidate còn unassigned | 257 | 257 | Phần còn lại trong output `NEW_COLLECTION`, sau 240 membership đã tạo |
| Accepted/created proposal | 85 | 85 | Không có proposal creation error trong 5 job baseline |

`610 = 278 + 75 + 257`; subtype không chồng lấp. Cache classification có 278 `UNCLASSIFIED`, 75 `EXCLUDED`, 497 `NEW_COLLECTION`; 240 thuộc nhánh new-collection tạo membership, 257 không có membership. Các output còn lại không bị ép vào Collection đang tồn tại. Job state lưu đủ chính xác 610 ID; danh sách được cung cấp tại [TRENDSCOUT_AI_QUALITY_FOLLOWUP_610.csv](TRENDSCOUT_AI_QUALITY_FOLLOWUP_610.csv).

Nguyên nhân chi tiết của từng 257 ứng viên không thể truy nguyên hoàn toàn từ payload lưu: job state giữ ID unassigned, còn kết quả không lưu per-record proposal rejection reason (ví dụ support/evidence/duplicate-name filter). Đây là giới hạn observability, không phải bằng chứng cho phép tự gán. Nếu Goal AI Quality xem xét inference mới, dùng file ID làm scope; 278 `UNCLASSIFIED` là nhóm cần ưu tiên xem lại context/evidence. Không gọi inference trong goal này.

### Mapping và persistence consistency

- Không thấy taxonomy ID ngoài catalog hoặc category gắn sai trạng thái.
- 240/240 assignment kết quả AI khớp membership `LOCAL_AI` tương ứng; 610 unassigned không có membership từ job này.
- 1,420 kết quả taxonomy deterministic replay khớp toàn bộ trường đã lưu.
- Sửa adapter để nhận `score=None` đúng contract; giữ nguyên NULL, kiểm tra score numeric vẫn hữu hạn và trong khoảng cho phép.

## Collection integrity

- 102 Collections, đều `ACTIVE`, `created_by=AI`; 85 compact AI grouping, 17 taxonomy-backed entity classification. Có 8 collection có parent.
- Duplicate tên chính xác: 0. Duplicate membership sets chính xác: 0.
- 319 membership row trên 319 keyword duy nhất; mỗi keyword có đúng một membership. Orphan membership: 0; duplicate keyword–Collection pair: 0; USER/pinned membership: 0; score NULL ở membership: 319. Không có feedback hoặc explicit keyword decision.
- Phân bố direct membership: 9 rỗng, 2 có 1 keyword, 64 có 2, 14 có 3–4, 9 có 5–9, 4 có từ 10 trở lên. 75/102 có dưới 3 direct members. Kích thước nhỏ tự nó không chứng minh sai nghĩa; 31 cohort đủ support Top Hot và 71 thiếu support. Không gộp Collection hoặc xóa dữ liệu.
- Các membership AI có lý do lưu như “Representative keyword in accepted AI suggestion”; taxonomy-backed memberships giữ lý do taxonomy tương ứng. Không phát hiện vi phạm khóa/quan hệ hoặc membership integrity.

## Top Hot

- 102/102 `collection_top_hot_v1` snapshots được đọc lại; tính lại tại `generated_at` bằng `build_collection_top_hot` từ dữ liệu membership/evidence hiện lưu cho kết quả JSON giống chính xác 102/102.
- 31 `AVAILABLE`, 71 `INSUFFICIENT_COMPARABLE_SUPPORT`; 398/398 keyword đủ điều kiện được xem xét. Có 99 comparable cohorts: 31 đủ support, 68 không đủ support (63 có support 2, 5 có support 1); 3 Collection không có cohort rankable.
- Cả 99 cohort dùng cùng source/metric/unit `wikimedia_pageviews_top_per_country` / `observed_pageviews` / `approx_pageviews_upper_bound`, cùng chiều scope tương thích; không trộn search metric với pageview metric. 31 cohort available có support tối thiểu 3 và thứ tự top 5 deterministic, gồm tie-break. Ranking mô tả volume quan sát; không suy ra tăng trưởng. `trend_status=INSUFFICIENT_BASELINE` vẫn được giữ.
- 71 thiếu dữ liệu do support dưới ngưỡng hoặc không có cohort; không phải do snapshot cũ hay source failure. UI phân biệt `AVAILABLE`, `INSUFFICIENT_COMPARABLE_SUPPORT` và insufficient baseline; focused UI tests đạt.

## Before/after

Không thay đổi dữ liệu nghiệp vụ trong PostgreSQL. Thay đổi code chỉ tác động lần ghi AI membership tương lai khi score vắng mặt; do đó các chỉ số đọc từ production giữ nguyên:

| Measure | Before | After |
|---|---:|---:|
| AI assigned / unassigned | 240 / 610 | 240 / 610 |
| Collections | 102 | 102 |
| Duplicate names / exact membership sets | 0 / 0 | 0 / 0 |
| Membership rows / unique member keywords | 319 / 319 | 319 / 319 |
| Available Top Hot / insufficient | 31 / 71 | 31 / 71 |
| Top Hot ranking eligible coverage | 398 / 398 | 398 / 398 |

## Regression và xác minh

- `tests/test_postgres_ai_engine.py`: 20 passed (PostgreSQL integration với schema thử nghiệm riêng); gồm compact AI output mapping. Sau khi bổ sung assertion đọc cột score trực tiếp, focused PostgreSQL regression chạy lại: 1 passed, xác nhận DB lưu NULL.
- `tests/test_taxonomy.py tests/test_collection_top_hot.py tests/test_ai_engine.py tests/test_postgres_collection_memberships.py tests/test_postgres_collection_reads.py`: 116 passed, 38 subtests passed.
- Frontend: `node --test tests/status-localization.test.mjs tests/keyword-bulk-ui.test.mjs tests/collection-analysis-continuation.test.mjs`: 9 passed.
- PostgreSQL production audit chỉ đọc; không chạy LIVE fetch hoặc inference. Integration tests dùng schema thử nghiệm riêng.

## Acceptance gates

| Gate | Kết quả | Bằng chứng |
|---|---|---|
| G1 Toàn bộ classification results được audit | PASS | 1,420 taxonomy replay; 850 AI job results, partition và assignment readback |
| G2 Nguyên nhân unassigned được phân tích | PASS | 278 unclassified, 75 excluded, 257 candidate không có membership; ID list lưu riêng |
| G3 Collection integrity được xác minh | PASS | 102 collections, 319 memberships; không orphan/duplicate/user-protected mutations |
| G4 Lỗi deterministic được khắc phục | PASS | nullable score persistence fix + PostgreSQL regression |
| G5 Top Hot đúng algorithm contract | PASS | 102/102 exact deterministic replay; compatible source/metric/support verified |
| G6 Persistence và readback | PASS | classifier 1,420/1,420; AI assignment 240/240; Top Hot 102/102 |
| G7 Regression liên quan | PASS | 20 + 116 + 38 subtests + 9 UI tests passed |
| G8 Báo cáo before/after đầy đủ | PASS | Bảng đối chiếu trong báo cáo; dữ liệu không thay đổi nên chỉ số giữ nguyên |

## Files changed

- `Backend/app/collections/postgres_store.py`: chấp nhận score vắng mặt trong AI assignment persistence.
- `Backend/tests/test_postgres_ai_engine.py`: regression contract/fixture updates và score NULL regression; dùng timestamp hiện hành để tránh test evidence hết hạn theo thời gian.
- `Documents/Reports/TRENDSCOUT_CLASSIFICATION_COLLECTION_TOP_HOT_QUALITY.md`: báo cáo audit và acceptance.
- `Documents/Reports/TRENDSCOUT_AI_QUALITY_FOLLOWUP_610.csv`: ID và trạng thái đã lưu cho toàn bộ 610 unassigned records.
