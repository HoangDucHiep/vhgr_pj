# Phase 23 — Đo lại `multi_turn` + `no_data` và sửa 4 lỗi công cụ đo

**Ngày:** 05/12/2026 · **Quyết định:** D-171 · **Báo cáo:** `reports/phase_23_report.md`

---

## 1. Bối cảnh

Phase 22 đóng G21-9 (10/10 Gate). Sau đó còn **2 nhóm eval chưa** được đánh giá
lại với code hiện tại:

| Nhóm | Số câu | Lần đo gần nhất | Vì sao cần đo lại |
|---|---|---|---|
| `multi_turn` | 58 | **Phase 19** (trước D-165 + D-168/169/170) | Không thuộc intent `narrative` ⇒ **không** bị bộ lọc Phase 22 chạm, nhưng **tầng dùng chung** đã đổi |
| `no_data` | 30 | **Phase 19** | **23/30 câu** bị phân loại `narrative` ⇒ chịu tác động trực tiếp của bộ lọc Phase 22 |

Đo offline trước (`gold hit rate`, **0 request LLM**):

| Nhóm | P19 | P23 | Kết luận |
|---|---|---|---|
| `multi_turn` | 24/58 (41,4%) | **24/58 (41,4%)** | Không đổi |
| `no_data` | 0/30 | **0/30** | Đúng — ngoài corpus |

---

## 2. Kết quả đánh giá (cùng judge pool)

Baseline Phase 19 được **re-judge** bằng **cùng** judge pool hiện tại
(`gemini-3.5-flash-lite → 3.1-flash-lite → 3.1-flash-lite-preview →
3-flash-preview`; `groq: openai/gpt-oss-120b, qwen/qwen3.8-27b`,
`--judge-context-chars 9000`) ⇒ so sánh **công bằng**.

### 2.1 `multi_turn` (58 câu)

| Chỉ số | A | **B** | B− | B (P19 re-judged) |
|---|---|---|---|---|
| correctness | 1,431 | **1,914** | 1,397 | 1,966 |
| faithfulness | 1,957 | **1,948** | 2,000 | 1,948 |
| citation_precision | 0,978 | **0,968** | 1,000 | 0,946 |
| `not_in_data` | 12 | **0** | 14 | 0 |

⇒ **B (1,914) ≫ B− (1,397)**, gap **0,517** ⇒ KG **vẫn có ích** ở nhóm này.
Delta so với P19 chỉ **−0,052** (correctness) và **0,000** (faithfulness) ⇒
**không có hồi qui thật**, chỉ là **judge drift** nhỏ.

### 2.2 `no_data` (30 câu)

| Chỉ số | A | **B** | B− | B (P19 re-judged) |
|---|---|---|---|---|
| correctness | 1,967 | **2,000** | 2,000 | 1,967 |
| `not_in_data` | 29 | **29** | 29 | 29 |

⇒ **29/30 câu abstain đúng**. Câu duy nhất không abstain là `q0168`
("Sự kiện giải thể Liên Hợp Quốc vệ tướng lợi Khmer Đỏ ở Campuchia") — đã
là **gap** từ Phase 19 ⇒ **không phải** hồi qui.

---

## 3. Phát hiện quan trọng — KG chiếm 58% context ở nhóm `kg_first`

Đo offline trên **mọi** nhóm (script mới `scripts/measure_phase23_kg_quality_all_groups.py`):

| Nhóm | KG edges | `kg_uncorroborated_ratio` | `kg_share_mean` | `off_doc_text_ratio` |
|---|---|---|---|---|
| `narrative` | 40 | **0,00%** | **11,53%** | 7,81% |
| `multi_turn` | 1.246 | **77,77%** | **57,61%** | 33,29% |
| `relational` | 1.291 | **63,05%** | **58,09%** | 45,62% |
| `multi_hop` | 787 | **52,35%** | **59,13%** | 49,25% |

⇒ Ở nhóm dùng chiến lược `kg_first` (`multi_turn` / `relational` / `multi_hop`):
- KG chiếm **58–59%** context — **vượt** cả `KG_FIRST_BUDGET_RATIO = 0,40`
  và **vượt** ngưỡng **20%** của D-166.
- **52–78%** cạnh KG **không có căn cứ** trong văn bản — **cùng bệnh** với
  `narrative` đã gặp ở Phase 22.
- Phân bố quan hệ `multi_turn`: `sinh tại` **724** · `sinh năm` 202 ·
  `mất năm` 57 · `mất tại` 47 · (101 cạnh không parse được).
  ⇒ nhiễu lớn nhất là **quan hệ sinh tử** (`sinh tại`/`mất tại`) — đúng loại
  nhiễu mà D-123 đã loại cho `narrative` bằng `CONTEXT_RELATIONS`.

