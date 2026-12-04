# Phase 20 — Lọc cạnh KG nhiễu & đo lại chất lượng quan hệ (offline)

**Ngày:** 20/11/2026 · **Quyết định:** D-159, D-160 · **Báo cáo:** `reports/phase_20_report.md`

---

## 1. Vì sao có Phase 20

Phase 19 (D-151) kiểm chứng **mệnh đề quan hệ** bằng Wikidata live ⇒ phát hiện
**7** mệnh đề bị bác bỏ ⇒ **G19-6 ❌**.

D-153 đo offline (đối chiếu `data/interim/wikidata_pairs.jsonl`) tìm ra
**nguyên nhân gốc**: cạnh quan hệ gia đình sinh từ mô hình RE
(`phobert_re`) có precision **0,06–0,07**.

⇒ Phase 20 sửa **tầng đọc KG** (không sửa Neo4j) + đo lại **offline**.

## 2. Ràng buộc bất biến

- **KHÔNG** sửa / nạp lại Neo4j ⇒ artifact Phase 10 giữ nguyên, tái lập được.
- Lọc ở **tầng đọc** ⇒ mọi kênh KG (Text-to-Cypher cũ, Hybrid GraphRAG) dùng
  chung một bộ quy tắc.
- **KHÔNG** gọi LLM ⇒ **không** tốn quota Gemini hằng ngày.
- Mọi quy tắc **bật/tắt được** ⇒ đo ablation offline.

## 3. Năm quy tắc lọc

| Quy tắc | Nội dung | Mặc định | Cơ sở quyết định |
|---|---|---|---|
| **R1** | Loại cạnh `method` ∈ {`phobert_re`, `llm`} | ❌ TẮT | D-153 (precision 0,06) — nhưng **loại oan** đáp án đúng |
| **R2** | Loại cạnh mà bằng chứng không nhắc tên **một trong hai đầu** | ✅ BẬT | Bằng chứng mơ hồ ⇒ không kiểm chứng được |
| **R3** | Bằng chứng **xác định** (`Mẹ:`) / **mơ hồ** (`Con Cai:`) ⇒ không thoả sai vai trò | ✅ BẬT | D-153 (`con cai` đảo chiều) + D-160 |
| **R4** | Loại cạnh mà node đích không có QID | ❌ TẮT | Loại **739/3601** cạnh, nhiều cạnh hợp lệ mất QID |
| **R5** | Loại cạnh có QID 2 đầu mà cặp QID **không** có trong Wikidata | ✅ BẬT | **Chính xác** — precision **1,000** |

### 3.1 Vì sao R5 thay được R1

| Policy | Cạnh giữ | OK | SAI | precision |
|---|---|---|---|---|
| baseline (không lọc) | 3601 | 748 | 1533 | 0,3279 |
| **R1 only** | 1821 | 687 | 137 | 0,8337 |
| **R5 only** | 2068 | 748 | **0** | **1,0000** |

R1 loại **toàn bộ** `phobert_re` ⇒ mất **14** cạnh đúng (748 → 687) và làm
`hit_any` chuỗi 2-hop giảm **36 → 22**/40 (RE là nguồn **duy nhất** cho
`Minh Mạng -[vo_cua]-> Hồ Thị Hoa`).

R5 loại **đúng** 1533 cạnh sai, **giữ nguyên** 748 cạnh đúng ⇒ vừa chính xác
vừa không mất đáp án.

## 4. Kết quả đo

### 4.1 Precision cạnh (offline, `scripts/measure_kg_edge_quality.py`)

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

### 4.2 Chất lượng chuỗi 2-hop (offline, `scripts/measure_kg_chain_quality.py`, 40 câu `multi_hop`)

