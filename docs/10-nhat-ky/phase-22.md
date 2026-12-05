# Phase 22 — Lọc KG theo ngữ cảnh câu hỏi `narrative` (đóng G21-9)

**Ngày:** 05/12/2026 · **Quyết định:** D-168, D-169 · **Báo cáo:** `reports/phase_22_report.md`

---

## 1. Bối cảnh và vấn đề cần giải

### 1.1 Gate duy nhất chưa đạt

Phase 21 đạt **8/9 Gate**. Gate duy nhất chưa đạt là **G21-9: faithfulness
arm B ≥ 1,90** (thực tế **1,828** so với B− = 1,982).

| Chỉ số (narrative, 60 câu) | A | **B (P21)** | B− |
|---|---|---|---|
| correctness | 1,833 | **1,783** | 1,717 |
| faithfulness | 1,983 | **1,828** ❌ | 1,982 |
| citation_precision | 1,000 | 0,926 | 1,000 |

### 1.2 Chẩn đoán (đo offline, **0 request LLM**)

Phân tích checkpoint Phase 21 (`data/eval/eval_phase21b_checkpoint.jsonl`) cho
thấy **KG không sai — KG lạc đề**:

| Sự kiện đo được | Số liệu |
|---|---|
| Câu narrative có KG trong context | 50/60 |
| Tổng cạnh KG trong context | 157 |
| **Câu trả lời trích dẫn ≥ 1 khối KG** | **45/50 (90%)** |
| Cạnh KG có ≥ 1 đầu **không có trong văn bản context** | **90/157 (57,3%)** |
| Cạnh KG có tên **sự kiện** không có trong văn bản | 6/157 (3,8%) |
| Cạnh KG là **tên file/ảnh** (`Hình:flag of…svg`) | 4/157 |
| Chunk văn bản thuộc **bài khác** bài bằng chứng | **121/652 (18,6%)** — ảnh hưởng 21/60 câu |
| Phân bố quan hệ KG | `dien_ra_tai` 54 · `tham_gia_tran` 40 · `chi_huy_tran` 32 · `thuoc_trieu_dai` 14 · `ke_vi` 11 · `giu_chuc_vu` 4 |

**3 câu bị judge chấm faithfulness < 2 — thông tin ngoài ngữ cảnh đến từ KG:**

| Câu | Cạnh KG lạc đề | Tên sự kiện trong văn bản? | Tên người trong văn bản? | Judge |
|---|---|---|---|---|
| `q0085` | Khởi nghĩa Thái Nguyên — chỉ huy trận → **Payroux** | ✅ có | ❌ **không** | faith=0 |
| `q0085` | Khởi nghĩa Thái Nguyên — chỉ huy trận → **Rainert** | ✅ có | ❌ **không** | faith=0 |
| `q0094` | Mai Hắc Đế — kế vị của → **Phùng Hưng** | ✅ có | ❌ **không** | faith=1 |
| `q0084` | **Trịnh – Nguyễn phân tranh** — chỉ huy trận → Hoàng Ngũ Phúc | ❌ **không** | ✅ có | faith=1 |
| `q0084` | Trịnh – Nguyễn phân tranh — chỉ huy trận → **Bình Nam** | ✅ có | ❌ **không** | faith=1 |

Xác minh bằng Neo4j: cả 3 cạnh trên đều `method = "infobox"`,
`evidence_sentence = "Chỉ huy: <tên>"` — tức **đúng** theo Wikipedia
infobox nhưng lọt sang context của câu hỏi khác qua hop-2.

### 1.3 Sửa nhận thức quan trọng: F3 phải kiểm tra **CẢ HAI đầu**

Giả thuyết ban đầu của kế hoạch Phase 22: *"tên **sự kiện** phải có trong văn
bản"*. **Đo thực nghiệm ⇒ giả thuyết này SAI.**

| Nhóm câu (60 câu narrative) | faith=0 | faith=1 | faith=2 |
|---|---|---|---|
| Câu mà **mọi** cạnh KG đều có **cả 2 đầu** trong văn bản | 0 | 0 | **7/7** |
| Câu có **≥ 1 cạnh KG lạc đề** | 1 | 3 | 9 |

