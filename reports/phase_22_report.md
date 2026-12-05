# Phase 22 — Lọc KG theo ngữ cảnh câu hỏi `narrative` (đóng G21-9)

- Ngày: 2026-12-05
- Trạng thái: **✅ Hoàn thành — 10/10 Gate đạt**
- Kế hoạch: `~/.cursor/plans/phase-22-lam-sach-kg-narrative_59d1a623.plan.md`
- Nhật ký chi tiết: [`docs/10-nhat-ky/phase-22.md`](../docs/10-nhat-ky/phase-22.md)

## Kết quả tóm tắt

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

## Đã làm

### Bước 1 — Chẩn đoán offline (0 request LLM)

Mở rộng `scripts/measure_narrative_context_quality.py` với 3 chỉ số mới
(`kg_uncorroborated_ratio`, `kg_offtopic_file_ratio`, `off_doc_text_ratio`) +
`scripts/measure_phase22_filter_impact.py` (mô phỏng trước/sau).

**Baseline** (checkpoint Phase 21, 60 câu narrative):

| Chỉ số | Baseline |
|---|---|
| Cạnh KG có ≥ 1 đầu không có trong văn bản | **90/157 (57,32%)** |
| Cạnh KG là tên file/ảnh | **4/157** |
| Chunk văn bản thuộc bài khác bài bằng chứng | **121/652 (18,56%)** — 21/60 câu |
| KG share context (arm B) | 14,66% |

### Bước 2 — Bộ lọc KG F1–F5 (`src/qa/context_filter.py`)

Module mới, hàm thuần, không I/O:

| Quy tắc | Nội dung |
|---|---|
| F1 | tên file/ảnh (`Hình:`, `.svg`, `File:`, …) |
| F2 | quan hệ ngoài `NARRATIVE_RELATIONS` (loại `dien_ra_tai`) |
| F3 | **cả hai đầu** cạnh phải có trong văn bản context |
| F4 | node rác liên kết Wikipedia (`is_linkage_artifact_name`) |
| F5 | **2 đầu cạnh phải cùng nằm trong 1 khối văn bản** (co-occurrence) |

Wire vào `src/qa/fusion.py` `fuse()` — chỉ khi `intent == "narrative"`.

### Bước 3 — Lọc chunk ngoài bài neo (`src/qa/retriever.py`)

`infer_anchor_docs()` + `filter_anchor_docs(max_off_anchor=2, drop_same_topic=True)` —
wire vào `hybrid.py` (B, B−) và `rag_answer.py` (A) để giữ **công bằng 3 arm**.
Bật qua `configs/retrieval.yaml` (`retrieval.anchor_filter`).

### Bước 4 — Test

`tests/test_phase22_kg_context_filter.py` — **43 test** (F1–F5, purity, wiring
fusion, anchor filter, parsing). Full suite: **0 fail**.

### Bước 5 — Đo lại offline

| Chỉ số | Trước | Sau | Gate | Đạt? |
|---|---|---|---|---|
| `kg_uncorroborated_ratio` | 57,32% | **0,00%** | G22-1 = 0% | ✅ |
| Cạnh KG là file/ảnh | 4 | **0** | G22-2 = 0 | ✅ |
| `kg_share_mean` | 14,66% | **11,99%** | G22-4 ≤ 20% | ✅ |
| `off_doc_text_ratio` | 18,56% | **7,81%** | G22-3 ≤ 10% | ✅ |

Chi tiết: F1 file = 4 · F2 quan hệ = 55 · F3 không có căn cứ = 61 ⇒ cạnh KG
157 → **40**; giữ nguyên **531/531** chunk bài bằng chứng.

### Bước 6 — Eval 60 câu narrative

| Chỉ số (60 câu) | A | **B** | B− | B (P21) |
|---|---|---|---|---|
| correctness | 1,817 | **1,767** | 1,733 | 1,783 |
| **faithfulness** | 1,966 | **1,982** | 1,982 | 1,828 ❌ |
| citation_precision | 0,983 | **1,000** | 1,000 | 0,926 |
| `not_in_data` | 0 | **1** | 2 | 0 |

⇒ **G22-5 đạt** (1,828 → 1,982). Nguồn: `reports/eval_phase22_final.json`.

### Bước 7 — Hồi quy relational + multi_hop (98 câu)

| Chỉ số (98 câu) | A | **B** | B− | B (P21) |
|---|---|---|---|---|
| correctness | 0,806 | **1,908** | 0,827 | 1,888 |
| faithfulness | 1,958 | **1,968** | 1,784 | 1,968 |
| citation_precision | 0,958 | **0,984** | 0,882 | 0,984 |

⇒ **G22-10 đạt** (1,888 → 1,908). Nguồn: `reports/eval_phase22_rel.json`.

### Bước 8 — Tài liệu

- `docs/10-nhat-ky/phase-22.md` — bối cảnh, phương án đã cân nhắc, quyết định, số liệu, lỗi & bài học
- `docs/10-nhat-ky/so-lieu/phase-22.json` — số liệu máy đọc được
- `docs/DECISIONS.md` — D-168, D-169, D-170
- `reports/deviations.md` — D-149, D-150, D-151, D-152
- `docs/PROGRESS.md`, `docs/09-ke-hoach-thuc-thien.md`, `docs/10-nhat-ky/README.md`

## Sai lệch so với kế hoạch

| Mã | Nội dung |
|---|---|
| D-149 | Ổ đĩa ngoài `sda1` không mount ⇒ repo mất đường dẫn; đã khôi phục bằng `udisksctl mount` + bind-mount |
| D-150 | F3 áp dụng cho **cả hai đầu** cạnh (không chỉ đầu "tên sự kiện") — giả thuyết ban đầu của kế hoạch **sai**, đã đo bằng chứng |
| D-151 | Phải sinh lại **cả 3 arm** cho 60 câu narrative (không dùng được `--reuse-arms-from`) vì sửa ở tầng dùng chung |
| D-152 | Thêm quy tắc **F5** (co-occurrence cấp chunk) — không có trong kế hoạch; vòng eval đầu đạt 1,893 < 1,90 ⇒ F3 chưa đủ |