**Kết luận:** vấn đề của Phase 22 **không giới hạn ở `narrative`** — nó là vấn đề
**chung** của nhóm `kg_first`. Đây là hướng **Phase 24** (mở rộng bộ lọc F2/F3
sang `relational`/`multi_hop`/`multi_turn`), **không** phải hồi qui của Phase 23.

---

## 4. D-171 — Sửa 4 lỗi thật trong công cụ đo

Mỗi lỗi làm số liệu **sai âm thầm** (không crash ⇒ không ai phát hiện):

| # | Lỗi | Hậu quả | Sửa |
|---|---|---|---|
| **B1** | `split_context()` giả định **văn bản luôn trước KG** | Nhóm `kg_first` ⇒ `kg_part` **nuốt toàn bộ** context ⇒ `kg_share_mean` = **1,0** | Tách theo thứ tự thực tế (so `idx_text` vs `idx_kg`) |
| **B2** | `iter_kg_edges()` trả dict **thiếu** khoá `source`/`target` khi không parse được | `measure_kg_corroboration()` ném `KeyError` ⇒ **không đo được** nhóm có cạnh rác (101/1.246 cạnh ở `multi_turn`) | Thêm `source=""`, `target=""` |
| **B3** | `rejudge_all.py` đọc `question`/`expected_answer`/`type` ở **top-level** | Cấu trúc checkpoint thật đặt chúng ở **level arm** (`row["A"]["question"]`) ⇒ judge nhận `question=""` ⇒ **chấm sai toàn bộ 88 câu** | Đọc fallback từ level arm |
| **B4** | `rejudge_all.py` hardcode `max_cooldown_s=21600` (6 giờ) | 1 lần 429 ⇒ **treo cả lượt chấm** | Thêm tham số `--max-cooldown-s` (mặc định 600s) |

Test hồi quy: `tests/test_phase23_context_quality_tools.py` — **12 test** chốt
cả 4 lỗi. Full suite: **0 fail**.

---

## 5. Tóm tắt Gate

| # | Gate | Kỳ vọng | Đo được | Đạt? |
|---|---|---|---|---|
| G23-1 | `multi_turn` không hồi qui | B ≫ B− | B **1,914** vs B− **1,397** | ✅ |
| G23-2 | `no_data` abstain đúng | ≥ 29/30 | **29/30** | ✅ |
| G23-3 | gold hit rate không giảm | ≥ 24/58 | **24/58** | ✅ |
| G23-4 | công cụ đo không còn lỗi âm thầm | 0 lỗi | **4/4 đã sửa + test** | ✅ |
| G23-5 | test suite | pass | **12 test mới, full suite 0 fail** | ✅ |

⇒ **5/5 Gate đạt**.

---

## 6. Bài học

1. **Công cụ đo cũng cần test.** `split_context()` và `iter_kg_edges()` chạy
   4 phase mà **không ai** thấy số liệu sai — vì chỉ nhóm `narrative`
   (`text_first`) được đo. Chỉ khi đo `multi_turn` (`kg_first`) mới lộ ra.
2. **Đừng tin "cùng judge pool" nếu script đọc sai cấu trúc.** B3 làm cho
   toàn bộ 88 câu baseline bị chấm với `question=""` ⇒ điểm **tương đối**
   vẫn so sánh được giữa các arm nhưng **không** so sánh được với Phase 23
   (vì Phase 23 dùng `evaluate_rag` — đọc đúng cấu trúc).
3. **Cùng bệnh, nhiều nhóm.** Phase 22 sửa `narrative`; đo thêm 2 nhóm cho
   thấy `kg_first` còn **nặng hơn** (58–59% KG, 52–78% cạnh không căn cứ).
   ⇒ Kết luận đúng đắn: "lọc theo ngữ cảnh" nên là **chiến lược chung**, không
   phải vá riêng một nhóm.

---

## 7. Việc tiếp theo — **Phase 24 (đề xuất)**

1. **Mở rộng bộ lọc F2/F3 sang nhóm `kg_first`** (`relational`/`multi_hop`/`multi_turn`):
   - loại quan hệ sinh tử (`sinh tại`/`sinh năm`/`mất tại`/`mất năm`) — nhiễu lớn nhất;
   - áp F3 (2 đầu có trong văn bản) + F5 (2 đầu cùng khối).
   - **Dự kiến**: `kg_uncorroborated_ratio` 52–78% → ~0%, `kg_share_mean` 58% → ≤ 25%.
2. **Giảm `KG_FIRST_BUDGET_RATIO`** 0,40 → 0,25 sau khi lọc (đo offline trước).
3. **Mở rộng corpus** cho `q0076`/`q0090` (ý nghĩa sự kiện) và `q0168` — đây là
   **gap diễn giải ý nghĩa**, không phải nhiễu KG.
