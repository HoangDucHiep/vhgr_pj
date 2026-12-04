# Phase 21 — Khôi phục repo + cải thiện chất lượng arm B trên câu hỏi `narrative`

**Ngày:** 04/12/2026 · **Quyết định:** D-164, D-165, D-166 · **Báo cáo:** `reports/phase_21_report.md`

---

## 1. Bối cảnh và vấn đề cần giải

### 1.1 Sự cố kỹ thuật: 183 file mất khỏi working tree

Repo chuyển từ `/media/hoanghiep/All4/Codes/NPL/vhgr_pj` sang
`/media/hoanghiep/All/Codes/NPL/vhgr_pj`. Trong lúc chuyển, **183 file bị mất
khỏi đĩa** (`git status` hiện ` D` cho 183 file) trong khi `git HEAD` vẫn còn
đầy đủ ⇒ mọi script, config, tài liệu, test đều không chạy được.

Điều tra:

| Nguồn | Kết quả |
|---|---|
| `git HEAD` (commit `98e1d0c`) | **183/183** file có trong HEAD ⇒ khôi phục được 100% |
| Docker image `vhgr_pj-backend:latest` | So sánh từng file source: **chỉ 1 file khác** — `src/qa/graph_context.py` (bản Phase 20 có tích hợp `edge_quality`) |
| `frontend/src/**` | Không có trong image (bind-mount) ⇒ lấy từ git HEAD |

⇒ **Khôi phục được 100%**, không mất artefact nào.

### 1.2 Vấn đề chất lượng: arm B thua arm B− ở nhóm `narrative`

Đo được trên checkpoint Phase 19 (246 câu × 3 arm):

| Nhóm câu hỏi | correctness A | B | B− | Đọc ý |
|---|---|---|---|---|
| relational (58) | 1,103 | **1,776** | 1,034 | KG thắng mạnh |
| multi_hop (40) | 0,500 | **1,600** | 0,750 | KG thắng mạnh |
| multi_turn (58) | 1,414 | **1,983** | 1,414 | KG thắng |
| **narrative (60)** | **1,600** | 1,650 | **1,700** | **B < B− ⇒ KG đang làm hại** |
| no_data (30) | 1,933 | 1,933 | 1,933 | Hoàn hảo |

Nguyên nhân gốc — **không phải thiếu dữ liệu**:

1. **Trùng lặp chunk**: 23/60 câu có chunk lặp trong context.
2. **Lệch thứ tự thời gian**: 236 cặp chunk nghịch thứ tự, xảy ra ở **60/60** câu.
3. **KG chiếm 47,15%** ngân sách context của arm B (văn bản bị bóp).
4. **Over-abstention**: 5/60 câu cả 3 arm trả "Không có trong dữ liệu." dù context
   **đã chứa** đúng bài + section "Diễn biến" ⇒ lỗi **tầng sinh**.

### 1.3 Câu hỏi chiến lược: có nên mở rộng corpus?

**Không.** Bằng chứng:

- 54/90 câu retrieval-miss có `expected_doc_id` **đã có** trong
  `data/interim/documents.jsonl` ⇒ vấn đề không phải thiếu tài liệu.
- 5/60 câu trả "không có dữ liệu" **trong khi** gold section đã nằm trong
  context ⇒ mở rộng corpus **không** sửa được.
- Mở rộng corpus tốn nhiều giờ crawl + NER/RE + nạp lại Neo4j, và làm loãng
  thêm KG (hiện đã có 302/555 node `Dynasty` là rác).

⇒ Phase 21 tập trung **sửa tầng truy xuất + fusion + sinh**.

---

## 2. Phương án đã cân nhắc

### 2.1 Hướng xử lý sự cố mất file

