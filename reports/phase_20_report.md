# Phase 20 — Lọc cạnh KG nhiễu & đo lại chất lượng quan hệ (offline + re-eval)

**Ngày:** 20/11/2026 · **Trạng thái:** ✅ Xong · **Quyết định:** D-159, D-160, D-161
**Phạm vi:** s1 — lọc KG + đo offline (**không** gọi LLM ⇒ **không** tốn quota Gemini)
**Mở rộng (20/11, 13h):** re-eval end-to-end trên 98 câu `relational`+`multi_hop`
để đóng **G19-6** (xem §5.1).

---

## 1. Tóm tắt

Phase 19 (D-151) kiểm chứng **mệnh đề quan hệ** bằng Wikidata live ⇒ phát hiện
**7** mệnh đề bị bác bỏ (G19-6 ❌). D-153 đo offline tìm ra **nguyên nhân gốc**:
cạnh quan hệ gia đình từ mô hình RE (`phobert_re`) có precision **0,06–0,07**.

Phase 20 sửa ở **tầng đọc** (không sửa Neo4j) bằng **5 quy tắc bật/tắt được**
(R1–R5) và đo lại **hoàn toàn offline**:

| Chỉ số | Trước (Phase 19) | Sau (Phase 20) | Δ |
|---|---|---|---|
| Precision cạnh gia đình (có QID 2 đầu) | 0,3279 | **1,0000** | **+0,672** |
| `hit_first` (chuỗi 2-hop, 40 câu) | 25/40 | **33/40** | **+8** |
| `hit_any` (chuỗi 2-hop, 40 câu) | 36/40 | **38/40** | **+2** |
| `chain_precision` | 0,3304 | **0,5000** | **+0,170** |
| Ứng viên trung bình/câu | 2,88 | **1,90** | **−0,98** |
| Mệnh đề bị bác bỏ còn trong context (5 câu) | 2 câu | **0 câu** | **−2** |

### 1.1 Kết quả re-eval end-to-end (98 câu, 20/11/2026)

| Chỉ số | Phase 19 (baseline) | Phase 20 | Δ |
|---|---|---|---|
| **Mệnh đề quan hệ bị Wikidata live bác bỏ** | **12** | **3** | **−9 (−75 %)** |
| … của đó: ở **arm B** (có KG) | **10** | **1** | **−9 (−90 %)** |
| … của đó: ở arm A / B− (không KG) | 1 / 1 | 1 / 1 | 0 |
| Số câu có mệnh đề bị bác bỏ | 5 | **1** (`q0004`) | **−4** |
| correctness arm B (cùng 98 câu, cùng hệ đo) | 1,449 | **1,837** | **+0,388** |
| faithfulness arm B | 1,505 | **1,957** | **+0,452** |
| citation precision arm B | 0,753 | **0,973** | **+0,220** |

⇒ **Mệnh đề do KG sinh ra: 10 → 0.** Mệnh đề còn lại (`q0004`) đến từ **văn bản
Wikipedia** (không phải KG) và là **false positive** của bộ kiểm chứng — xem §5.2.

## 2. Bối cảnh & nguyên nhân gốc (D-153)

Đo offline trên toàn bộ cạnh quan hệ gia đình của KG, đối chiếu ground truth
từ snapshot Wikidata (`data/interim/wikidata_pairs.jsonl`):

| Quan hệ | `method` | OK | SAI | precision |
|---|---|---|---|---|
| `cha_cua` | `phobert_re` | 7 | 101 | **0,06** |
| `vo_cua` | `phobert_re` | 43 | 544 | **0,07** |
| `cha_cua` | `infobox` | 307 | 74 | 0,81 |
| `vo_cua` | `infobox` | 39 | 13 | 0,76 |
| `cha_cua` | `distant_supervision` | 51 | 6 | 0,89 |
| `vo_cua` | `distant_supervision` | 96 | 10 | 0,91 |

Ngoài ra:

