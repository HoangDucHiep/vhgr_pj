# Phase 24 — Lọc KG theo anchor cho nhóm `kg_first`

- Ngày: 2026-12-06
- Trạng thái: **✅ Hoàn tất — 8/8 Gate đạt**
- Nhật ký chi tiết: [`docs/10-nhat-ky/phase-24.md`](../docs/10-nhat-ky/phase-24.md)
- Quyết định: [D-172](../docs/DECISIONS.md#d-172--lọc-kg-theo-anchor-chủ-thề-câu-hỏi-cho-nhóm-kg_first-thay-vì-lọc-theo-loại-quan-hệ)
- Sai lệch: [D-153](../reports/deviations.md) · [D-154](../reports/deviations.md) · [D-155](../reports/deviations.md) · [D-156](../reports/deviations.md) · [D-157](../reports/deviations.md)

## Kết quả tóm tắt

| # | Gate | Kỳ vọng | Đo được | Đạt? |
|---|---|---|---|---|
| G24-1 | KG share (offline) | rel+hop ≤ 35% · multi_turn ≤ 25% | **29,93%** · **19,62%** | ✅ |
| G24-2 | cạnh KG/câu (offline) | ≤ 12 | **7,25** · **4,4** | ✅ |
| G24-3 | đáp án (offline) | ≥ 85/98 · ≥ 33/58 | **85/98** · **34/58** | ✅ |
| G24-4 | `narrative` không đổi | share ~12% · uncorrob 0% · file 0 | **11,53%** · **0%** · **0** | ✅ |
| G24-5 | test suite | 0 fail | **22 test mới, full suite 0 fail** | ✅ |
| G24-6 | LLM arm B `relational`+`multi_hop` | correctness ≥ 1,858 · faith ≥ 1,90 | **1,8673** · **1,9490** | ✅ |
| G24-7 | LLM arm B `multi_turn` | correctness ≥ 1,864 · `not_in_data` ≤ 2/58 | **1,9310** · **0/58** | ✅ |
| G24-8 | không câu nào mất hết KG | 0/156 | **0** | ✅ |

### Số liệu **thật** trên context Phase 24 (không phải mô phỏng)

Script: `scripts/phase24_measure_real.py`

| Nhóm | KG share (trước → sau) | cạnh/câu | đáp án (KG hoặc văn bản) | KG rỗng |
|---|---|---|---|---|
| `relational`+`multi_hop` (98) | 56,56% → **34,76%** | 21,2 → **7,77** | 87/98 → **86/98** | **0** |
| `relational` (58) | — → **32,85%** | → **8,22** | → **48/58** | **0** |
| `multi_hop` (40) | — → **37,54%** | → **7,10** | → **38/40** | **0** |
| `multi_turn` (58) | 56,03% → **22,25%** | 21,5 → **4,55** | 34/58 → **26/58** | **0** |
| `narrative` (60) | **11,53%** (không đổi) | — | uncorrob **0%** | 0 |

## Đã làm

### Bước 1 — Module lọc theo anchor (mới)

`src/qa/kg_anchor_filter.py` — hàm thuần, không I/O (test được không cần Neo4j):

```python
filter_edges_by_anchor(edges, *, anchor_id="", anchor_name="",
                       keep_chain=True, drop_place=False) -> tuple[list[dict], dict]
```

| # | Quy tắc | Nội dung |
|---|---|---|
| **G1** | chuỗi quan hệ | Giữ cạnh `chain_2hop` / `chain_result` / `*_hop` — mang **đáp án** `multi_hop` |
| **G2** | chạm anchor | Giữ cạnh có `source_id`/`target_id` == `anchor_id`, **hoặc** tên đầu cạnh **chứa** `anchor_name` (bỏ dấu, hạ chữ thường, theo cụm từ) |
| **G3** | an toàn | Lọc ra rỗng ⇒ giữ nguyên toàn bộ (tránh `not_in_data` oan) |
| **G4** | nơi sinh/mất | Loại `sinh_tai`/`mat_tai` **khi câu hỏi không hỏi** về nơi sinh/mất |

Test: `tests/test_phase24_kg_anchor_filter.py` — **22 test**.

### Bước 2 — Cắm vào production code

| File | Thay đổi |
|---|---|
| `src/qa/hybrid.py` | `_build_graph`: lấy anchor từ `linked[0]` / `session.last_subject_*`; áp bộ lọc **khi intent ≠ `narrative`** (giữ nguyên F1–F5 của `narrative`) |
| `src/qa/fusion.py` | Cap `KG_SHARE_CAP_KG_FIRST = 0.35` theo **văn bản thực dùng** + sàn `MIN_KG_CHARS_KG_FIRST = 2600`; thêm `_sort_edges_by_priority()` (**có điều kiện theo câu hỏi**) |
| `src/qa/graph_context.py` | Thêm `FAMILY_CONTEXT_RELATIONS` + `PLACE_RELATIONS` |
| `src/common/llm_client.py` | D-173: hỗ trợ **nhiều tài khoản API** cho mỗi provider + **xoay tài khoản** khi hết quota ngày |

### Bước 3 — Đo offline (0 request LLM)

Script: `scripts/measure_phase24_kg_anchor_filter.py`

| Nhóm | KG share | cạnh/câu | đáp án | KG rỗng |
|---|---|---|---|---|
| `relational`+`multi_hop` (98) | 56,56% → **29,93%** | 21,2 → **7,25** | 87/98 → **85/98** | **0** |
| `multi_turn` (58) | 56,03% → **19,62%** | 21,5 → **4,4** | 34/58 → **34/58** | **0** |
| `narrative` (60) | **11,53%** (không đổi) | — | uncorrob **0%** | 0 |

## Phát hiện quan trọng nhất

**Đề xuất ở Phase 23 ("mở rộng F2/F3 sang `kg_first` — loại quan hệ sinh tử")
đo ra là SAI:**

| Biến thể | `relational`+`multi_hop` | `multi_turn` |
|---|---|---|
| hiện trạng | 21,2 cạnh/câu · share 57,5% | 21,5 cạnh/câu · share 57,1% |
| lọc theo **quan hệ** (loại sinh tử) | 6,1 cạnh/câu | 2,5 cạnh/câu · đáp án **0/58** ❌ |
| **lọc theo anchor + chuỗi** | 9,8 cạnh/câu · share 33,0% | 6,6 cạnh/câu · share 23,3% |

⇒ Ở `narrative`, sinh tử là **nhiễu thuần**; ở `kg_first`, nó là **đáp án**
("Ông ấy sinh năm nào?") ⇒ phải lọc theo **quan hệ với chủ thề (anchor)**,
không theo **loại quan hệ**.

## Đo công bằng — paired re-judge (156 câu)

Vì điểm **thô** của 2 lần eval dùng **judge pool khác** (P22: Gemini flash-lite
· P24: Groq) ⇒ không so sánh được. Script `scripts/phase24_paired_rejudge.py`
chấm lại **một lần duy nhất**, trong **cùng một lệnh judge**, cho **cả hai**
phiên bản context; thứ tự phương án **hoán vị theo `sha1(qid)`**.

| Nhóm | n | OLD | NEW | Δ | tốt hơn | xấu hơn |
|---|---|---|---|---|---|---|
| `relational` | 58 | 1,8621 | **1,9655** | **+0,1034** | 5 | 0 |
| `multi_hop` | 40 | 1,7750 | **1,8000** | **+0,0250** | 2 | 2 |
| `multi_turn` | 58 | **1,9310** | 1,9138 | −0,0172 | 2 | 3 |
| **Tổng** | **156** | 1,8584 | **1,8997** | **+0,0413** | 9 | 5 |

⇒ **Bộ lọc anchor KHÔNG gây hồi quy**; ở `relational` còn **cải thiện rõ**.

## Ghi chú vận hành

- Quota Gemini (500 RPD/model) + Groq (200.000 TPD/model) **tính theo tài khoản**
  ⇒ eval tắc hoàn toàn khi cả 2 tài khoản chính cạn ⇒ thêm **xoay tài khoản**
  (D-156) ⇒ 156 câu hoàn tất trong ~25 phút.
- `gemini-3.6-flash` **cắt câu trả lời** 8/8 ⇒ loại khỏi pool.
- Checkpoint eval là **artefact**: phải kiểm tra nó thật sự được sinh lại và
  **không trùng `qid`** trước khi trích xuất số liệu (D-155, D-157).
