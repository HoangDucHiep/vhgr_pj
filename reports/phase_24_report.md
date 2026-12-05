# Phase 24 — Lọc KG theo anchor cho nhóm `kg_first`

- Ngày: 2026-12-06
- Trạng thái: **🔄 Đang chạy eval LLM (G24-6/G24-7)**
- Nhật ký chi tiết: [`docs/10-nhat-ky/phase-24.md`](../docs/10-nhat-ky/phase-24.md)
- Quyết định: [D-172](../docs/DECISIONS.md#d-172--lọc-kg-theo-anchor-chủ-thề-câu-hỏi-cho-nhóm-kg_first-thay-vì-lọc-theo-loại-quan-hệ)

## Kết quả tóm tắt (offline — 0 request LLM)

| # | Gate | Kỳ vọng | Đo được | Đạt? |
|---|---|---|---|---|
| G24-1 | KG share (`relational`+`multi_hop`) | ≤ 35% | **29,93%** | ✅ |
| G24-1 | KG share (`multi_turn`) | ≤ 25% | **19,62%** | ✅ |
| G24-2 | cạnh KG/câu | ≤ 12 | **7,25** · **4,4** | ✅ |
| G24-3 | đáp án (KG hoặc văn bản) | ≥ 85/98 · ≥ 33/58 | **85/98** · **34/58** | ✅ |
| G24-4 | `narrative` không đổi | share ~12% · uncorrob 0% · file 0 | **11,53%** · **0%** · **0** | ✅ |
| G24-5 | test suite | 0 fail | **22 test mới, full suite 0 fail** | ✅ |
| G24-8 | không câu nào mất hết KG | 0/156 | **0** | ✅ |
| G24-6 | LLM arm B `relational`+`multi_hop` | correctness ≥ 1,858 · faith ≥ 1,90 | ⏳ | ⏳ |
| G24-7 | LLM arm B `multi_turn` | correctness ≥ 1,864 · `not_in_data` ≤ 2/58 | ⏳ | ⏳ |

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
| `src/qa/fusion.py` | Cap `KG_SHARE_CAP_KG_FIRST = 0.35` theo **văn bản thực dùng** + sàn `MIN_KG_CHARS_KG_FIRST = 3000`; thêm `_sort_edges_by_priority()` |
| `src/qa/graph_context.py` | Thêm `FAMILY_CONTEXT_RELATIONS` + `PLACE_RELATIONS` |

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

⇒ Ở `narrative`, sinh tử là **nhiễu thuần**; Ở `kg_first`, nó là **đáp án**
("Ông ấy sinh năm nào?") ⇒ phải lọc theo **quan hệ với chủ thề (anchor)**,
không theo **loại quan hệ**.

## Ghi chú vận hành

Lượt eval đầu tiên (00:21) dừng ở 23/98 câu vì **Gemini hết RPD** (429) và
**Groq gần cạn TPD** (`qwen/qwen3.8-27b`: 197.536/200.000 token/ngày).
⇒ Chuyển ưu tiên provider sang `groq,gemini` và thêm model dự phòng
(`openai/gpt-oss-20b`) rồi chạy lại với `--resume`.