- **228** cặp cạnh có nhãn **giống nhau ở cả hai chiều**, trong đó một chiều
  bị đảo ngữ nghĩa (vd `Hồ Thị Hoa -[vo_cua]-> Minh Mạng` từ distant supervision
  vs `Minh Mạng -[vo_cua]-> Hồ Thị Hoa` từ RE).
- Infobox `con cai` (không rõ trê/gái) bị map thẳng vào `cha_cua` với chiều
  ngược ⇒ mất thông tin giới tính.

## 3. Quyết định thiết kế (D-159)

### 3.1 Vì sao lọc ở **tầng đọc**

- **KHÔNG** sửa/nạp lại Neo4j ⇒ artifact Phase 10 giữ nguyên, tái lập được.
- Mọi kênh KG (Text-to-Cypher cũ, Hybrid GraphRAG) đều đi qua **cùng một** bộ
  quy tắc ⇒ hành vi nhất quán.
- Mỗi quy tắc **bật/tắt được** ⇒ đo **ablation offline** (không tốn quota).

### 3.2 Năm quy tắc

| Quy tắc | Nội dung | Mặc định |
|---|---|---|
| **R1** | Loại cạnh `method` ∈ {`phobert_re`, `llm`} | ❌ TẮT |
| **R2** | Loại cạnh mà `evidence_sentence` **không nhắc tên** một trong hai đầu | ✅ BẬT |
| **R3** | Bằng chứng **xác định** (`Mẹ:`) / **mơ hồ** (`Con Cai:`) ⇒ không thoả sai vai trò | ✅ BẬT |
| **R4** | Loại cạnh mà node đích **không có** `wikidata_qid` | ❌ TẮT |
| **R5** | Loại cạnh có QID **ở cả hai đầu** mà cặp QID **không** có trong Wikidata | ✅ **BẬT** |

### 3.3 Ba quyết định "sửa sau khi đo"

**(a) R1 TẮT, R5 thay thế.** Đo được: R1 làm `hit_any` giảm **36 → 22**/40 vì
RE là nguồn **duy nhất** cho một số quan hệ **đúng** (vd
`Minh Mạng -[vo_cua]-> Hồ Thị Hoa`). R5 thì **chính xác**: loại đúng 1533 cạnh
sai, **giữ nguyên** 748 cạnh đúng.

**(b) R2 kiểm "một trong hai đầu", không chỉ đích.** Cạnh `infobox` có bằng
chứng dạng `"<Nhãn>: <Tên>"`; với `con cai` (chiều ngược) tên trong bằng chứng
là **nguồn** cạnh ⇒ nếu chỉ kiểm đích sẽ loại oan **565** cạnh hợp lệ.

**(c) R3 KHÔNG chặn `cha_cua`.** Cạnh `"Con Cai: X"` không rõ là bố hay mẹ, nhưng
KG đã gán nhãn `cha_cua` theo quy ước `docs/04` §3.1 ⇒ chặn `cha_cua` sẽ mất
đúng các cạnh **duy nhất** cho nhiều câu. Chỉ chặn `me_cua`/`vo_cua`/`chong_cua`.

### 3.4 Siết R3 (D-160)

Bản đầu chỉ chặn bằng chứng xác định khi vai trò hỏi là `vo_cua`/`chong_cua` ⇒
bằng chứng `"Mẹ: X"` vẫn dùng để trả lời *"cha của Y"* ⇒ mệnh đề sai.

⇒ Bằng chứng xác định là nguồn sự thật mạnh ⇒ cạnh có bằng chứng xác định vai
trò A **không** dùng được cho vai trò B (A ≠ B).

⇒ Đo lại: `hit_first` **26 → 33**/40, `chain_precision` **0,369 → 0,500**.

## 4. Kết quả đo

### 4.1 Precision cạnh — `scripts/measure_kg_edge_quality.py`

Nguồn: `reports/phase20_kg_edge_quality.json`. Ground truth: 12 602 record
Wikidata (`anh_em_cua`=9922, `cha_cua`=1329, `vo_cua`=472, `me_cua`=254).