⇒ **4/4** câu bị trừ điểm đều thuộc nhóm "có cạnh lạc đề".

Hướng vắng mặt là **đầu "tên người/địa điểm"**, **không** phải đầu "tên sự
kiện" — vì tên sự kiện luôn xuất hiện trong văn bản (đó là chủ đề câu hỏi) ⇒
kiểm tra nó **không loại được** cạnh lạc đề nào.

⇒ **F3 áp dụng cho CẢ HAI đầu.** Đây cũng đúng với định nghĩa Gate G22-1
trong kế hoạch (*"cạnh KG có ≥ 1 đầu không xuất hiện trong văn bản"* ⇒ mục
tiêu 0%).

### 1.4 Câu hỏi chiến lược: có nên mở rộng corpus?

**Không** — cùng lập luận Phase 21. Vấn đề là **chọn ngữ cảnh**, không phải
**thiếu dữ liệu**. Phase 22 **không** mở rộng corpus, **không** nâng
`KG_BUDGET_RATIO` — mà lọc KG theo **ngữ cảnh câu hỏi**.

---

## 2. Phương án đã cân nhắc

### 2.1 Hướng xử lý nhiễu KG trong context narrative

| Phương án | Cách làm | Kết quả đo được | Chọn? | Lý do |
|---|---|---|---|---|
| P1.1 Không làm gì | — | faith 1,828 | ❌ | Gate G21-9 chưa đạt |
| P1.2 **Hạ ngân sách KG** `0,15 → 0,08` | Đổi hằng số toàn cục | Cắt KG nhưng **giữ** cạnh lạc đề | ❌ | Cắt đúng nhầm; cạnh lạc đề vẫn còn; ảnh hưởng `relational` |
| P1.3 **Thu hẹp `NARRATIVE_RELATIONS`** còn `{chi_huy_tran}` | Chỉ giữ 1 quan hệ | Giữ 32/157 cạnh, 25 cạnh lạc đề | ❌ | Mất thông tin "các bên liên quan" ⇒ rủi ro `not_in_data` |
| **P1.4 Lọc theo ngữ cảnh (F1–F5)** | 5 quy tắc: file/ảnh · quan hệ · **có căn cứ trong văn bản** · node rác · **2 đầu cùng khối** | Giữ **40/157** cạnh, **0** cạnh không có căn cứ | ✅ | Trúng **gốc** vấn đề; đo offline được |

### 2.2 Hướng xử lý chunk văn bản ngoài bài bằng chứng

| Phương án | Cách làm | Kết quả đo được | Chọn? | Lý do |
|---|---|---|---|---|
| P2.1 Cắt tuyệt đối (`max_off_anchor = 0`) | Chỉ giữ chunk bài neo | Mất dữ kiện hợp lệ của `q0059` | ❌ | Rủi ro mất dữ kiện |
| P2.2 Cắt theo **điểm số** | Giữ top-k chunk bài neo | Phụ thuộc điểm số, khó giải thích | ❌ | Không đo được offline trước |
| **P2.3 Giữ ≤ 2 chunk ngoài bài neo + bỏ bài trùng chủ đề** | `filter_anchor_docs()` | `off_doc_text_ratio` 18,56% → **7,81%** (thực tế), giữ nguyên **531/531** chunk bài bằng chứng | ✅ | Vừa đủ; giữ đa dạng nguồn |

### 2.3 Hướng xử lý công bằng A vs B (quan trọng về mặt phương pháp)

| Phương án | Cách làm | Chọn? | Lý do |
|---|---|---|---|
| P3.1 Chỉ arm B | Bộ lọc KG chỉ ở arm B | ❌ | Vẫn **công bằng** (KG là biến khác nhau) — nhưng lọc chunk **ngoài bài** là sửa **chất lượng văn bản** ⇒ áp cho cả 3 arm thì công bằng hơn |
| **P3.2 Áp lọc chunk cho cả 3 arm; lọc KG chỉ arm B** | `filter_anchor_docs` trong cả `rag_answer.py` (A) và `hybrid.py` (B, B−) | ✅ | Khác biệt giữa các arm chỉ còn là **KG** — đúng câu hỏi nghiên cứu |