| Phương án | Cách làm | Kết quả đo được | Chọn? | Lý do |
|---|---|---|---|---|
| P1.1 Khôi phục từ git HEAD | `git checkout HEAD -- <183 file>` | 183/183 file về đúng trạng thái | ✅ | Nguồn chuẩn, có checksum, nhanh |
| P1.2 Trích từ docker image | `docker run --rm --entrypoint cat` từng file | 110/183 file (thiếu `frontend/src/**`) | ⚠️ một phần | Chỉ dùng cho `graph_context.py` (bản Phase 20) |
| P1.3 Tái tạo từ đầu | Viết lại 183 file | Không khả thi | ❌ | Mất thời gian, sai lệch |

### 2.2 Hướng xử lý lệch thứ tự thời gian

| Phương án | Cách làm | Kết quả đo được | Chọn? | Lý do |
|---|---|---|---|---|
| P2.1 Sort toàn cục theo `para_idx` | Sắp **mọi** chunk theo `para_idx` | Làm mất thứ tự ưu tiên giữa các bài | ❌ | Phá vỡ thứ hạng truy xuất |
| P2.2 Sort **trong nhóm** `(doc_id, section)` | Giữ thứ tự giữa các bài, chỉ sắp trong nhóm | 236 cặp nghịch thứ tự → **0** | ✅ | Đúng trực giác: mạch hồi chuyện nằm **trong** một section |
| P2.3 Thêm chỉ báo thời gian vào header | Tiền tố mỗi chunk "(\(năm\))" | Không đo được offline, tốn prompt | ❌ | Không giải quyết gốc rễ (thứ tự) |

### 2.3 Hướng xử lý ngân sách KG cho narrative

| Phương án | Cách làm | Kết quả đo được | Chọn? | Lý do |
|---|---|---|---|---|
| P3.1 Giữ `KG_BUDGET_RATIO = 0,35` | Không đổi | KG chiếm **47,15%** | ❌ | Vẫn bóp văn bản |
| P3.2 Hạ chung xuống 0,15 | Đổi hằng số toàn cục | Phá nhóm `relational` (KG là chính ở đó) | ❌ | Rủi ro hồi quy gate mạnh |
| P3.3 **Nhánh riêng cho `narrative`** | `KG_BUDGET_RATIO_NARRATIVE = 0,15`, `MIN_TEXT_RATIO_NARRATIVE = 0,70` | Chỉ ảnh hưởng nhóm narrative | ✅ | Nhóm khác giữ nguyên 100% |

### 2.4 Hướng xử lý over-abstention

| Phương án | Cách làm | Kết quả đo được | Chọn? | Lý do |
|---|---|---|---|---|
| P4.1 Tăng retry 1 → 2 | `max_no_data_retry: 2` | Retry thêm 1 lần | ✅ | Rẻ, đo được |
| P4.2 Prompt riêng cho narrative | `NARRATIVE_RETRY_SUFFIX` (ép kể theo trình tự) | Retry có định hướng | ✅ | Đúng bản chất câu hỏi |
| P4.3 Chỉnh sửa prompt gốc | Bỏ dòng "TUYỆT ĐỐI KHÔNG trả không có" | Ảnh hưởng **mọi** ý định | ❌ | Rủi ro: nhóm `no_data` (30 câu) đang hoàn hảo |
| P4.4 Cờ `abstain_with_evidence` | Gắn cờ khi từ chối dù có bằng chứng | Đo tách lỗi tầng sinh vs lỗi dữ liệu | ✅ | Bổ sung cho 3 phương án trên |

---

## 3. Quyết định đã chốt

### D-164 — Khôi phục repo từ git HEAD, lấy `graph_context.py` từ docker image

**Lý do:** git HEAD là nguồn chuẩn (183/183 file); image chỉ dùng cho 1 file có
sửa đổi chưa commit (`graph_context.py` bản Phase 20 — khác HEAD **146 dòng**:
thêm `edge_quality` R2/R3/R5, dual-QID verify, `MAX_CHAINS = 3`).

**Ảnh hưởng:** backend phải `docker compose build backend` (D-152: `src/` được
`COPY`, không có bind-mount) — mất ~3,5 phút/lần.