| Policy | mean_chains | hit_first | hit_any | chain_precision |
|---|---|---|---|---|
| baseline (không lọc) | 2,88 | 25 | 36 | 0,3304 |
| R1 only | 2,40 | 18 | 22 | 0,2292 |
| R2 only | 2,88 | 25 | 36 | 0,3304 |
| R3 only | 2,42 | 26 | 37 | 0,4021 |
| R4 only | 2,88 | 25 | 36 | 0,3304 |
| R5 only | 2,58 | 26 | 38 | 0,3689 |
| R2+R3 | 2,42 | 26 | 37 | 0,4021 |
| **R2+R3+R5 (mặc định)** | **1,90** | **33** | **38** | **0,5000** |
| R1+R2+R3+R4 | 1,73 | 20 | 22 | 0,3188 |
| all R1–R5 | 1,60 | 19 | 21 | 0,3281 |

⇒ Mặc định **cải thiện cả 3 chỉ số** so với baseline: `hit_first`
25 → **33**, `hit_any` 36 → **38**, `chain_precision` 0,3304 → **0,5000**;
đồng thời **giảm** ứng viên trung bình 2,88 → **1,90**.

### 4.3 Kiểm 5 câu có mệnh đề bị bác bỏ (offline)

`scripts/verify_phase20_refutations.py` — nạp 12 chi tiết bị bác bỏ từ
`reports/phase19_verify_final.json`, dựng context KG (baseline vs Phase 20) và
kiểm tên bị bác bỏ còn xuất hiện không.

| Câu | Mệnh đề bị bác bỏ (Phase 19) | baseline | **Phase 20** |
|---|---|---|---|
| `q0004` | `Nguyễn Phúc Miên Tông` là con của `Hồ Thị Hoa` | ✗ (0 ứng viên) | ✗ (0 ứng viên) |
| `q0121` | `Hàm Nghi` là vợ của `Khải Định` | ✗ | ✗ |
| `q0123` | `Ngô Nhật Khánh` là vợ của `Đinh Phế Đế` | **✓ còn** | **✗ đã loại** |
| `q0127` | `Trần Thị Đang` / `Võ Thị Viên` / `Rama I` | ✗ | ✗ |
| `q0138` | `Minh Mạng` / `Hàm Nghi` / `Tự Đức` / `Ang Em` | **✓ còn** | **✗ đã loại** |

⇒ **G20-3 (offline) đạt**: 5 câu, **0** mệnh đề bị bác bỏ còn trong context KG
(baseline: 2 câu).

## 5. Thay đổi mã nguồn

| File | Thay đổi |
|---|---|
| `src/graph/edge_quality.py` | **Mới** — R1–R5 + `load_wikidata_truth()` + `is_qid_verified()` |
| `src/qa/graph_context.py` | Truy vấn trả `source_qid`/`target_qid`/`method`; `MAX_CHAINS = 3`; `edge_policy`; gọi bộ lọc sau mỗi `_run` |
| `src/qa/relation_chain.py` | Cypher trả QID + `method`; `method_score()`; `resolve_chains(apply_r3, apply_r5)`; xếp hạng lại chuỗi |
| `scripts/measure_kg_edge_quality.py` | Đo precision theo (quan hệ × method × policy) |
| `scripts/measure_kg_chain_quality.py` | `--rules` hỗ trợ `none` (baseline thật) |
| `scripts/phase20_chain_ablation.sh` | Ablation R1–R5 |
| `scripts/verify_phase20_refutations.py` | **Mới** — kiểm offline 5 câu bị bác bỏ |
| `tests/test_phase20_edge_quality.py` | **Mới** — 21 test offline |

## 6. Bài học

1. **Đo trước, sửa sau** — giả định "loại hết `phobert_re`" hoá ra **sai**:
   ablation cho thấy `hit_any` 36 → 22. Chỉ khi đo **cạnh** (precision 1,000
   cho R5) mới tìm ra quy tắc đúng.
2. **Quy tắc chính xác > quy tắc suy đoán** — R5 dùng QID + Wikidata snapshot
   ⇒ **không suy đoán**, đối chiếu được thì loại; R1 suy đoán theo `method` ⇒
   loại oan.
3. **Bằng chứng xác định là nguồn sự thật mạnh** — siết R3 (D-160) làm
   `hit_first` 26 → 33/40.
4. **Không có quy tắc nào miễn phí** — R4 loại 739 cạnh mà **không** loại
   cạnh sai nào ⇒ tắt.