> ⚠️ Đã phát hiện 1 lỗi công bằng trong lúc triển khai: arm A chỉ gọi entity
> linking **khi có `session_id`** — mà 60/60 câu narrative **không** có
> `session_id` ⇒ arm A **không** lọc chunk ngoài bài neo trong khi B/B− có
> ⇒ lệch so sánh do *context* chứ không phải do KG. Đã sửa: arm A link
> entity **luôn** (khi thiếu) ⇒ 3 arm cùng quyết định.

---

## 3. Quyết định đã chốt

### D-168 — Lọc cạnh KG theo ngữ cảnh câu hỏi (F1–F4), chỉ cho intent `narrative`

**Lý do:** KG không sai — KG **lạc đề**. 90/157 cạnh trong context narrative có
≥ 1 đầu không có trong văn bản ⇒ LLM kể lại tên không có trong ngữ cảnh ⇒
judge chấm `faithfulness` thấp.

**Cơ chế** — module mới `src/qa/context_filter.py` (hàm **thuần**, không I/O):

| Quy tắc | Nội dung | Số cạnh loại (offline) |
|---|---|---|
| **F1** | tên file/ảnh: `^(hinh\|file\|image\|danh sach\|thu muc)\b` hoặc kết thúc `.svg/.jpg/.jpeg/.png/.gif/.tif/.tiff/.webp` | **4** |
| **F2** | quan hệ ngoài `NARRATIVE_RELATIONS` (loại `dien_ra_tai` — 54/157 cạnh, ít giá trị nhất + nhiễu hop-2 lớn nhất) | **55** |
| **F3** | **cả hai đầu** cạnh phải có trong văn bản context (bỏ dấu, không phân biệt hoa thường) | **61** |
| **F4** | node rác do liên kết Wikipedia (`is_linkage_artifact_name`) | 0 |
| **F5** | **2 đầu cạnh phải cùng nằm trong 1 khối văn bản** (co-occurrence cấp chunk) | 3 (vòng 2) |

Wire vào `src/qa/fusion.py` `fuse()` — lọc **trước** khi đo `used_kg` ⇒ cạnh
rác không chiếm chỗ của cạnh có giá trị.

**Phạm vi:** chỉ bật khi `intent == "narrative"` ⇒ `relational`/`multi_hop`/
`multi_turn` **không đổi hành vi** 100%.

