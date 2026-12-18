# 07 — Đánh giá và kiểm thử (hiện hành)

> Cập nhật Phase 25. Bản gốc đánh giá Text-to-Cypher bằng execution accuracy; hiện đánh giá **hỏi đáp RAG/GraphRAG** bằng LLM-judge, cộng đo chất lượng pipeline NLP.

## 1. Nguyên tắc

1. **Không vòng tròn:** đáp án bộ câu hỏi lấy từ **Wikidata**, độc lập với KG nội bộ.
2. **Công bằng giữa các arm:** cùng retriever, cùng prompt nền, cùng model (ghim theo câu), session riêng mỗi arm.
3. **Báo cáo trung thực:** không sửa số liệu để đạt mục tiêu; chỉ số không đạt được ghi rõ kèm nguyên nhân.
4. **Đo offline trước, tốn quota sau:** các script `measure_*.py` chẩn đoán context với 0 request LLM.
5. **Không tin riêng LLM-judge:** đối chiếu bằng kiểm chứng live Wikipedia/Wikidata và paired re-judge.

## 2. Bộ câu hỏi

247 câu (v1) / 246 câu (v3), 5 dạng: **narrative 60 · multi_turn 60 · relational 58 · multi_hop 40 · no_data 29**.
Sinh bởi `src/evaluation/build_qa_set.py` từ `data/interim/wikidata_pairs.jsonl`. v3 thay 30 câu `no_data` bằng câu **thật sự ngoài corpus** (D-148).

## 3. Chỉ số

| Chỉ số | Định nghĩa | Mục tiêu |
|---|---|---|
| `correctness` | LLM-judge chấm 0–2 so với đáp án + context | B > A |
| `faithfulness` / `faithfulness_rate` | Câu trả lời có bám context, không bịa | ≥ 0,90 |
| `citation_precision` | Tỉ lệ `[n]` trích dẫn đúng và hỗ trợ câu trả lời | ≥ 0,70 |
| `no_data_accuracy` | Câu ngoài dữ liệu → trả "Không có trong dữ liệu" | ≥ 0,90 |
| `not_in_data` / `abstain_with_evidence` | Từ chối trả lời dù context có bằng chứng | thấp |
| `gold_doc_hit`, `gold_answer_soft` | Truy xuất có đưa đúng bài/đáp án vào top-8 (đo offline) | cao |
| `kg_share`, `kg_uncorroborated_ratio` | Phần KG trong context; cạnh KG không có căn cứ trong văn bản | thấp |
| `latency` p50/p95 | Thời gian trả lời | p95 < 6 s |

## 4. Thiết kế đánh giá công bằng

| Rủi ro | Xử lý |
|---|---|
| Quota LLM không đủ 988 lời gọi | Pool **đa provider** Gemini + Groq, cooldown, xoay tài khoản |
| Arm A sinh bởi Gemini, arm B bởi Groq (confound model) | **Ghim 1 model/câu** cho cả 3 arm (seed `42:{qid}`); loại câu lệch model (`n_model_mismatch`) |
| B− đọc lịch sử của B | Session tách theo arm (`<session_id>__<arm>`) |
| Lỗi quota bị tính điểm 0 | `infrastructure_error` loại khỏi mẫu số |
| Judge thiên vị thứ tự | Judge **gộp 3 arm/câu**, hoán vị thứ tự theo `qid` |
| Judge trả tên arm sai ký tự | `_normalize_arm_name()` (từng làm điểm = 0 toàn bộ) |
| Judge bỏ sót arm | Retry + `scripts/rejudge_missing.py` |
| So sánh hai lần eval khác judge | **Paired re-judge** cùng judge, cùng thứ tự |
| Khác biệt nhỏ trên mẫu ít | McNemar exact + bootstrap theo câu (CI 95%) |

## 5. Kết quả

### 5.1 Phase 16 (bản đầu, 247 câu)

| Chỉ số | A | B | B− |
|---|---|---|---|
| correctness | 1,1619 | **1,5506** | 1,1700 |
| faithfulness_rate | 0,9109 | 0,9150 | 0,9231 |
| citation_precision | 0,6154 | **0,8275** | 0,6275 |
| no_data_accuracy | 0,9655 | 0,9655 | 0,9655 |
| latency p95 (ms) | 11.794 | 16.741 | 13.155 |