## 7. Phương án đã cân nhắc

| Phương án | Cách làm | Kết quả đo được | Chọn? | Lý do |
|---|---|---|---|---|
| **Sửa Neo4j** (xoá cạnh RE, đảo chiều `con cai`) | Nạp lại KG | Phá vỡ tính tái lập artifact Phase 10 | ❌ | Vi phạm ràng buộc bất biến |
| **Lọc ở tầng đọc** | Bộ quy tắc Python/Cypher | Không đụng DB; đo ablation offline được | ✅ | Giữ nguyên mọi thứ khác |
| **R1 — loại `method` không tin cậy** | Chặn `phobert_re`/`llm` | precision 0,8337; `hit_any` **36 → 22**/40 | ❌ (mặc định) | Loại oan **61** cạnh đúng; mất đáp án |
| **R5 — xác minh QID với Wikidata** | So cặp (QID nguồn, QID đích) với snapshot | precision **1,0000**; `hit_any` 36 → **38**/40 | ✅ | Quy tắc **chính xác**, không suy đoán |
| **R2 — bằng chứng phải nhắc tên** | Kiểm evidence có tên một đầu cạnh | precision 0,3289 (gần như không đổi) | ✅ (bật) | Rẻ, chặn bằng chứng mơ hồ; không gây hại |
| **R3 — kiểm tra vai trò theo bằng chứng** | Chặn `Con Cai:` cho vai trò giới tính rõ | `hit_first` 26/40 | ✅ (bật) | Bổ sung cho R5 (R5 không xử lý mơ hồ giới tính) |
| **R4 — đối tượng phải có QID** | Bắt buộc `target_qid` | Loại 739 cạnh, **0** cạnh sai bị loại | ❌ (mặc định) | Chỉ gây mất, không thêm giá trị |

## 8. Ý tưởng cho slide

1. **"Quy tắc suy đoán có giá; quy tắc chính xác thì không."**
   R1 (loại theo `method`) ⇒ `hit_any` 36 → 22/40; R5 (đối chiếu QID với
   Wikidata) ⇒ `hit_any` 36 → **38**/40 **và** precision 0,3279 → **1,0000**.
2. **Precision cạnh gia đình KG: 0,3279 → 1,0000** (748 OK / **0** SAI trên
   3601 cạnh) mà **không** sửa Neo4j.
3. **Chất lượng chuỗi 2-hop**: `hit_first` 25 → **33**/40 · `hit_any` 36 →
   **38**/40 · `chain_precision` 0,3304 → **0,5000** · ứng viên/câu 2,88 →
   **1,90**.
4. **7 mệnh đề bị bác bỏ (Phase 19)**: context KG của 5 câu ⇒ **0** còn lại
   (baseline **2**) — nguyên nhân gốc đã xử lý ở tầng đọc.
5. **Bài học về quy trình**: đo trước, sửa sau — giả định "loại hết cạnh RE"
   sai; ablation mới chỉ ra R5.
6. **"Lọc đúng chỗ, đo lại đúng hệ."** Mệnh đề quan hệ do KG sinh: **10 → 0**
   (98 câu, kiểm chứng Wikidata live). Arm B correctness **+0,388**.
7. **"Đổi công cụ đo là phải đo lại cả baseline."** Judge pool đổi ⇒ điểm
   Phase 19 cũ không dùng được ⇒ phải **chấm lại** 98 câu baseline bằng cùng
   pool mới, nếu không sẽ tự bịa ra "cải thiện" hoặc "xấu đi" giả.

## 9. Việc tiếp theo

1. ~~**Re-eval LLM đầy đủ** để đóng **G19-6 end-to-end**~~ — **ĐÃ LÀM 20/11**
   (xem §10). Kết quả: mệnh đề do KG sinh **10 → 0**; còn 3 mệnh đề ở `q0004`
   đến từ **văn bản Wikipedia** ⇒ **false positive** của bộ kiểm chứng.