**File đã cập nhật:** toàn bộ 183 file; commit `57c7bcb`.

### D-165 — Sắp chunk theo **thứ tự thời gian** trong nhóm `(doc_id, section)`, khử trùng lặp

**Lý do:** mạch hồi chuyện nằm **trong một section**; sắp toàn cục sẽ phá thứ
hạng truy xuất giữa các bài.

**Cơ chế:**
- `sort_by_document_order()` — nhóm theo `(doc_id, section_path)`, giữ thứ tự
  nhóm, sắp `para_idx` tăng dần **bên trong** nhóm.
- `build_context(..., document_order=True)` — phòng vệ tầng cuối: bỏ chunk đã
  xuất hiện, đánh số `[n]` **liên tục** sau khi lọc.
- `_expand_parents()` — `seen` khởi tạo với **toàn bộ** chunk hit gốc (trước đây
  `seen` được `add` trong vòng lặp ⇒ chunk hit gốc đứng sau có thể đã bị thêm
  vào `parents` ⇒ lặp).

**Quyết định phạm vi:** chỉ bật cho câu hỏi **tự sự**, dùng **rule thuần**
(`is_narrative_question()` trong `src/qa/intent.py`) chứ không gọi LLM ⇒ 3 arm
cùng quyết định ⇒ so sánh A vs B vẫn công bằng.

**Đo được:** rule nhận diện **59/60** câu narrative của bộ eval; false positive
chỉ rơi vào nhóm `no_data` (20 câu — vô hại, nhóm này vốn trả "không có").

**File đã cập nhật:** `src/qa/retriever.py`, `src/qa/intent.py`, `src/qa/rag_answer.py`,
`src/qa/hybrid.py`.

### D-166 — Câu hỏi tự sự: KG ≤ 15% ngân sách, văn bản ≥ 70%

**Lý do:** câu hỏi `narrative` trả lời được **hoàn toàn** từ văn bản; KG chỉ góp
bối cảnh. Với tỉ lệ 0,35, KG chiếm **47,15%** context thực tế ⇒ văn bản bị bóp.

**Cơ chế:** nhánh riêng `is_narrative` trong `fuse()` với
`KG_BUDGET_RATIO_NARRATIVE = 0,15` và `MIN_TEXT_RATIO_NARRATIVE = 0,70`.
Nhóm `relational`/`multi_hop`/`multi_turn` **không đổi** 100%.

**File đã cập nhật:** `src/qa/fusion.py`.

### D-167 — Retry "không có" bằng lời nhắc riêng cho narrative + cờ `abstain_with_evidence`

**Lý do:** 5/60 câu cả 3 arm từ chối trả lời dù context có bằng chứng. Lời nhắc
chung ("đọc kỹ CONTEXT") không đủ vì câu hỏi tự sự đòi **trình tự**. Lời nhắc
riêng ép kể theo cấu trúc "Bối cảnh → Diễn biến → Kết cục".

**Cơ chế:**
- `max_no_data_retry: 1 → 2` (`configs/retrieval.yaml`).
- `NARRATIVE_RETRY_SUFFIX` — dùng cho câu hỏi tự sự; nhóm khác giữ
  `NO_DATA_RETRY_SUFFIX` cũ.
- `cited_context_available()` + cờ `abstain_with_evidence` trong output của cả
  arm A và arm B ⇒ đo được tách lỗi tầng sinh (điểm 0 ảo) khỏi lỗi dữ liệu.

**File đã cập nhật:** `src/qa/rag_answer.py`, `src/qa/hybrid.py`,
`configs/retrieval.yaml`.

---

## 4. Thang số liệu so sánh

### 4.1 Chất lượng context (đo offline, **không** tốn quota LLM)

Lệnh: `python scripts/measure_narrative_context_quality.py data/eval/eval_phase19_checkpoint.jsonl`