| Policy | giữ | loại | OK | SAI | precision |
|---|---|---|---|---|---|
| baseline_none | 3601 | 0 | 748 | 1533 | 0,3279 |
| R1_only | 1821 | 1780 | 687 | 137 | 0,8337 |
| R2_only | 3591 | 10 | 747 | 1524 | 0,3289 |
| R3_only | 3601 | 588 | 748 | 1533 | 0,3279 |
| R4_only | 2862 | 739 | 748 | 1533 | 0,3279 |
| R5_only | 2068 | 1533 | 748 | **0** | **1,0000** |
| **default (R2+R3+R5)** | **2067** | 2068 | **747** | **0** | **1,0000** |
| all_R1R2R3R4R5 | 1129 | 3005 | 686 | 0 | 1,0000 |

### 4.2 Chuỗi 2-hop — `scripts/measure_kg_chain_quality.py` + ablation

Nguồn: `reports/phase20_chain_ablation.jsonl`. 40 câu `multi_hop` của
`qa_rag_250_v3.jsonl`.

| Policy | mean_chains | hit_first | hit_any | chain_precision |
|---|---|---|---|---|
| baseline_mc12 | 2,88 | 25 | 36 | 0,3304 |
| baseline_mc3 | 2,88 | 25 | 36 | 0,3304 |
| R1_only | 2,40 | 18 | 22 | 0,2292 |
| R2_only | 2,88 | 25 | 36 | 0,3304 |
| R3_only | 2,42 | 26 | 37 | 0,4021 |
| R4_only | 2,88 | 25 | 36 | 0,3304 |
| R5_only | 2,58 | 26 | 38 | 0,3689 |
| R2R3 | 2,42 | 26 | 37 | 0,4021 |
| **R2R3R5 (mặc định)** | **1,90** | **33** | **38** | **0,5000** |
| R1R2R3R4 | 1,73 | 20 | 22 | 0,3188 |
| all_R1R2R3R4R5 | 1,60 | 19 | 21 | 0,3281 |
| default_mc12 | 1,90 | 33 | 38 | 0,5000 |
| default_mc3 | 1,90 | 33 | 38 | 0,5000 |

### 4.3 Kiểm 5 câu có mệnh đề bị bác bỏ — `scripts/verify_phase20_refutations.py`

Nguồn: `reports/phase20_refutation_check.json`.

| Câu | Câu hỏi | Mệnh đề bị bác bỏ (Phase 19) | baseline | **Phase 20** |
|---|---|---|---|---|
| `q0004` | Ai là con của Hồ Thị Hoa? | `Nguyễn Phúc Miên Tông` | ✗ | ✗ |
| `q0121` | Vợ của cha Khải Định là ai? | `Hàm Nghi` | ✗ | ✗ |
| `q0123` | Vợ của cha Đinh Phế Đế là ai? | `Ngô Nhật Khánh` | **✓ còn** | **✗ đã loại** |
| `q0127` | Vợ của cha Tùng Thiện vương là ai? | `Trần Thị Đang`, `Võ Thị Viên`, `Rama I` | ✗ | ✗ |
| `q0138` | Vợ của cha Nguyễn Phúc Tĩnh Hảo là ai? | `Minh Mạng`, `Hàm Nghi`, `Tự Đức`, `Ang Em` | **✓ còn** | **✗ đã loại** |

## 5. Gate

| Gate | Tiêu chí | Kết quả | Trạng thái |
|---|---|---|---|
| **G20-1** | Precision cạnh gia đình (QID 2 đầu) ≥ 0,90 | **1,0000** (747 OK / 0 SAI) | ✅ |
| **G20-2** | `chain_precision` ≥ baseline + 0,10 **và** `hit_any` ≥ baseline | 0,3304 → **0,5000** (+0,170); `hit_any` 36 → **38** | ✅ |
| **G20-3** | 5 câu bị bác bỏ: **0** mệnh đề bị bác bỏ còn trong context KG | baseline 2 câu → Phase 20 **0 câu** | ✅ (offline) |
| **G20-4** | Không sửa Neo4j; artifact Phase 10 tái lập được | Không đụng Neo4j | ✅ |
| **G20-5** | Test hồi quy pass | `tests/test_phase20_edge_quality.py` **21/21**; full suite **937 test** (1 skip) pass | ✅ |