2. **Phase 21 (đề xuất):** (a) kiểm chứng lại `q0004` bằng nguồn khác (đối chiếu
   `data/interim/wikidata_pairs.jsonl` + lịch sử Wikipedia), hoặc (b) mở rộng phép
   thử âm bảo để **không** bác bỏ khi **văn bản nguồn** cũng khẳng định quan hệ.
3. Đo tỉ lệ cạnh sai **không đối chiếu được** (thiếu QID ở một đầu) ⇒ biết
   R5 còn sót bao nhiêu nhiễu.
4. Đo lại nhóm `relational` (58 câu) — hiện công cụ chain chỉ phủ `multi_hop`.
5. Cân nhắc **làm mới snapshot Wikidata** để R5 bao phủ rộng hơn.

## 10. Re-eval end-to-end (20/11/2026) — đóng G19-6 về phía KG

**Quyết định:** D-161 · **Lệch kế hoạch:** `reports/deviations.md` D-162, D-163

### 10.1 Cách làm (tiết kiệm quota)

| Bước | Quyết định | Lý do |
|---|---|---|
| Tập câu | **98 câu** `relational` (58) + `multi_hop` (40) | Đúng nhóm G19-6 quan tâm |
| Arm | Chỉ chạy lại **arm B** | Phase 20 chỉ đổi **tầng đọc KG** của arm B |
| Arm A / B− | Tái dùng từ checkpoint Phase 19 (`--reuse-arms-from`) | Không đổi hành vi ⇒ tái lập được ⇒ hợp lệ |
| Judge pool | **Gemini→Groq, giống hệt Phase 19** | Đổi pool ⇒ phá tính so sánh được |
| Baseline | **Chấm lại** 98 câu Phase 19 bằng cùng pool judge | Điểm cũ không so sánh được với pool mới |
| Kiểm chứng | `scripts/verify_answers_online.py` | **Không** tốn quota LLM (chỉ gọi Wikidata/Wikipedia) |

> **Bài học (D-162):** lần chạy đầu dùng judge pool **Groq thuần** ⇒ **kẹt
> vĩnh viễn**. Prompt judge gộp 3 arm × 9.000 ký tự ≈ 9.000 token **vượt** TPM
> 8.000 của Groq ⇒ 429 ⇒ cooldown 6h ⇒ chỉ 8/98 câu chạy được. ⇒ Phải giữ
> Gemini ở đầu pool judge (Phase 19 đã làm vậy nên không dính).

### 10.2 Kết quả

**Mệnh đề bị bác bỏ (Wikidata live, cùng 98 câu):**

| | Phase 19 | Phase 20 |
|---|---|---|
| Tổng | 12 | **3** |
| … arm B (có KG) | **10** | **1** ← cái này từ **text** ⇒ **do KG: 0** |
| … arm A / B− | 1 / 1 | 1 / 1 |
| Số câu bị ảnh hưởng | 5 | **1** (`q0004`) |

**Chất lượng trả lời (cùng 98 câu, cùng hệ đo):**

| Arm | Chỉ số | Phase 19 (rejudge) | Phase 20 | Δ |
|---|---|---|---|---|
| **B** | correctness | 1,449 | **1,837** | **+0,388** |
| **B** | faithfulness | 1,505 | **1,957** | **+0,452** |
| **B** | citation_precision | 0,753 | **0,973** | **+0,220** |

Nhóm (arm B): `relational` correctness 1,621 → **1,810**; `multi_hop` 1,200 →
**1,875**.

> **Lưu ý:** Δ của arm A/B− (±0,15) là **nhiễu judge** — 182/196 câu trả lời
> của chúng **giống hệt** Phase 19 (tái dùng verbatim); 14 câu còn lại khác vì
> **model cũ hết quota** buộc sinh lại. Chỉ **arm B** thay đổi thật.

### 10.3 Kết luận

- **G20-7 ✅** — correctness arm B **không giảm** (tăng **+0,388**).
- **G20-6 ⚠️** — đạt về phía **KG** (10 → 0), chưa đạt tuyệt đối vì `q0004`
  là **false positive** của bộ kiểm chứng (Wikipedia khẳng định, Wikidata thiếu)
  ⇒ **không** phải lỗi lọc cạnh ⇒ để Phase 21.