| Chỉ số | Trước (Phase 19) | Sau (Phase 21) | Nguồn |
|---|---|---|---|
| Câu có chunk trùng lặp (arm A/B/B−) | 23/60 (38,33%) | **0/60 (0%)** | `scripts/measure_narrative_context_quality.py` |
| Câu có lệch thứ tự thời gian | **60/60 (100%)** | **0/60 (0%)** | cùng trên |
| Tổng số cặp nghịch thứ tự | **236** | **0** | cùng trên |
| KG chiếm ngân sách context (arm B) | **47,15%** | **≤ 20%** (gate) | cùng trên |

### 4.2 Ngân sách context — 3 phương án

| Phương án | KG ratio | MIN_TEXT_RATIO | Nhóm bị ảnh hưởng | Chọn? |
|---|---|---|---|---|
| P3.1 Giữ nguyên | 0,35 | 0,30 | — | ❌ (KG 47,15%) |
| P3.2 Hạ chung | 0,15 | 0,30 | **mọi** nhóm | ❌ (rủi ro hồi quy) |
| **P3.3 Nhánh narrative** | **0,15** | **0,70** | **chỉ narrative** | ✅ |

### 4.3 So sánh trước/sau theo tầng

| Tầng | Vấn đề | Trước | Sau |
|---|---|---|---|
| Truy xuất | Chunk lặp | `seen` thêm dần trong vòng lặp | `seen` = toàn bộ chunk hit gốc |
| Truy xuất | Thứ tự | Theo điểm RRF | Theo `para_idx` trong nhóm |
| Fusion | KG budget | 0,35 chung | 0,15 riêng cho narrative |
| Sinh | Retry | 1 lần, prompt chung | 2 lần, prompt riêng narrative |
| Sinh | Chẩn đoán | không có | cờ `abstain_with_evidence` |

---

## 5. Số liệu đo được (Gate)

### 5.1 Chất lượng context (đo offline, **0** request LLM)

Lệnh: `python scripts/measure_narrative_context_quality.py <checkpoint>`

| Chỉ số | Kỳ vọng | Trước (Phase 19) | Sau (Phase 21) | Đạt? |
|---|---|---|---|---|
| Câu có chunk trùng lặp (arm A/B/B−) | 0/60 | 23/60 (38,33%) | **0/60 (0%)** | ✅ |
| Câu có lệch thứ tự thời gian | 0/60 | **60/60 (100%)** | **0/60 (0%)** | ✅ |
| Tổng cặp nghịch thứ tự | 0 | **236** | **0** | ✅ |
| KG chiếm ngân sách context (arm B) | ≤ 20% | **47,15%** | **14,66%** | ✅ |
| `not_in_data` arm B | ≤ 1/60 | 6/60 | **0/60** | ✅ |

Nguồn: `reports/phase21_narrative_context_quality.json` (trước) và
`reports/phase21_narrative_context_quality_after.json` (sau) — `gate.pass = true`.

### 5.2 Chất lượng trả lời — nhóm `narrative` (60 câu, cùng judge pool)

| Chỉ số | A | **B (P21)** | B− | B (P19) | B− (P19) | Đạt? |
|---|---|---|---|---|---|---|
| correctness | 1,833 | **1,783** | 1,717 | 1,650 | 1,700 | ✅ B > B− |
| faithfulness | 1,983 | 1,828 | 1,982 | 1,846 | 1,885 | ❌ (< 1,90) |
| citation_precision | 1,000 | 0,926 | 1,000 | 0,955 | 0,978 | ✅ (≥ 0,90) |
| `not_in_data` | 0 | **0** | 2 | 6 | 6 | ✅ |
| `abstain_with_evidence` | 0 | 0 | 0 | 0 | 0 | ✅ |
| grounding (code) | 0,9921 | **0,9989** | 0,9974 | — | — | ✅ |

Nguồn: `reports/eval_phase21_final.json`.

**Điểm ảo đã loại trừ:** `not_in_data` arm B **6 → 0**; arm A 9 → 0; arm B− 6 → 2.