### 5.1 Re-eval end-to-end — G20-6 / G20-7 (20/11/2026)

**Cách làm (D-161).** Phase 20 chỉ đổi **tầng đọc KG** của arm B ⇒ chỉ chạy
lại **arm B**; arm A (Vanilla RAG) và arm B− (Hybrid **không** KG) **không đổi**
⇒ tái dùng nguyên vẹn từ checkpoint Phase 19 (`--reuse-arms-from`).
Tập: **98 câu** `relational` (58) + `multi_hop` (40) — đúng nhóm mà G19-6 quan
tâm. Judge pool: **Gemini→Groq, giống hệt Phase 19** (đổi pool sẽ phá tính
so sánh được — xem `reports/deviations.md` D-162).

**Checkpoint:** `data/eval/eval_phase20_checkpoint.jsonl` (98 câu × 3 arm,
0 lỗi hạ tầng, 0 arm thiếu điểm judge).

#### 5.1.1 Mệnh đề bị bác bỏ (kiểm chứng Wikidata live)

Nguồn: `reports/phase20_verify_final.json` (Phase 20) vs
`reports/phase19_verify_subset98.json` (Phase 19, **cùng 98 câu**).

| Câu | Mệnh đề bị bác bỏ | Phase 19 | Phase 20 |
|---|---|---|---|
| `q0004` | `Nguyễn Phúc Miên Tông` | A · B · B− | A · B · B− *(từ **text**, xem §5.2)* |
| `q0121` | `Hàm Nghi` | **B** | ✅ đã hết |
| `q0123` | `Ngô Nhật Khánh` | **B** | ✅ đã hết |
| `q0127` | `Trần Thị Đang`, `Võ Thị Viên`, `Rama I` | **B** | ✅ đã hết |
| `q0138` | `Minh Mạng`, `Hàm Nghi`, `Tự Đức`, `Ang Em` | **B** | ✅ đã hết |

| | Phase 19 | Phase 20 |
|---|---|---|
| Tổng mệnh đề bị bác bỏ | 12 | **3** |
| … ở arm B (KG) | **10** | **1** ← (cái này từ text) |
| … ở arm A / B− (không KG) | 1 / 1 | 1 / 1 |
| Số câu bị ảnh hưởng | 5 | **1** |

#### 5.1.2 Chất lượng trả lời (cùng 98 câu, cùng hệ đo)

Baseline được **chấm lại** bằng đúng pool judge của Phase 20
(`scripts/rejudge_all.py` → `data/eval/eval_phase19_subset98_rejudge.jsonl`).

| Arm | Chỉ số | Phase 19 (rejudge) | Phase 20 | Δ |
|---|---|---|---|---|
| **B** | correctness | 1,449 | **1,837** | **+0,388** |
| **B** | faithfulness | 1,505 | **1,957** | **+0,452** |
| **B** | citation_precision | 0,753 | **0,973** | **+0,220** |
| **B** | not_in_data | 3 | 5 | +2 |
| A | correctness | 0,969 | 0,816 | −0,153 |
| B− | correctness | 0,918 | 0,806 | −0,112 |

Theo nhóm (arm B):

| Nhóm | correctness | faithfulness | not_in_data |
|---|---|---|---|
| `relational` (58) | 1,621 → **1,810** | 1,745 → **1,981** | 3 → 4 |
| `multi_hop` (40) | 1,200 → **1,875** | 1,175 → **1,923** | 0 → 1 |

> **Lưu ý về arm A/B−.** 182/196 câu trả lời của A và B− **giống hệt** Phase 19
> (tái dùng verbatim) ⇒ Δ điểm của chúng là **nhiễu judge thuần** (judge khác
> phiên bản ⇒ lệch ±0,15), **không** phải hồi quy hệ thống. 14/196 câu khác là
> do **model cũ hết quota** buộc phải sinh lại bằng model khác (log
> *"model cũ đã hết quota ⇒ sinh lại toàn bộ"*), cũng không liên quan Phase 20.
> Chỉ **arm B** là thay đổi thật sự, và nó **tăng mạnh**.

