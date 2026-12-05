# Phase 24 — Lọc KG theo anchor cho nhóm `kg_first`

**Ngày:** 06/12/2026 · **Quyết định:** D-172 · **Báo cáo:** `reports/phase_24_report.md`

---

## 1. Bối cảnh

Phase 23 (D-171) đo lại **mọi** nhóm eval và phát hiện nhóm dùng chiến lược
`kg_first` (`relational` / `multi_hop` / `multi_turn`) có **cùng bệnh** với
`narrative` đã sửa ở Phase 22:

| Nhóm | KG share | `kg_uncorroborated_ratio` | cạnh/câu |
|---|---|---|---|
| `narrative` (đã sửa P22) | 11,53% | **0,00%** | 0,7 |
| `multi_turn` | **57,61%** | **77,77%** | 21,5 |
| `relational` | **58,09%** | **63,05%** | 22,3 |
| `multi_hop` | **59,13%** | **52,35%** | 19,7 |

⇒ Ở nhóm `kg_first`, KG chiếm **hơn một nửa** context — **vượt** cả
`KG_FIRST_BUDGET_RATIO = 0,40` lẫn ngưỡng **20%** của D-166.

**Nguyên nhân gốc:** [fusion.py](../src/qa/fusion.py) chỉ lọc KG cho intent
`narrative` (F1–F5), còn `kg_first` lấy **mọi** quan hệ từ
`expand_from_entities()` với `relations=None` ([hybrid.py:470](../src/qa/hybrid.py#L470))
⇒ 1-hop mở rộng từ entity trong chunk kéo theo **sinh tử** của những người
không liên quan (vd `multi_turn`: **724** cạnh `sinh tại`).

---

## 2. Phát hiện quyết định — **không** được lọc theo quan hệ

Giả thuyết ban đầu (theo đúng đề xuất ở Phase 23): *"mở rộng bộ lọc F2/F3
sang `kg_first` — loại quan hệ sinh tử (`sinh tại`/`sinh năm`/`mất tại`/
`mất năm`)"*.

**Đo được thì SAI.** Mô phỏng offline trên 156 câu:

| Biến thể | `relational`+`multi_hop` | `multi_turn` |
|---|---|---|
| hiện trạng | 21,2 cạnh/câu · share 57,5% · đáp án **86/98** | 21,5 cạnh/câu · share 57,1% · đáp án **29/58** |
| lọc theo quan hệ (loại sinh tử) | 6,1 cạnh/câu | 2,5 cạnh/câu · đáp án **0/58** ❌ |
| **lọc theo anchor + chuỗi** | **9,8** cạnh/câu · share **33,0%** · đáp án **82/98** | **6,6** cạnh/câu · share **23,3%** · đáp án **29/58** |

⇒ Loại nhóm quan hệ sinh tử làm đáp án trong KG của `multi_turn` rơi từ
**29/58 → 0/58** ⇒ phá hủy hoàn toàn nhóm câu hỏi *"Ông ấy sinh năm nào?" /
"Mai Ngọc Đỉnh mất năm nào?"*.

**Vì sao khác `narrative`?** Ở `narrative`, câu hỏi kể diễn biến ⇒ sinh tử
là **nhiễu thuần**. Ở `relational`/`multi_turn`, câu hỏi **hỏi đúng** về
sinh/mất ⇒ sinh tử là **đáp án**.

⇒ **D-172: lọc theo quan hệ với chủ thề câu hỏi (anchor), KHÔNG lọc theo
loại quan hệ.**

---

## 3. D-172 — Bộ lọc theo anchor

Module mới [src/qa/kg_anchor_filter.py](../src/qa/kg_anchor_filter.py) —
hàm **thuần**, không I/O (test được không cần Neo4j):

```python
filter_edges_by_anchor(edges, *, anchor_id="", anchor_name="",
                       keep_chain=True, drop_place=False) -> tuple[list[dict], dict]
```

### 3.1 Bốn quy tắc

| # | Quy tắc | Nội dung |
|---|---|---|
| **G1** | chuỗi quan hệ | Giữ mọi cạnh `method == "chain_2hop"`, `relation == "chain_result"`, hoặc `relation.endswith("_hop")` — cạnh mang **đáp án** của `multi_hop` (D-120) |
| **G2** | chạm anchor | Giữ cạnh có `source_id`/`target_id` == `anchor_id`, **hoặc** tên một đầu cạnh (bỏ dấu, hạ chữ thường) **chứa** `anchor_name` |
| **G3** | an toàn | Lọc ra **rỗng** ⇒ trả về nguyên danh sách cạnh (tránh câu mất hết KG ⇒ tránh `not_in_data` oan) |
| **G4** | nơi sinh/mất | Loại cạnh `sinh_tai`/`mat_tai`/`dong_doi_tai` **khi câu hỏi không hỏi** về nơi sinh/mất |

### 3.2 Vì sao so khớp tên "chứa" chứ không "bằng"?

Tên node trong KG và tên chủ thề trong câu hỏi **không giống hệt**
(vd "Nguyễn Nghi (tiến sĩ)" trong câu hỏi vs "Nguyễn Nghi" trong KG) ⇒ so
khớp "bằng" bỏ sót. ⇒ So khớp theo **cụm từ**: tên node chứa **toàn bộ**
chuỗi chủ thề đã chuẩn hoá.

⚠️ Nhưng tên tiếng Việt có thể rất ngắn ("Trần") ⇒ dễ trùng tên ⇒ chỉ dùng
so khớp tên khi chuỗi chủ thề ≥ `MIN_ANCHOR_NAME_LEN = 4` ký tự; nếu quá
ngắn ⇒ chỉ so khớp theo `entity_id`.

### 3.3 Áp dụng

- [hybrid.py](../src/qa/hybrid.py) `_build_graph`: lấy anchor từ `linked[0]`
  (`entity_id`, `canonical_name`), fallback `session.last_subject_entity_id` /
  `session.last_subject_name`; áp bộ lọc **khi intent ≠ `narrative`**
  (giữ nguyên đường F1–F5 của `narrative`).
- Đo được: `relational`, `multi_hop`, `multi_turn` trong bộ eval đều được
  phân loại intent = `relational` (156/156 câu) ⇒ **một đường lọc phủ hết**.

---

## 4. D-172 (tiếp) — Cap KG share + ưu tiên cạnh

### 4.1 Cap theo **văn bản thực dùng**

`KG_FIRST_BUDGET_RATIO = 0,40` tính trên `char_budget` (12.000) nhưng văn bản
thực dùng thường **ít hơn nhiều** ⇒ KG chiếm tỉ lệ thực tế tới 57–59% ⇒
ngợp.

⇒ Thêm cap theo **văn bản thực dùng** (giống `narrative`):

```python
KG_SHARE_CAP_KG_FIRST = 0.35
MIN_KG_CHARS_KG_FIRST = 3000
kg_budget = min(kg_budget, max(int(used_text * 0.35 / 0.65), MIN_KG_CHARS_KG_FIRST))
```

### 4.2 Vì sao cần **sắp cạnh theo ưu tiên**?

`fuse()` giữ cạnh **theo thứ tự** cho tới khi hết ngân sách ⇒ cạnh nằm
**sau** bị cắt oan. ⇒ Thêm `_sort_edges_by_priority()`:

1. **Cạnh chuỗi** (`chain_2hop` / `chain_result` / `*_hop`) — đáp án `multi_hop`.
2. **Cạnh quan hệ gia đình** (`FAMILY_CONTEXT_RELATIONS`: `cha_cua`, `me_cua`,
   `vo_cua`, `chong_cua`, `con_cua`, `anh_em_cua`…) — nhóm câu hỏi `relational`
   hỏi đúng nhóm này ⇒ cạnh này **thường là đáp án**.
3. Cạnh còn lại — giữ nguyên thứ tự gốc.

### 4.3 Vì sao **loại nơi sinh/mất** khi câu hỏi không hỏi (G4)?

Đo được: sau khi lọc theo anchor, nhóm `sinh tại`/`mất tại` vẫn chiếm
**23,2%** ký tự KG ở `multi_turn` và **16,3%** ở `relational`+`multi_hop` —
lớn nhất mọi nhóm quan hệ. Nhưng câu hỏi *"X là ai?"* / *"Ông ấy sinh **năm**
nào?"* **không** cần nơi sinh ⇒ loại (trừ khi câu hỏi hỏi đúng *"sinh tại đâu?"*).

⚠️ **Khác Phase 22:** ở `narrative` loại sinh tử là **an toàn**; ở `kg_first`
chỉ loại **khi câu hỏi không hỏi** ⇒ vẫn giữ được câu hỏi "sinh tại đâu?".

---

## 5. Kết quả đo offline (0 request LLM)

Script: `scripts/measure_phase24_kg_anchor_filter.py`
(checkpoint: `eval_phase22_rel_checkpoint.jsonl` + `eval_phase23_mt_checkpoint.jsonl`).

| Nhóm | KG share | cạnh/câu | đáp án (KG hoặc văn bản) | KG rỗng |
|---|---|---|---|---|
| `relational`+`multi_hop` (98) | 56,56% → **29,93%** | 21,2 → **7,25** | 87/98 → **85/98** | **0** |
| `multi_turn` (58) | 56,03% → **19,62%** | 21,5 → **4,4** | 34/58 → **34/58** | **0** |
| `narrative` (60) | **11,53%** (không đổi) | — | `uncorrob` **0%** | 0 |

### 5.1 Quét ngưỡng cap (chọn cấu hình tối ưu)

| Cap + sàn | `relational`+`multi_hop` | `multi_turn` |
|---|---|---|
| 0,30 + 1.200 | 26,3% · **80/98** ❌ | 23,1% · **30/58** ❌ |
| 0,35 + 2.000 | 30,5% · 84/98 | 25,8% · 34/58 |
| 0,35 + 3.000 | 33,9% · 85/98 | 26,6% · 34/58 |
| **0,35 + 3.000 + G4 (loại nơi sinh/mất)** | **30,0% · 85/98** ✅ | **19,6% · 34/58** ✅ |

⇒ Chỉ có **G4** mới đạt được **cả** G24-1 (share) **và** G24-3 (đáp án) cùng
lúc: giảm share mà **không** mất đáp án nào.

---

## 6. Tóm tắt Gate

| # | Gate | Kỳ vọng | Đo được | Đạt? |
|---|---|---|---|---|
| G24-1 | KG share (offline) | rel+hop ≤ 35% · multi_turn ≤ 25% | **29,93%** · **19,62%** | ✅ |
| G24-2 | cạnh KG/câu (offline) | ≤ 12 | **7,25** · **4,4** | ✅ |
| G24-3 | đáp án (offline) | ≥ 85/98 · ≥ 33/58 | **85/98** · **34/58** | ✅ |
| G24-4 | `narrative` không đổi | share 11,99% · uncorrob 0% · file 0 | **11,53%** · **0%** · **0** | ✅ |
| G24-5 | test suite | 0 fail | **22 test mới, full suite 0 fail** | ✅ |
| G24-6 | LLM arm B rel+hop | correctness ≥ 1,858 · faith ≥ 1,90 | (đo ở mục 7) | ⏳ |
| G24-7 | LLM arm B multi_turn | correctness ≥ 1,864 · `not_in_data` ≤ 2/58 | (đo ở mục 7) | ⏳ |
| G24-8 | không câu nào mất hết KG | 0/156 | **0** | ✅ |

---

## 7. Kết quả đánh giá LLM (arm B)

*(điền sau khi chạy eval)*

---

## 8. Bài học

1. **Đo trước khi sửa — và đo cả hướng sửa "đúng theo đề xuất".** Đề xuất
   "mở rộng F2/F3 sang `kg_first`" (loại quan hệ sinh tử) **đo ra là sai**:
   đáp án `multi_turn` rơi **29/58 → 0/58**. ⇒ Cùng một nhóm quan hệ có thể
   là **nhiễu** ở `narrative` nhưng là **đáp án** ở `kg_first`.
2. **"Nhiễu" phải được đo theo quan hệ với chủ thề, không theo loại quan
   hệ.** Câu hỏi "Ai là cha của X?" không cần `sinh tại` của X — nhưng "Ông
   ấy sinh năm nào?" **cần**. ⇒ Bộ lọc đúng là bộ lọc **anchor**.
3. **Cap ngân sách không cắt đúng thứ cần giữ** nếu thứ tự cạnh ngẫu
   nhiên. ⇒ Phải **sắp cạnh theo ưu tiên** *trước khi* cap.
4. **Câu hỏi là tín hiệu.** Loại "nơi sinh/mất" **có điều kiện** (chỉ khi
   câu hỏi không hỏi) là mẹo đơn giản mà hiệu quả: giảm 7,0 điểm share ở
   `multi_turn` mà **không** mất đáp án nào.