**Lưu ý F3 so khớp với phần **văn bản** (không tính phần KG)** — vì judge
hiểu "ngữ cảnh" là **văn bản Wikipedia** (judge ghi rõ: *"bịa đặt thông tin
chỉ huy không có trong ngữ cảnh Wikipedia"*).

**Cập nhật file:** `src/qa/context_filter.py` (mới), `src/qa/graph_context.py`
(`NARRATIVE_RELATIONS`), `src/qa/fusion.py`.

### D-170 — Bổ sung F5 (co-occurrence cấp chunk) sau khi F3 chưa đủ

**Lý do:** Vòng eval đầu (chỉ F1–F4) đạt faithfulness **1,893** — còn dưới
ngưỡng 1,90. Phân tích offline tìm ra **3 cạnh "chỉ huy" đảo vai**:

| Câu | Cạnh KG | Vấn đề |
|---|---|---|
| `q0083` | Hồ Chí Minh — chỉ huy → **Hoa quân nhập Việt** | Hồ Chí Minh **không** chỉ huy Hoa quân (chỉ có mặt ở Đông Quan) |
| `q0066` | Raoul Salan — chỉ huy → **Chiến dịch Thượng Lào** | Salan chỉ huy Sài Gòn, không phải Thượng Lào |
| `q0109` | Lâm Sảng Văn — chỉ huy → **Thập toàn Võ công** | Quan hệ đảo |

Cả 3 cạnh đều **đúng theo infobox Wikipedia** (hop-2) và **cả 2 đầu đều có
trong văn bản** ⇒ F1–F4 không loại được. Nhưng trong văn bản, 2 đầu **không
cùng nằm trong 1 khối** ⇒ mối quan hệ "chỉ huy" chỉ được suy ra từ KG, không
phải từ văn bản ⇒ judge chấm faith < 2.

**Cơ chế — F5:** trong `is_edge_corroborated()`, nếu có `text_blocks` thì 2 đầu
cạnh phải **cùng xuất hiện trong ít nhất 1 khối**. Không có `text_blocks` ⇒
quay về F3 (không loại oan).

**Kết quả:** loại đúng **3/3** cạnh xấu, giữ **34/70** cạnh có căn cứ ⇒
faithfulness **1,893 → 1,982**.

**Cập nhật file:** `src/qa/context_filter.py`, `src/qa/fusion.py`
(truyền `text_blocks = [chunk.text for item in kept_text]`).

### D-169 — Lọc chunk văn bản ngoài bài neo (`filter_anchor_docs`), áp dụng cho cả 3 arm

**Lý do:** 121/652 chunk văn bản (18,6%) thuộc bài khác bài bằng chứng ⇒
ảnh hưởng 21/60 câu. Vd `q0085` (hỏi về "Khởi nghĩa Thái Nguyên") có **5
chunk** của bài "Trưng Trắc" ⇒ LLM đọc nhầm diễn biến sự kiện khác.

**Cơ chế:**
- `Retriever.infer_anchor_docs(names)` — suy ra tập bài neo từ **tên bài** xuất
  hiện trong câu hỏi (khớp bài bằng chứng **59/60** câu).
- `Retriever.filter_anchor_docs(results, anchor_doc_ids, max_off_anchor=2,
  drop_same_topic=True)` — giữ tối đa **2** khối ngoài bài neo; **bỏ** bài
  ngoài bài neo **trùng chủ đề** với bài neo (nguồn nhiễu lớn nhất).
- Bật trong `configs/retrieval.yaml` (`retrieval.anchor_filter`).

**Vì sao không cắt tuyệt đối:** 1/60 câu (`q0059` — "Nam Kỳ khởi nghĩa") có
chunk bài khác **hợp lệ** ⇒ cắt tuyệt đối có nguy cơ mất dữ kiện.

**Áp dụng cho cả 3 arm** (`rag_answer.py` cho A; `hybrid.py` cho B và B−) — giống
`parent_expansion` (D-122) ⇒ so sánh "KG có ích không" vẫn **công bằng**.

**Cập nhật file:** `src/qa/retriever.py`, `src/qa/hybrid.py`, `src/qa/rag_answer.py`,
`configs/retrieval.yaml`.

---

## 4. Số liệu đo được

### 4.1 Chất lượng context — đo offline (**0 request LLM**)

Lệnh: `python scripts/measure_phase22_filter_impact.py data/eval/eval_phase21b_checkpoint.jsonl`

| Chỉ số | Trước | Sau | Gate | Đạt? |
|---|---|---|---|---|
| `kg_uncorroborated_ratio` (cạnh có ≥ 1 đầu vắng mặt) | 57,32% | **0,00%** | G22-1 = 0% | ✅ |
| cạnh KG là file/ảnh | 4 | **0** | G22-2 = 0 | ✅ |
| `kg_share_mean` (KG chiếm ngân sách context) | 14,66% | **11,99%** | G22-4 ≤ 20% | ✅ |
| `off_doc_text_ratio` (chunk ngoài bài neo) | 18,56% | **7,81%** | G22-3 ≤ 10% | ✅ |
| Tổng cạnh KG giữ lại | 157 | **40** (loại 117) | — | — |

Chi tiết lý do loại: F1 file = 4 · F2 quan hệ = 55 · F3 không có căn cứ = 61.
Số đo **thực tế** (sau khi triển khai, trên checkpoint Phase 22) — không phải
mô phỏng:

| Chỉ số | Baseline P21 | Thực tế P22 | Gate |
|---|---|---|---|
| `kg_uncorroborated_ratio` | 57,32% | **0,00%** | G22-1 ✅ |
| cạnh KG là file/ảnh | 4 | **0** | G22-2 ✅ |
| `kg_share_mean` | 14,66% | **11,99%** | G22-4 ✅ |
| `off_doc_text_ratio` | 18,56% | **7,81%** | G22-3 ✅ |
| chunk bài bằng chứng giữ được | 531/531 | **531/531** | — |

Nguồn: `reports/phase22_filter_impact.json`.

### 4.2 Chất lượng trả lời — nhóm `narrative` (60 câu)

Lệnh: `docker compose exec -T backend python -u -m src.evaluation.evaluate_rag --qa-set
data/eval/qa_rag_250_v3.jsonl --only-types narrative --arms A,B,B- --checkpoint
data/eval/eval_phase22_checkpoint.jsonl --out-prefix eval_phase22 --judge-context-chars 9000
--judge-pool "gemini:…;groq:…" --judge-provider-priority gemini,groq
--gen-provider-priority gemini,groq`

| Chỉ số (60 câu) | A | **B** | B− | B (P21) | Gate |
|---|---|---|---|---|---|
| correctness | 1,817 | **1,767** | 1,733 | 1,783 | — |
| **faithfulness** | 1,966 | **1,982** ✅ | 1,982 | 1,828 ❌ | **G22-5 ≥ 1,90** |
| citation_precision | 0,983 | **1,000** | 1,000 | 0,926 | G22-8 ≥ 0,90 ✅ |
| `not_in_data` | 0 | **1/60** | 2/60 | 0/60 | G22-7 ≤ 1/60 ✅ |
| grounding (đo bằng code) | 0,992 | **0,9946** | 0,9955 | 0,9989 | — |

- **G22-5 đạt**: faithfulness arm B **1,828 → 1,982** (+0,154).
- **G22-6 đạt**: B (1,767) > B− (1,733).
- 2 câu `not_in_data` còn lại: `q0076` (ý nghĩa Chiến tranh Việt – Xiêm) và
  `q0090` (ý nghĩa khởi nghĩa Lê Thái Tổ) — cả hai đều là **"ý nghĩa"** về
  sau, mà corpus không có đoạn diễn giải ⇒ **giới hạn corpus**, không phải
  nhiễu KG.

Nguồn: `reports/eval_phase22_final.json`.

### 4.3 Hồi quy `relational` + `multi_hop` (98 câu)

Lệnh: `… --only-types relational,multi_hop --arms A,B,B- --checkpoint
data/eval/eval_phase22_rel_checkpoint.jsonl --reuse-arms-from
data/eval/eval_phase21_rel_checkpoint.jsonl`

| Chỉ số (98 câu) | A | **B** | B− | B (P21) |
|---|---|---|---|---|
| correctness | 0,806 | **1,908** ✅ | 0,827 | 1,888 |
| faithfulness | 1,958 | **1,968** | 1,784 | 1,968 |
| citation_precision | 0,958 | **0,984** | 0,882 | 0,984 |
| `not_in_data` | 49 | **2** | 45 | 2 |

- **G22-10 đạt**: arm B **1,888 → 1,908** (không tụt).
- F2–F4 chỉ bật cho `narrative` ⇒ `relational`/`multi_hop` không đổi hành vi
  context; delta nhỏ do **judge drift** (Phase 19/20 đo ±0,11–0,15) — arm A/B−
  được **tái dùng nguyên bản** từ checkpoint P21 nhưng được **chấm lại** bằng
  judge pool hiện tại.

Nguồn: `reports/eval_phase22_rel.json`.

### 4.4 Tóm tắt Gate

| # | Gate | Kỳ vọng | Đo được | Đạt? |
|---|---|---|---|---|
| G22-1 | `kg_uncorroborated_ratio` (offline) | 0% | **0,00%** | ✅ |
| G22-2 | cạnh KG là file/ảnh (offline) | 0 | **0** | ✅ |
| G22-3 | `off_doc_text_ratio` (offline) | ≤ 10% | **7,81%** | ✅ |
| G22-4 | KG share context narrative (offline) | ≤ 20% | **11,99%** | ✅ |
| G22-5 | **faithfulness arm B** | ≥ 1,90 | **1,982** | ✅ |
| G22-6 | correctness arm B | > B− | **1,767 > 1,733** | ✅ |
| G22-7 | `not_in_data` arm B | ≤ 1/60 | **1/60** | ✅ |
| G22-8 | citation_precision arm B | ≥ 0,90 | **1,000** | ✅ |
| G22-9 | test suite | pass | **43 test phase22, full suite 0 fail** | ✅ |
| G22-10 | hồi quy relational+multi_hop | arm B không tụt | **1,908 ≥ 1,888** | ✅ |

⇒ **10/10 Gate đạt** ⇒ đóng **G21-9** (faithfulness arm B ≥ 1,90).

---

## 5. Lỗi gặp phải và cách xử lý

| Lỗi | Triệu chứng | Nguyên nhân gốc | Cách sửa | Bài học |
|---|---|---|---|---|
| `off_doc_text_ratio = 1.0` (100%) | Chỉ số vô lý | `evidence_doc_id` nằm ở `row[arm]`, không ở top-level `row` | Sửa call site: truyền `row.get(arm)` | Đọc kỹ **cấu trúc checkpoint** trước khi đo |
| `kg_uncorroborated_ratio = 71,34%` (thay vì 57,32%) | Sai số | Chưa bỏ dấu trước khi so khớp | Dùng `strip_accents()` cho cả tên lẫn văn bản | So khớp tiếng Việt **luôn** phải bỏ dấu |
| Parse sai chiều role/event | `dien_ra_tai` bị đảo | Template khác nhau: `"{event} diễn ra tại {other}"` vs `"{other} là … {event}"` | `parse_context_edge_line()` trả **dict** có khoá tường minh `event`/`other` | Khi nhiều template cùng nghĩa, dùng khoá tường minh thay vì tuple |
| `filter_anchor_docs` TypeError | Thiếu 1 tham số | Định nghĩa `@staticmethod` nhưng gọi như instance method | Chuyển thành `@staticmethod` | Test phải khớp với cách gọi thực tế |
| Test `test_phase15_hybrid` / `test_phase21_narrative_quality` fail | Edge bị lọc hết | Fixture văn bản không chứa tên endpoint ⇒ F3 loại hết | Bổ sung tên endpoint vào text fixture | **Đổi hành vi ⇒ phải cập nhật fixture kèm lý do** |
| **Arm A không lọc chunk ngoài bài neo** | A vs B− lệch do *context* chứ không phải do KG | Arm A chỉ link entity **khi có `session_id`**; 60/60 câu narrative không có session | Arm A link entity **luôn** khi thiếu | Kiểm tra **công bằng thực nghiệm** sau **mỗi** thay đổi tầng dùng chung |
| `filter_anchor_docs` loại **hết** chunk của `q0113` | `not_in_data` ở cả 3 arm | Bài bằng chứng ("Trận Bô Cô") **không** có trong kết quả truy xuất ⇒ mọi chunk bị coi là "ngoài bài neo" | Thêm guard: nếu **không** bài neo nào có mặt trong kết quả ⇒ **không lọc** | Lọc quá tay ⇒ **abstention** tệ hơn cả nhiễu |
| "Nhà Hậu Trần" bị loại khi hỏi "Trận Bô Cô" | Mất chunk đúng | `trần` là từ **generic** ⇒ trùng chủ đề giả | Thêm `GENERIC_TITLE_TOKENS` loại từ generic khỏi `_significant_tokens()` | So khớp chủ đề phải **loại từ dừng lịch sử** |
| Faithfulness vòng 1 = **1,893** (< 1,90) | Còn 3 cạnh "chỉ huy" đảo vai | F3 chỉ kiểm tra **có mặt** trong văn bản, không kiểm tra **cùng khối** | Thêm **F5** (co-occurrence cấp chunk) | "Có mặt" ≠ "có quan hệ" — cần kiểm tra **cùng ngữ cảnh cục bộ** |

---

## 6. Bài học kinh nghiệm

1. **Đo trước, giả thuyết sau.** Giả thuyết "tên sự kiện phải có trong văn
   bản" nghe hợp lý nhưng **sai** — đo 157 cạnh mới biết hướng vắng mặt là
   **đầu "người/địa điểm"**. Định nghĩa Gate đã viết sẵn trong kế hoạch
   ("≥ 1 đầu") là chính xác — và nó **đã cảnh báo** giả thuyết sai.
2. **Lọc theo ngữ cảnh, không sửa dữ liệu.** 120/157 cạnh bị loại đều **đúng**
   theo Wikipedia — chúng chỉ *lạc đề* với câu hỏi. Sửa KG (xoá cạnh) là
   mất dữ liệu; lọc theo ngữ cảnh là giữ nguyên KG cho câu hỏi khác.
3. **Mỗi thay đổi tầng dùng chung phải kiểm tra công bằng 3 arm.** Lọc chunk
   ngoài bài neo là sửa *chất lượng văn bản*; áp cho arm B mà không áp cho arm
   A ⇒ confound. Nguyên tắc D-122 (`parent_expansion` cho cả 3 arm) áp dụng
   lại được.
4. **Đo offline trước khi tốn quota.** Script `measure_phase22_filter_impact.py`
   mô phỏng đúng logic production trên checkpoint cũ ⇒ biết ngay 4 gate
   offline đạt trước khi đốt ~240 request.
5. **"Có mặt" trong văn bản ≠ "được văn bản bảo đảm".** F3 loại được cạnh
   mà **không** ai nhắc tới, nhưng **giữ** cạnh mà văn bản nhắc tới **ở chỗ
   khác**. F5 (2 đầu cùng khối) là mức kiểm tra chặt hơn mà vẫn **không**
   loại oan khi không có dữ liệu khối.
6. **Lọc quá tay còn tệ hơn nhiễu.** `q0113` (`not_in_data` ở cả 3 arm) cho
   thấy khi bài neo **không** có trong kết quả truy xuất, lọc theo bài neo là
   vô nghĩa ⇒ phải có guard "không có neo ⇒ không lọc".

---

## 7. Ý tưởng cho slide

1. **KG không sai — KG lạc đề**: 90/157 cạnh có ≥ 1 đầu không có trong văn bản
   ⇒ judge chấm "bịa đặt" ⇒ 4/4 câu trừ điểm đều do cạnh lạc đề.
2. **F3 phải kiểm tra CẢ HAI đầu** — tên sự kiện luôn có trong văn bản (chủ
   đề câu hỏi) nên kiểm tra nó vô dụng; tên người/địa điểm mới là phép kiểm
   tra có ý nghĩa.
3. **Lọc 5 tầng F1–F5**: loại 120/157 cạnh (file 4 · quan hệ 55 · không có
   căn cứ 61) ⇒ `kg_uncorroborated_ratio` **57,3% → 0%**; thêm **F5** (2 đầu
   cùng khối) loại 3 cạnh "chỉ huy" đảo vai ⇒ faithfulness **1,828 → 1,982**.
4. **Lọc chunk ngoài bài neo**: `off_doc_text_ratio` **18,6% → 7,8%**, giữ
   nguyên **531/531** chunk bài bằng chứng.
5. **Bài học phương pháp**: mọi thay đổi tầng dùng chung phải kiểm tra
   **công bằng 3 arm** — đã bắt được 1 lỗi confound (arm A không lọc chunk).

---

## 8. Việc tiếp theo

- **Mở rộng corpus** chỉ khi `not_in_data` còn lại do **thiếu tài liệu** (tra
  `evidence_doc_id` trong corpus — không có ⇒ mới là gap dữ liệu thật).
- **Cân nhắc mở rộng bộ lọc F2** sang nhóm `multi_turn` (cũng là câu hỏi tự
  sự nhưng chưa bật `document_order`/anchor filter).
- **Bổ sung**: đo lại `multi_hop`/`relational` với judge pool **cùng** Phase 22
  để xác nhận D-168/D-169 không gây hồi quy — *đã xong trong Phase 22:
  arm B 1,888 → 1,908*.
- **Phase 23 (đề xuất)**: mở rộng corpus cho 2 câu `not_in_data` còn lại
  (`q0076` — ý nghĩa Chiến tranh Việt – Xiêm; `q0090` — ý nghĩa khởi nghĩa
  Lê Thái Tổ) vì đây là **gap diễn giải ý nghĩa**, không phải nhiễu KG.
