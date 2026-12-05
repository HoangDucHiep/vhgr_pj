# Phase 23 — Đo lại `multi_turn` + `no_data` và sửa 4 lỗi công cụ đo

- Ngày: 2026-12-05
- Trạng thái: **✅ Hoàn thành — 5/5 Gate đạt**
- Nhật ký chi tiết: [`docs/10-nhat-ky/phase-23.md`](../docs/10-nhat-ky/phase-23.md)

## Kết quả tóm tắt

| # | Gate | Kỳ vọng | Đo được | Đạt? |
|---|---|---|---|---|
| G23-1 | `multi_turn` không hồi qui | B ≫ B− | **1,914 vs 1,397** | ✅ |
| G23-2 | `no_data` abstain đúng | ≥ 29/30 | **29/30** | ✅ |
| G23-3 | gold hit rate không giảm | ≥ 24/58 | **24/58** | ✅ |
| G23-4 | công cụ đo không lỗi âm thầm | 0 lỗi | **4/4 đã sửa + test** | ✅ |
| G23-5 | test suite | pass | **12 test mới, full suite 0 fail** | ✅ |

## Đã làm

### Bước 1 — Đo offline (0 request LLM)

Gold hit rate: `multi_turn` **24/58** (không đổi so với P19) · `no_data`
**0/30** (đúng — ngoài corpus).

### Bước 2 — Eval 58 câu `multi_turn` + 30 câu `no_data` (3 arm)

| Nhóm | Chỉ số | A | **B** | B− | B (P19 re-judged) |
|---|---|---|---|---|---|
| `multi_turn` | correctness | 1,431 | **1,914** | 1,397 | 1,966 |
| `multi_turn` | faithfulness | 1,957 | **1,948** | 2,000 | 1,948 |
| `multi_turn` | `not_in_data` | 12 | **0** | 14 | 0 |
| `no_data` | correctness | 1,967 | **2,000** | 2,000 | 1,967 |
| `no_data` | `not_in_data` | 29 | **29** | 29 | 29 |

⇒ **Không có hồi qui thật** (delta correctness B chỉ **−0,052**, faithfulness
**0,000**) ⇒ chỉ là **judge drift** nhỏ.

### Bước 3 — Đo chất lượng context cho **mọi** nhóm

Script mới `scripts/measure_phase23_kg_quality_all_groups.py`:

| Nhóm | KG edges | `kg_uncorroborated_ratio` | `kg_share_mean` | `off_doc_text_ratio` |
|---|---|---|---|---|
| `narrative` | 40 | **0,00%** | **11,53%** | 7,81% |
| `multi_turn` | 1.246 | **77,77%** | **57,61%** | 33,29% |
| `relational` | 1.291 | **63,05%** | **58,09%** | 45,62% |
| `multi_hop` | 787 | **52,35%** | **59,13%** | 49,25% |

⇒ **Phát hiện**: nhóm `kg_first` có KG chiếm **58–59%** context (vượt
`KG_FIRST_BUDGET_RATIO` 0,40) và **52–78%** cạnh không có căn cứ — **cùng
bệnh** với `narrative` đã sửa ở Phase 22 ⇒ **hướng Phase 24**.

### Bước 4 — Sửa 4 lỗi công cụ đo (D-171)

| # | Lỗi | Hậu quả |
|---|---|---|
| B1 | `split_context()` giả định văn bản luôn trước KG | `kg_share_mean` = **1,0** cho nhóm `kg_first` |
| B2 | `iter_kg_edges()` thiếu khoá `source`/`target` | `KeyError` ⇒ không đo được nhóm có cạnh rác |
| B3 | `rejudge_all.py` đọc `question` ở top-level | judge nhận `question=""` ⇒ **chấm sai 88 câu** |
| B4 | `rejudge_all.py` hardcode cooldown 6 giờ | 1 lần 429 ⇒ treo cả lượt |

Test: `tests/test_phase23_context_quality_tools.py` — **12 test**.

### Bước 5 — Tài liệu

- `docs/10-nhat-ky/phase-23.md` + `so-lieu/phase-23.json`
- `docs/DECISIONS.md` (D-171) · `docs/PROGRESS.md` · `docs/09-ke-hoach-thuc-thien.md`
- `docs/10-nhat-ky/README.md`

## Sai lệch so với kế hoạch

Phase 23 không có kế hoạch riêng — đây là phase **tiếp nối** Phase 22 (đóng
G21-9) để đo nốt 2 nhóm eval còn lại. Không có deviation về mặt phương pháp;
điểm đáng lưu ý là **4 lỗi công cụ đo** chỉ lộ ra khi đo nhóm `kg_first`
(B1/B2) và khi re-judge baseline (B3/B4) — xem D-171.