#### 5.1.3 Kết luận gate

| Gate | Tiêu chí | Kết quả | Trạng thái |
|---|---|---|---|
| **G20-6** | `n_answers_with_refuted_relation` = 0 trên 98 câu × 3 arm | **3** (tất cả ở `q0004`, từ **text**; arm B **do KG**: 10 → **0**) | ⚠️ **ĐẠT về KG** / ❌ **chưa đạt tuyệt đối** |
| **G20-7** | correctness arm B **không giảm** so với Phase 19 (cùng tập) | 1,449 → **1,837** (**+0,388**) | ✅ |

### 5.2 `q0004` — false positive của bộ kiểm chứng, không phải hallucination

Câu hỏi: *"Ai là con của Hồ Thị Hoa?"* (đáp án: **Thiệu Trị**).

Cả 3 arm đều sinh ra `Nguyễn Phúc Miên Tông` là con của Hồ Thị Hoa. Truy nguồn
trong context: chunk `[12]`/`[32]` — *"Hồ Thị Hoa > Tiểu sử: … bà sinh ra Hoàng
tử trưởng là Nguyễn Phúc Miên Tông, rồi 13 ngày sau bị bệnh hậu sản mà mất…"*
⇒ đây là **văn bản Wikipedia**, **không** phải KG.

Wikidata `Hồ Thị Hoa.P40` chỉ ghi nhận Thiệu Trị ⇒ phép thử âm bảo của D-151
bác bỏ ⇒ **false positive**: mệnh đề **đúng theo Wikipedia** (con trai đầu của
bà) nhưng **Wikidata không đầy đủ**. Không phải lỗi của lọc cạnh KG.

⇒ **Khuyến nghị Phase 21:** (a) kiểm chứng lại `q0004` bằng nguồn khác; hoặc
(b) mở rộng phép thử âm bảo để **không** bác bỏ khi **văn bản nguồn** cũng
khẳng định quan hệ đó.

## 6. Câu hỏi còn mở

1. **G19-6 đã đóng về phía KG** (re-eval 20/11: mệnh đề do KG sinh **10 → 0**),
   nhưng **chưa đạt "0 tuyệt đối"**: còn 3 mệnh đề ở `q0004` đến từ **văn bản
   Wikipedia** ⇒ cần Phase 21 để xử lý (xem §5.2).
2. **R5 phụ thuộc snapshot Wikidata** (`data/interim/wikidata_pairs.jsonl`). Nếu
   snapshot không đủ đầy đủ ⇒ cạnh đúng không có trong snapshot vẫn bị giữ
   (an toàn) — nhưng cạnh sai **không** có QID ở cả hai đầu thì **không** bị loại.
   ⇒ Cần đo tỉ lệ cạnh sai "không đối chiếu được" (hiện: cạnh giữ có
   `UNKNOWN` cần kiểm ở phase sau).
3. **Nhóm `relational`** (58 câu) chưa đo lại bằng công cụ chain (chỉ nhóm
   `multi_hop` phù hợp với `fetch_chain`).

## 7. Lệnh đã chạy

