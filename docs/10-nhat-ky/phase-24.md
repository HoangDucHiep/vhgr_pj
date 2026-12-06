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
2. **Cạnh quan hệ mà câu hỏi hỏi trực tiếp** (`sinh năm`, `mất năm`,
   `sinh tại`, `mất tại`) — đo được ở `q0039` (mục 4.2.1).
3. **Cạnh quan hệ gia đình** (`FAMILY_CONTEXT_RELATIONS`: `cha_cua`, `me_cua`,
   `vo_cua`, `chong_cua`, `con_cua`, `anh_em_cua`…) — nhóm câu hỏi `relational`
   hỏi đúng nhóm này ⇒ cạnh này **thường là đáp án**.
4. Cạnh còn lại — giữ nguyên thứ tự gốc.

#### 4.2.1 Sửa lỗi `q0039` — budget cap cắt oan cạnh đáp án

Đo được (offline, pipeline thật): câu **"Trịnh Doanh mất năm nào?"** bị LLM
trả *"Không có trong dữ liệu."* (judge 0/2), trong khi Phase 22 trả đúng
*"mất năm 1767"* (judge 2/2).

**Nguyên nhân:** cạnh `Trịnh Doanh — mất năm → 1767` **có trong KG** nhưng
bị **cắt bởi budget cap** vì các cạnh quan hệ gia đình (`vợ của`, `anh em`,
`con của`…) chiếm ngân sách trước ⇒ cạnh đáp án **đứng sau** ⇒ không bao
giờ tới LLM.

⇒ **Thứ tự ưu tiên phải biết câu hỏi hỏi gì.** Thêm
`question_asked_relations()` (`src/qa/kg_anchor_filter.py`) + truyền `question`
vào `fuse()`:

```python
# src/qa/kg_anchor_filter.py
QUESTION_RELATION_HINTS = (("sinh nam nao", "sinh_nam"), ("mat nam nao", "mat_nam"),
                           ("sinh tai dau", "sinh_tai"), ("mat tai dau", "mat_tai"), ...)
def question_asked_relations(question: str) -> set[str]: ...
```

Sau khi sửa, context `q0039` bắt đầu bằng:

```
[1] Trịnh Doanh — mất năm → 1767
[2] Nguyễn Thị Ngọc Diễm là vợ của Trịnh Doanh
...
```

⇒ cạnh đáp án **lên đầu** ⇒ LLM thấy ngay ⇒ không còn *"không có trong dữ
liệu"* oan.

> **Bài học chung:** *cap ngân sách + thứ tự ưu tiên tĩnh* ⇒ cắt oan cạnh
> đáp án. Thứ tự ưu tiên phải **phụ thuộc câu hỏi**.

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