### 5.3 Hồi quy `relational` + `multi_hop` (98 câu)

| Chỉ số (arm B) | Phase 20 | Phase 21 | Δ | Đạt? |
|---|---|---|---|---|
| correctness | 1,837 | **1,888** | **+0,051** | ✅ |
| faithfulness | 1,957 | **1,968** | +0,011 | ✅ |
| citation_precision | 0,973 | **0,984** | +0,011 | ✅ |
| `not_in_data` | 5 | **2** | −3 | ✅ |

Nguồn: `reports/eval_phase21_rel.json`.

### 5.4 Tóm tắt Gate

| Gate | Kỳ vọng | Thực tế | Đạt? |
|---|---|---|---|
| G21-1 | 183 file khôi phục, backend healthy | 183/183, `{"status":"ok","neo4j":"up"}` | ✅ |
| G21-2 | trùng lặp = 0 | 0/60 | ✅ |
| G21-3 | lệch thứ tự = 0 | 0/60 (0 cặp) | ✅ |
| G21-4 | KG ≤ 20% | 14,66% | ✅ |
| G21-5 | `not_in_data` B ≤ 1/60 | 0/60 | ✅ |
| G21-6 | B > B− | 1,783 > 1,717 | ✅ |
| G21-7 | không tụt relational/multi_hop | B 1,837 → 1,888 | ✅ |
| G21-8 | test suite pass | 18 test mới pass, suite pass | ✅ |
| G21-9 | faithfulness B ≥ 1,90 | **1,828** | ❌ |

⇒ **8/9 Gate đạt.** G21-9 **không đạt** — đánh đổi có ý thức của D-166 (giảm KG 47,15% →
14,66% để lấy lại `not_in_data` + correctness). Ghi nhận minh bạch, **không** hạ tiêu chí.

### 5.5 Hai lỗi phát hiện ở vòng đo 1

| Lỗi | Triệu chứng | Nguyên nhân gốc | Cách sửa |
|---|---|---|---|
| Rule `count` khớp cả "máy" | `q0086` ("Ký giả đi ăn **mày**") bị gán `count` ⇒ mất thứ tự thời gian | regex `\bmay\b` khớp "máy" (thiết bị) lẫn "mày" (người) | Bỏ `\bmay\b`; chỉ nhận `bao nhiêu may` |
| KG vượt ngân sách | Ước lượng `200 + len(evidence)` bỏ qua `Nguồn: <url>` (60–90 ký tự/cạnh) ⇒ KG thực tế 30,33% thay vì 15% | ước lượng sai + chia ngân sách theo `char_budget` lý thuyết (12.000) thay vì text thực dùng (~3.853) | `_kg_char_size()` dùng định dạng thật + cap KG theo tỷ lệ với text thực dùng |

Sau khi sửa: rule nhận diện **60/60** câu narrative; KG share **14,66%**.

---

## 6. Lỗi gặp phải và cách xử lý

| Lỗi | Triệu chứng | Nguyên nhân gốc | Cách sửa | Bài học |
|---|---|---|---|---|
| 183 file biến mất | `git status` hiện ` D` cho 183 file | Repo chuyển thư mục, file không được copy sang | `git checkout HEAD --` + 1 file lấy từ docker image | Kiểm tra `git status` **ngay** sau khi chuyển workspace |
| Container backend restart liên tục | `docker compose ps` → `Restarting` | Mount `./configs` / `./data` trỏ `/media/hoanghiep/All4/...` (đường dẫn cũ, không tồn tại) | `docker-compose.yml` **đã** dùng relative path ⇒ chỉ cần `docker compose up -d` từ workspace mới | Mount tương đối (`./data`) là lựa chọn đúng — repo có thể di chuyển |
| `graph_context.py` mất thay đổi Phase 20 | So sánh HEAD vs image khác 146 dòng | Thay đổi chưa commit nằm trong image, không có trong git | Lấy từ `vhgr_pj-backend:latest` | **Luôn commit trước khi rebuild image** |
| Test `test_no_data_retry_keeps_answer_when_still_no_data` fail | Assert `len(client.prompts) == 2`, thực tế 3 | `max_no_data_retry` 1 → 2 (cố ý) | Cập nhật test + thêm giải thích trong docstring | Khi đổi hằng số hành vi, **test cũ phải được cập nhật kèm lý do** |
| `cited_context_available` không loại được mục nhiễu | Assert `False`, thực tế `True` | So khớp `"tham khao"` (không dấu) với nhãn `"Tham khảo"` (có dấu) | Dùng `strip_accents()` trước khi so khớp | So khớp tiếng Việt **luôn** phải bỏ dấu |