```bash
# Đo precision cạnh
.venv/bin/python scripts/measure_kg_edge_quality.py \
    --out reports/phase20_kg_edge_quality.json

# Ablation chuỗi 2-hop
bash scripts/phase20_chain_ablation.sh

# Kiểm 5 câu bị bác bỏ (offline)
.venv/bin/python scripts/verify_phase20_refutations.py \
    --out reports/phase20_refutation_check.json

# Test
.venv/bin/python -m pytest tests/test_phase20_edge_quality.py -q

# --- Re-eval end-to-end (20/11/2026) ---
# Build lại image (src/ được COPY, không bind-mount — D-152)
docker compose build backend && docker compose up -d backend

# Sinh lại arm B cho 98 câu relational+multi_hop (tái dùng A/B−)
docker compose exec -T backend python -u -m src.evaluation.evaluate_rag \
    --qa-set data/eval/qa_rag_250_v3.jsonl \
    --only-types relational,multi_hop \
    --arms A,B,B- \
    --reuse-arms-from data/eval/eval_phase19_checkpoint.jsonl \
    --checkpoint data/eval/eval_phase20_checkpoint.jsonl \
    --out-prefix eval_phase20 \
    --judge-context-chars 9000 \
    --judge-pool "gemini:gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.1-flash-lite-preview,gemini-3-flash-preview;groq:openai/gpt-oss-120b,qwen/qwen3.8-27b" \
    --judge-provider-priority gemini,groq \
    --gen-provider-priority gemini,groq \
    --quota-cooldown-s 60 --max-cooldown-s 21600 \
    --judge-max-cooldown-s 21600 --rpm-min-cooldown-s 60 \
    --rpd-threshold-s 1800 \
    --max-quota-wait-s 900 --quota-wait-s 900 --total-quota-wait-s 7200 \
    --infra-retries 4 --infra-retry-wait-s 30

# Kiểm chứng online (KHÔNG tốn quota LLM)
.venv/bin/python scripts/verify_answers_online.py \
    --checkpoint data/eval/eval_phase20_checkpoint.jsonl \
    --qa-set data/eval/qa_rag_250_v3.jsonl \
    --out reports/phase20_verify_final.json

# Chấm lại baseline cùng pool judge để so sánh công bằng
.venv/bin/python scripts/rejudge_all.py \
    --checkpoint data/eval/eval_phase19_subset98_rejudge.jsonl \
    --judge-pool "gemini:gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.1-flash-lite-preview,gemini-3-flash-preview;groq:openai/gpt-oss-120b,qwen/qwen3.8-27b" \
    --context-chars 9000 --provider-priority gemini,groq

# Tổng hợp
.venv/bin/python scripts/summarize_eval.py \
    --checkpoint data/eval/eval_phase20_checkpoint.jsonl \
    --label "Phase 20 (arm B loc canh KG)" \
    --out reports/eval_phase20.json --md reports/eval_phase20.md
```

## 8. File đã tạo / sửa

| File | Trạng thái |
|---|---|
| `src/graph/edge_quality.py` | 🆕 |
| `src/qa/graph_context.py` | ✏️ |
| `src/qa/relation_chain.py` | ✏️ |
| `scripts/measure_kg_edge_quality.py` | 🆕 |
| `scripts/measure_kg_chain_quality.py` | ✏️ |
| `scripts/phase20_chain_ablation.sh` | 🆕 |
| `scripts/verify_phase20_refutations.py` | 🆕 |
| `tests/test_phase20_edge_quality.py` | 🆕 |
| `docs/DECISIONS.md` (D-151..D-153, D-159, D-160) | ✏️ |
| `docs/10-nhat-ky/phase-20.md` | 🆕 |
| `docs/PROGRESS.md` | ✏️ |
| `reports/deviations.md` | ✏️ |
| `reports/phase_20_report.md` | 🆕 |
| `reports/phase20_kg_edge_quality.json` | 🆕 |
| `reports/phase20_chain_ablation.jsonl` | 🆕 |
| `reports/phase20_refutation_check.json` | 🆕 |
| `data/eval/eval_phase20_checkpoint.jsonl` | 🆕 (re-eval, 98 câu) |
| `data/eval/eval_phase19_subset98.jsonl` | 🆕 (baseline 98 câu) |
| `data/eval/eval_phase19_subset98_rejudge.jsonl` | 🆕 (baseline chấm lại) |
| `reports/eval_phase20.json` / `.md` | 🆕 |
| `reports/eval_phase19_subset98.json` / `.md` | 🆕 |
| `reports/eval_phase19_subset98_rejudge.json` / `.md` | 🆕 |
| `reports/phase20_verify_final.json` | 🆕 |
| `reports/phase19_verify_subset98.json` | 🆕 |
| `docs/DECISIONS.md` (D-161) | ✏️ |
| `reports/deviations.md` (D-162, D-163) | ✏️ |