### 5.2 Các vòng tinh chỉnh (arm B)

| Phase | Nhóm | Thay đổi | Kết quả |
|---|---|---|---|
| 21 | narrative | chunk trùng, thứ tự thời gian, ngân sách KG | B **1,783** > B− 1,717; not_in_data 6/60 → 0 |
| 22 | narrative | lọc KG F1–F5 + lọc chunk ngoài bài neo | faithfulness B 1,828 → **1,982**; B 1,767 > B− 1,733 |
| 23 | multi_turn, no_data | đo lại | B 1,914 ≫ B− 1,397; no_data 29/30 abstain đúng |
| 24 | relational + multi_hop (98) | lọc theo anchor | correctness **1,8673**, faith 1,9490 |
| 24 | multi_turn (58) | lọc theo anchor | **1,9310**, faith 1,9483 |
| 25 | relational + multi_hop (98) | chèn bài neo | **1,8776**, faith 1,9490 |
| 25 | multi_turn (58) | chèn bài neo | **2,0000**, faith 1,9828, not_in_data 0/58 |

Paired re-judge (156 câu): P24 **+0,0413**, P25 **+0,0641** ⇒ không hồi quy.

### 5.3 Kiểm chứng ngoài (Phase 19–20)

- 246 câu hỏi kiểm chứng live: **0** câu không hợp lệ.
- 474 câu trả lời: **0** năm sai, **0** vi phạm `no_data`.
- 159 mệnh đề quan hệ kiểm bằng Wikidata live: **7 bị bác** (nhiễu cạnh `cha_cua` từ RE, precision 0,06) ⇒ Phase 20 lọc R1–R5, R5 precision 1,000.

## 6. Đánh giá pipeline NLP

| Thành phần | Chỉ số | Kết quả | Mục tiêu |
|---|---|---|---|
| NER | micro-F1 dev (so nhãn bạc) | 0,6832 (macro 0,5589) | 0,85 ✗ |
| NER | F1 gold tay 100 câu | 0,6329 | — |
| Coreference | G5 (đại từ/danh xưng, gold 100 câu) | 0,8729 | 0,80 ✅ |
| RE | micro-F1 (metric lỏng) | 0,9375 | 0,70 |
| RE | P/R/F1 **nghiêm** | 0,0854 / 0,9652 / 0,1569 | 0,70 ✗ |
| Entity linking | accuracy / recall@20 | 0,8049 / 1,000 | 0,85 ✗ |
| KG | validate | 13/13 PASS | ✅ |

**Bài học RE:** metric lỏng bỏ qua slot bị mask nên che mất 99,4% dương tính giả; `scripts/eval_re_strict.py` tính slot mask là FP.

## 7. Kiểm thử tự động

- `pytest -q tests/` — 47 file test, toàn bộ suite pass ở các mốc (700+ test; Phase 13–25 mỗi phase thêm test hồi quy).
- Nhóm test chính: validator Cypher (49 payload độc hại bị chặn), idempotent loader, chunking/retriever, hybrid/fusion, eval harness, `tests/test_phase19…25`.
- `scripts/validate_graph.py`: 13 kiểm tra chất lượng KG.
- Lưu ý: test gọi API LLM thật không tái lập được khi hết quota — phân biệt với hồi quy.

## 8. Công cụ đo chính

| Script / module | Việc |
|---|---|
| `src/evaluation/evaluate_rag.py` | Chạy 3 arm + judge |
| `scripts/summarize_eval.py`, `rebuild_phase16_report.py` | Tổng hợp kết quả |
| `scripts/rejudge_all.py`, `phase24_paired_rejudge.py` | Chấm lại cùng judge |
| `scripts/measure_*.py` | Đo chất lượng context offline |
| `scripts/verify_answers_online.py` | Kiểm chứng live Wikipedia/Wikidata |
| `scripts/eval_re_strict.py` | RE đo nghiêm |
| `scripts/validate_graph.py` | Chất lượng KG |

> Không có `scripts/evaluate.py` (README cũ nhắc tới) và không có RE gold 250 câu / linking gold 150 mention / Cohen's kappa như đặc tả gốc.