---

## 7. Bài học kinh nghiệm

1. **Đo chất lượng context offline trước khi đụng quota LLM.** Script
   `measure_narrative_context_quality.py` phát hiện ra 3/4 vấn đề (trùng lặp,
   lệch thứ tự, KG chiếm ngân sách) với **0 request** LLM.
2. **"Không có trong dữ liệu" không đồng nghĩa với thiếu dữ liệu.** 5/60 câu có
   gold section **ngay trong context** ⇒ phải tách "lỗi dữ liệu" khỏi "lỗi tầng
   sinh" (cờ `abstain_with_evidence`).
3. **Thứ tự truy xuất ≠ thứ tự thời gian.** Với câu hỏi tự sự, thứ tự là **một
   phần của câu trả lời**, không chỉ là chi tiết trình bày.
4. **Quyết định dùng chung giữa các arm.** Dùng **rule thuần** (không gọi LLM)
   cho quyết định "câu hỏi này có cần thứ tự thời gian không" ⇒ 3 arm cùng
   hành vi ⇒ so sánh A vs B còn công bằng.
5. **Đừng sửa ngân sách chung khi chỉ 1 nhóm bị lệch.** Nhánh riêng cho
   `narrative` giữ nhóm `relational`/`multi_hop` (điểm mạnh của KG) nguyên vẹn.

---

## 8. Ý tưởng cho slide

1. **183 file mất, 100% khôi phục được** — git HEAD là nguồn chuẩn; docker image
   cứu 1 file có sửa đổi chưa commit (146 dòng khác biệt).
2. **Vấn đề KHÔNG phải thiếu dữ liệu**: 54/90 câu miss có gold doc **đã có** trong
   corpus; 5/60 câu "không có dữ liệu" **dù gold section nằm trong context**.
3. **3 lỗi context đo được offline (0 request LLM)**: trùng lặp 23/60 →
   **0/60**; lệch thứ tự 60/60 (236 cặp) → **0/60**; KG chiếm **47,15%** →
   **≤20%**.
4. **Sửa 3 tầng**: retrieval (`para_idx` + khử lặp) · fusion (KG 0,35 → 0,15 riêng
   narrative) · sinh (retry 1 → 2 + prompt riêng + cờ `abstain_with_evidence`).
5. **Bài học về công bằng thực nghiệm**: quyết định dùng chung giữa 3 arm phải
   **tất định** (rule, không LLM) — nếu không, kết luận "KG giúp hay hại RAG" bị
   nhiễu.

---

## 9. Việc tiếp theo

- **Phase 22 (điều kiện)**: mở rộng corpus **chỉ khi** `not_in_data` còn lại do
  **thiếu tài liệu** (tra `evidence_doc_id` trong corpus — không có ⇒ mới là gap
  dữ liệu thật).
- **Bổ sung**: đo lại nhóm `relational`/`multi_hop` để xác nhận D-166 **không**
  gây hồi quy (gate của nhóm này rất mạnh).
- **Cải thiện**: `multi_turn` vẫn có gold hit rate thấp (41,4%) vì đánh giá
  câu đơn lẻ ("Ông ấy sinh năm nào?") không có query rewriting trong bộ eval.
