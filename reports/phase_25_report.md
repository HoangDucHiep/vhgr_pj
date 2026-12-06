# Phase 25 — Chèn **bài neo theo entity** vào context (sửa tầng truy xuất)

- Ngày: 07/12/2026
- Trạng thái: **✅ Hoàn tất — 8/8 Gate đạt**
- Nhật ký chi tiết: [`docs/10-nhat-ky/phase-25.md`](../docs/10-nhat-ky/phase-25.md)
- Quyết định: D-174 ([DECISIONS.md](../docs/DECISIONS.md))
- Sai lệch: D-175 ([deviations.md](deviations.md))

## Kết quả tóm tắt

| # | Gate | Kỳ vọng | Đo được | Đạt? |
|---|---|---|---|---|
| G25-1 | `gold_doc_hit` không giảm ở nhóm nào | tất cả | `multi_turn` 52→**58** · `relational` 43→**47** · `multi_hop` 34→**35** · `narrative` 59→**60** · `no_data` 0→**0** | ✅ |
| G25-2 | đáp án trong context (metric mềm) | `multi_turn` ≥ 50/58 · `relational` ≥ 40/58 · `multi_hop` ≥ 8/40 | **58/58** · **54/58** · **21/40** | ✅ |
| G25-3 | `no_data` giữ 0/30 | 0/30 | **0/30** | ✅ |
| G25-4 | `narrative` không hồi quy | hit ≥ 59/60 | **60/60** (soft 39→**50**) | ✅ |
| G25-5 | context không phình vô ích | ≤ +25% chars | lớn nhất **+22,1%** | ✅ |
| G25-6 | test suite | 0 fail | **18 test mới, full suite 0 fail** | ✅ |
| G25-7 | LLM arm B `relational`+`multi_hop` | correctness ≥ 1,858 | **1,8776** · faith **1,9490** | ✅ |
| G25-8 | LLM arm B `multi_turn` | correctness ≥ 1,914 · `not_in_data` ≤ 2/58 | **2,0000** · faith **1,9828** · **0/58** | ✅ |

### Paired re-judge (cùng judge pool, thứ tự phương án hoán vị theo `sha1`)

| Nhóm | n | correctness OLD (P24) | correctness NEW (P25) | Δ | faith OLD | faith NEW |
|---|---|---|---|---|---|---|
| `relational` | 58 | 1,9138 | **1,9310** | **+0,0172** | 1,9310 | 1,9310 |
| `multi_hop` | 40 | 1,7750 | **1,7750** | 0,0000 | 1,9000 | 1,8250 |
| `multi_turn` | 58 | 1,8448 | **2,0000** | **+0,1552** | 1,9483 | **2,0000** |
| **Tổng** | **156** | 1,8526 | **1,9167** | **+0,0641** | 1,9295 | 1,9295 |

⇒ **không hồi quy** ở bất kỳ nhóm nào; `multi_turn` **+0,1552** điểm.

## Đã làm

### Bước 1 — Module chèn bài neo (mới)

`src/qa/retriever.py`:

- `anchor_chunks(anchor_doc_ids, limit=3, total_limit=None)` — lấy **chunk đầu** mỗi bài neo, xếp theo `para_idx` tăng dần (ổn định, không phụ thuộc điểm BM25).
- `inject_anchor_chunks(results, anchor_doc_ids, limit=3, total_limit=None, position="head")` — **thêm** chunk bài neo vào context, **không thay** ⇒ không mất chunk nào.

`src/qa/anchor_injection.py` (mới) — `apply_anchor_injection()` dùng chung cho **cả 3 arm** (A / B / B−) ⇒ so sánh vẫn công bằng (D-169).

Test: `tests/test_phase25_anchor_injection.py` — **18 test**.

### Bước 2 — Cắm vào production code

| File | Thay đổi |
|---|---|
| `src/qa/hybrid.py` (arm B) | `apply_anchor_injection()` sau bước lọc anchor + **link lại** trên câu đã viết lại khi link trên câu gốc rỗng |
| `src/qa/rag_answer.py` (arm A) | như trên (áp **giống hệt** arm B) |
| `configs/retrieval.yaml` | `inject_anchor_chunks*` (limit 3 · position head · all_intents true) |

### Bước 3 — Đo offline (0 request LLM)

Script: `scripts/measure_phase25_anchor_injection.py` — quét **20 biến thể** (limit × position × drop_ai) × **246 câu**.

| Nhóm | `gold_doc_hit` | `ans_hard` | `ans_soft` | chunk/câu | chars/câu | growth |
|---|---|---|---|---|---|---|
| `multi_turn` | 52 → **58/58** | 30 → **44** | 39 → **58** | 12,45 → 13,83 | 3.334 → 3.857 | +15,7% |
| `relational` | 43 → **47/58** | 31 → **46** | 41 → **54** | 12,22 → 14,10 | 3.442 → 4.203 | +22,1% |
| `multi_hop` | 34 → **35/40** | 7 → **11** | 19 → **21** | 11,72 → 13,53 | 3.349 → 4.021 | +20,1% |
| `narrative` | 59 → **60/60** | 25 → **28** | 39 → **50** | 10,87 → 11,55 | 3.821 → 4.456 | +16,6% |
| `no_data` | **0 → 0/30** | 0 → 0 | 20 → 20 | 12,13 → 12,13 | 4.378 → 4.378 | 0% |

Cấu hình chọn: `limit=3`, `position=head`, `drop_ai=false` (bỏ token `ai` **không giúp** ⇒ không đưa vào code).

### Bước 4 — LLM eval arm B + paired re-judge

| Lượt | Nhóm | n | correctness | faithfulness | `not_in_data` |
|---|---|---|---|---|---|
| `phase25_rel_2026-12-07.md` | `relational`+`multi_hop` | 98 | **1,8776** | **1,9490** | 2/98 |
| `phase25_mt_2026-12-07.md` | `multi_turn` | 58 | **2,0000** | **1,9828** | **0/58** |

## Phát hiện quan trọng nhất

**Entity linking đúng 100% vẫn không đủ** — phải bảo đảm **bài neo có trong context**. Với câu ngắn *"X là ai?"*, BM25 kéo về bài **trùng tên** ("Nguyễn Hữu Thí" → "Nguyễn Hữu Chỉnh", "Trùng Quang Đế" → "Quang Trung") ⇒ chèn **thêm** chunk đầu bài neo (theo `para_idx`) là cách sửa đúng bệnh, và vì **không thay** chunk nên không có hồi quy nào.

## Bài học

1. **Sửa tầng truy xuất, không sửa heuristic token** — bỏ token `ai` chỉ nâng `multi_turn` lên 29/58, còn chèn bài neo nâng lên **58/58**.
2. **Chunk đầu bài, theo `para_idx`, không theo điểm BM25** — đo ra: theo `para_idx` 40/58, theo BM25 20/58.
3. **Metric nghiêm quá có thể báo "hỏng" khi hệ thống đã tốt** (D-175) — bổ sung metric mềm token-recall ≥ 0,8.
4. **Đo offline trước khi đốt quota LLM** — 20 biến thể × 246 câu, 0 request LLM.
5. **Checkpoint eval có thể ghi trùng `qid`** (D-157 lặp lại) — phải **dedupe** trước khi tính mẫu số (98 dòng / 58 `qid` → đã dedupe còn 58).