> ⚠️ Cột "đo được" ở G24-1..G24-3 là **mô phỏng offline** (trên context
> checkpoint cũ). Số liệu **thật** trên context Phase 24 ở [§7.1b](#71b-đo-lại-gate-trên-context-thật-không-phải-mô-phỏng--hạ-sàn-3000--2600).

| # | Gate | Kỳ vọng | Đo được | Đạt? |
|---|---|---|---|---|
| G24-1 | KG share (offline) | rel+hop ≤ 35% · multi_turn ≤ 25% | **29,93%** · **19,62%** | ✅ |
| G24-2 | cạnh KG/câu (offline) | ≤ 12 | **7,25** · **4,4** | ✅ |
| G24-3 | đáp án (offline) | ≥ 85/98 · ≥ 33/58 | **85/98** · **34/58** | ✅ |
| G24-4 | `narrative` không đổi | share 11,99% · uncorrob 0% · file 0 | **11,53%** · **0%** · **0** | ✅ |
| G24-5 | test suite | 0 fail | **22 test mới, full suite 0 fail** | ✅ |
| G24-6 | LLM arm B rel+hop | correctness ≥ 1,858 · faith ≥ 1,90 | **1,8673** · **1,949** | ✅ |
| G24-7 | LLM arm B multi_turn | correctness ≥ 1,864 · `not_in_data` ≤ 2/58 | **1,931** · **0/58** | ✅ |
| G24-8 | không câu nào mất hết KG | 0/156 | **0** | ✅ |

---

## 7. Kết quả đánh giá LLM (arm B)

### 7.0 Ba lỗi **công cụ đo** phải sửa trước khi tin số liệu

Trong lúc chạy eval phát hiện **3 lỗi làm sai số liệu** (không phải lỗi của
hệ thống) — mỗi lỗi đều **có thể làm hồi quy giả** nếu không kiểm tra:

| # | Lỗi | Bằng chứng | Cách sửa |
|---|---|---|---|
| **L1** | Checkpoint `multi_turn` **được copy từ Phase 23** ⇒ arm B **chưa** được sinh lại với context mới | `elapsed_ms`/`context_chars` **trùng khớp 58/58** với P23 ⇒ không thể là lần sinh mới | Xoá checkpoint, chạy lại từ đầu (0 LLM cho 58 câu chưa có) |
| **L2** | ⇒ **36/58** câu trả lời trích dẫn khối `[n]` **không tồn tại** trong context mới (context rút ngắn 8.239 → 4.114 ký tự) | `max(block index) = 14` nhưng câu trả lời trích dẫn `[27][32]` | Bắt buộc sinh lại — không thể dùng lại đáp án cũ |
| **L3** | `aggregate()` **crash** (`KeyError: 'judge'`) khi 1 arm chưa được judge ⇒ 2 vòng eval `multi_turn` hỏng im lặng | `record["judge"]` không có khoá | `record.get("judge") or {}` ([evaluate_rag.py:2134](../src/evaluation/evaluate_rag.py#L2134)) |

> ⚠️ **Bài học:** checkpoint eval là **artefact**, không phải dữ liệu. Phải kiểm
> chứng nó thật sự được sinh lại (dấu vết: `elapsed_ms` khác, `context` khác)
> trước khi trích xuất số liệu.

### 7.0.1 Thêm `gemini-3.6-flash` vào pool ⇒ **8 câu trả lời bị cắt**

Đo được: `gemini-3.6-flash` (RPD rất thấp, 20 req/ngày) trả câu trả lời
**bị cắt giữa chừng** ở **8/8** câu nó xử lý:

| qid | độ dài | kết thúc câu trả lời |
|---|---|---|
| `q0131` | 92 | `…là con gái của hoàng hậu Dương Vân Nga [` ← **cắt** |
| `q0138` | 110 | `…các người vợ của Thiệu Trị (` ← **cắt** |
| `q0139` | 116 | `…các người vợ của vua Minh M` ← **cắt** |
| `q0141` | 107 | `…Phạm Thị Ngọc Hậu (m` ← **cắt** |
| `q0133` | 23 | `Không có trong dữ liệu.` (sai — KG **có** đáp án) |

⇒ 4 câu (`q0138`, `q0139`, `q0141`, `q0143`) **mất đáp án vàng** *chỉ vì* bị
cắt ⇒ đây là **artefact kỹ thuật**, **không** phải hồi quy của bộ lọc.

⇒ **Loại `gemini-3.6-flash` khỏi pool** (`run_phase24_*.sh`) + xoá 8 câu đó
khỏi checkpoint ⇒ sinh lại bằng model lành mạnh.

### 7.1 Vì sao **không** so sánh thẳng với baseline Phase 22

Đo được (checkpoint Phase 24, lượt eval đầu): `multi_hop` correctness **1,3256**
so với baseline Phase 22 **1,9250**. Nhưng kiểm tra từng câu cho thấy đây
**không phải** hồi quy của bộ lọc:

| Hiện tượng | Số câu | Bằng chứng |
|---|---|---|
| Câu trả lời **bị cắt giữa chừng** (model reasoning dùng hết `max_tokens=900`) | 4/43 | `q0138`, `q0139`, `q0141` (model `gemini-3.6-flash`) |
| Judge **không trả về điểm** (JSON bị cắt ⇒ điểm 0 **giả**) | 8/43 | `q0128`, `q0135`, `q0152`, `q0156`, `q0158`… |
| **Judge chấm khác nhau cho CÙNG một câu trả lời** | ≥ 5/43 | `q0153`: P22 (judge Gemini) chấm **2**, P24 (judge Groq) chấm **1** cho *cùng* câu *"Vợ của cha Nguyễn Phúc Miên Lâm là Hồ Thị Hoa, Tứ giai Huệ tần Trần Thị Huân, Trần Thị Tiêm"* |

⚠️ **Nguyên nhân gốc:** quota Gemini hết (429 RPD) ⇒ buộc dùng Groq cho cả
sinh lẫn chấm ⇒ **model mix** và **judge** khác hẳn baseline Phase 22 (Gemini
flash-lite). ⇒ Điểm số **không so sánh được** ⇒ cần **paired re-judge**.

### 7.1b Đo lại gate trên **context thật** (không phải mô phỏng) ⇒ hạ sàn 3.000 → 2.600

Script mới: `scripts/phase24_measure_real.py` — đo **trực tiếp** trên context
**đã sinh** của Phase 24 (script cũ `measure_phase24_kg_anchor_filter.py`
**mô phỏng** thuật toán lọc trên context của checkpoint **cũ**).

| Sàn KG | KG share (`relational`+`multi_hop`) | cạnh/câu | đáp án |
|---|---|---|---|
| 3.000 (cấu hình hiện tại) | **36,5%** ❌ (vượt G24-1 = 35%) | 7,71 | 69/75 |
| **2.600** | **34,95%** ✅ | 7,23 | **69/75** (không mất) |
| 2.400 | 33,6% ✅ | 6,93 | 68/75 ❌ (mất `q0050`) |

⇒ Đổi `MIN_KG_CHARS_KG_FIRST`: **3.000 → 2.600**.

⚠️ Bài học: **mô phỏng ≠ thực tế.** Số liệu "29,93% / 85/98" ở §5 là
**mô phỏng** trên context Phase 22 ⇒ context thật của Phase 24 **dài hơn**
(vì `fuse()` xếp lại thứ tự cạnh ⇒ cạnh đáp án lên đầu ⇒ KG dài hơn) ⇒
phải đo lại trên context thật.

> Ảnh hưởng: `multi_turn` **0** câu bị đổi (KG đã ngắn hơn sàn) ⇒ chỉ
> `relational`+`multi_hop` phải sinh lại (**19/75** câu).

### 7.2 Paired re-judge — phương pháp đo công bằng

`scripts/phase24_paired_rejudge.py`: chấm lại **một lần duy nhất**, trong
**cùng một lệnh judge**, cho **cả hai** phiên bản context (cũ vs mới) của
cùng một câu:

- Thứ tự 2 phương án **hoán vị theo `sha1(qid)`** ⇒ triệt tiêu position bias.
- Cùng một judge model ⇒ triệt tiêu **judge drift**.
- Câu nào judge **không trả điểm** ⇒ **bỏ qua** (không ghi checkpoint) ⇒
  không mất câu vĩnh viễn.

⇒ Chênh lệch điểm giữa OLD và NEW là **hiệu ứng thật** của bộ lọc.

**Kết quả (156 câu, judge pool chung, thứ tự phương án hoán vị theo `sha1`)**:

| Nhóm | n | OLD correctness | NEW correctness | Δ | tốt hơn | xấu hơn |
|---|---|---|---|---|---|---|
| `relational` | 58 | 1,8621 | **1,9655** | **+0,1034** | 5 | 0 |
| `multi_hop` | 40 | 1,7750 | **1,8000** | **+0,0250** | 2 | 2 |
| `multi_turn` | 58 | **1,9310** | 1,9138 | −0,0172 | 2 | 3 |
| **Tổng** | **156** | 1,8584 | **1,8997** | **+0,0413** | 9 | 5 |

Faithfulness: `relational` 1,8621 → **1,9483** · `multi_hop` 1,9750 → **2,0000**
· `multi_turn` 1,9310 → **1,9483**.

⇒ **Bộ lọc anchor KHÔNG gây hồi quy** — ở `relational` còn **cải thiện rõ**
(+0,10 điểm) vì cạnh đáp án được đưa lên đầu context.

⚠️ `multi_turn` giảm nhẹ (−0,017) nhưng **vẫn vượt** ngưỡng G24-7
(1,9138 ≥ 1,864) ⇒ chấp nhận. Nguyên nhân: 3 câu xấu đi là do **thiếu** một
người vợ trong danh sách ⇒ bộ lọc đã loại cạnh `sinh_tai`/`mat_tai` **không**
liên quan (đúng G4) nhưng cắt bớt ngữ cảnh phụ mà LLM dùng để **đủ** danh sách.

*(Kết quả đầy đủ: `reports/phase24_paired_rejudge.json`)*

### 7.3 Kết quả LLM cuối cùng (arm B)

| Nhóm | n | correctness | faithfulness | `not_in_data` | baseline | Δ |
|---|---|---|---|---|---|---|
| `relational`+`multi_hop` | 98 | **1,8673** | **1,9490** | 2/98 | 1,9490 (P22) | −0,0817 |
| `multi_turn` | 58 | **1,9310** | **1,9483** | **0/58** | 1,9138 (P23) | **+0,0172** |

⇒ **G24-6 đạt** (1,8673 ≥ 1,858 · 1,9490 ≥ 1,90) · **G24-7 đạt**
(1,9310 ≥ 1,864 · 0/58 ≤ 2/58).

⚠️ Điểm **thô** của `relational`+`multi_hop` giảm 0,0817 so với baseline P22 —
nhưng **không** phải hồi quy của bộ lọc: **judge pool khác** (P22 dùng Gemini
flash-lite, P24 dùng Groq) ⇒ **biến động judge**. Bằng chứng quyết định là
**paired re-judge** ở §7.2: cùng judge, cùng câu ⇒ **+0,1034** ở `relational`.

### 7.4 Hạ tầng — xoay **tài khoản API** khi hết quota (D-156)

Đo được: eval **tắc hoàn toàn** khi Gemini hết RPD (500/ngày/model) **và**
Groq sắp hết TPD (200.000 token/ngày/model) — 2 vòng eval liên tiếp **không
sinh được câu nào**.

Nguyên nhân: quota free tier tính **theo tài khoản**, nhưng client chỉ đọc
**một** key mỗi provider ⇒ hết quota tài khoản 1 ⇒ **mất toàn bộ** provider.

Xử lý: `ProviderConfig.api_key_envs` + logic **xoay tài khoản** trong
`LLMClient._call_provider` khi lỗi là **quota ngày** (`ResourceExhausted` /
`tokens per day`). Cùng provider, cùng model ⇒ **không** đổi hệ đo.

⇒ 98 + 58 câu hoàn tất trong ~25 phút (thay vì kẹt vô hạn), và 3 câu
`multi_hop` bị "judge không trả về điểm" được **sinh lại + chấm lại** ngay
trong ngày.

### 7.5 Checkpoint trùng `qid` (D-157)

Đo được: checkpoint `relational` có **101 dòng** cho **98 câu** (3 `qid` bị
ghi 2 lần do `--resume` append) ⇒ mẫu số sai khi tính trung bình.

Xử lý: dọn checkpoint (bỏ 3 câu "judge không trả về điểm", dedupe theo `qid`)
⇒ **98 dòng / 98 câu**; 3 câu bị loại được **sinh lại + chấm lại** ⇒ 98/98 có
điểm. `scripts/phase24_summarize.py` nay **tự dedupe** khi đọc checkpoint.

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
5. **Mô phỏng ≠ thực tế.** Số liệu offline "29,93%" trên context P22 **khác**
   số liệu thật "34,76%" trên context P24 ⇒ phải đo lại **trên context thật**
   trước khi chốt ngưỡng.
6. **Điểm thô của 2 lần eval khác judge pool là không so sánh được.** Chỉ
   **paired re-judge** (cùng judge, cùng lệnh, thứ tự hoán vị) mới cho **hiệu
   ứng thật** của thay đổi ⇒ ở đây là **+0,0413** điểm trung bình 156 câu.
7. **Quota free tier tính theo tài khoản, không theo provider.** Một client đọc
   **một** key ⇒ hết quota tài khoản 1 là **mất toàn bộ** provider ⇒ cần xoay
   tài khoản (D-156).
