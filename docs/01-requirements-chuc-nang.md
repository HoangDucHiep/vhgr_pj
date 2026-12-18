# 01 — Yêu cầu chức năng và trạng thái thực hiện

> Cập nhật Phase 25. Bảng dưới giữ mã yêu cầu gốc (A1…I5) và ghi **đã làm đến đâu**.
> Ký hiệu: ✅ đạt · ⚠️ làm nhưng lệch/chưa đạt AC · 🔄 thay thế bằng hướng khác · ⬜ chưa làm.
> Ưu tiên gốc: **M** bắt buộc · **S** nên có · **C** có thì tốt.

## Module A — Thu thập và tiền xử lý

| Mã | Yêu cầu | Ưu tiên | Trạng thái | Thực tế |
|---|---|---|---|---|
| A1 | Tải dump, lọc bài lịch sử (2.000–5.000 bài) | M | ✅ | **2.441 bài**; 5 tầng lọc (thêm T5 chốt phạm vi VN); checksum 2 lần giống hệt |
| A2 | Làm sạch wikitext, giữ hyperlink | M | ✅ | 0 ký tự wiki sót; link giữ 99,8% (≥ 95%) |
| A3 | Tách câu/đoạn | M | ✅ | 186.960 câu; `pysbd` (`underthesea` không cần) |
| A4 | Parse infobox + chuẩn hoá ngày | M | ✅ | 10.078 triple (conf ≥ 0,95); parse person 100%; ngày 30/30 |
| A5 | Metadata mỗi câu | S | ✅ | `sentence_id` = `s<page>_<para>_<sent>`, `dump_version` |

## Module B — NER

| Mã | Yêu cầu | Ưu tiên | Trạng thái | Thực tế |
|---|---|---|---|---|
| B1 | 6 lớp thực thể, BIO | M | ✅ | BIO 13 lớp (không phải BIOES) |
| B2 | Nhãn bạc + PhoBERT, F1 ≥ 0,85 | M | ⚠️ | Nhãn bạc 138.860 mention, baseline gazetteer 0,799; PhoBERT F1 **0,6832** (gold tay 0,6329) |
| B3 | Chuẩn hoá thời gian lịch sử | S | ⚠️ | Chuẩn hoá ngày trong infobox; năm âm lịch chỉ nhận diện, không quy đổi |
| B4 | So sánh NER với LLM few-shot | S | ⬜ | Không làm |

## Module C — Coreference

| Mã | Yêu cầu | Ưu tiên | Trạng thái | Thực tế |
|---|---|---|---|---|
| C1 | Giải đại từ/danh xưng | M | ✅ | G5 **0,8729** (≥ 0,80); 0 lỗi giới tính; đại từ số nhiều → `null` |
| C2 | Chủ thể bài | M | ✅ | `article_subjects.jsonl` 2.441 bài |
| C3 | Coref bằng LLM | C | ⬜ | Không làm |

## Module D — Trích xuất quan hệ

| Mã | Yêu cầu | Ưu tiên | Trạng thái | Thực tế |
|---|---|---|---|---|
| D1 | RE PhoBERT + distant supervision Wikidata | M | ⚠️ | 15.580 POS / 17 quan hệ (≥ 10.000); mô hình đa nhãn sigmoid; F1 lỏng 0,9375 nhưng **nghiêm 0,157** ⇒ thêm lọc 4 lớp |
| D2 | RE bằng LLM theo schema | M | ✅ | Baseline API 1.500 câu (evidence substring 97,51%); Qwen3-8B Kaggle chỉ chạy nhỏ (quota GPU) |
| D3 | Triple có bằng chứng, 13 trường | M | ✅ | 13.379 triple, 100% đủ trường, `alt_evidence` |
| D4 | Quan hệ đối xứng | S | ✅ | `anh_em_cua`, `tham_gia_tran` chuẩn hoá `subject_id < object_id` |
| D5 | Quan hệ có thời gian | S | ⚠️ | Có `start_year`/`end_year` ở một số cạnh; `ke_vi` 328 cạnh |
| D6 | Phát hiện xung đột | C | ⬜ | Không làm |

## Module E — Entity linking

| Mã | Yêu cầu | Ưu tiên | Trạng thái | Thực tế |
|---|---|---|---|---|
| E1 | Từ điển alias | M | ✅ | 50.820 alias / 15.931 entity (Phase 13 lọc còn 13.582 alias hợp lệ, exact-case) |
| E2 | Ứng viên alias + embedding | M | ✅ | BGE-M3 offline; recall@20 = 1,000; 1,5 ms/mention |
| E3 | Rerank theo ngữ cảnh | M | ⚠️ | Accuracy **0,8049** (< 0,85); chưa có cross-encoder |
| E4 | `entity_id` + QID + `wiki_url` | M | ✅ | 0 node thiếu `wiki_url` |
| E5 | Thực thể NIL | S | ⚠️ | Có `nil_id`; không đo ngưỡng 10% |
| E6 | Gộp entity qua admin | C | ⬜ | Không làm |

## Module F — Neo4j

| Mã | Yêu cầu | Ưu tiên | Trạng thái | Thực tế |
|---|---|---|---|---|
| F1 | Schema | M | ✅ | 7 label, 18 quan hệ (`src/graph/schema.cypher`) |
| F2 | Nạp batch idempotent | M | ✅ | MERGE theo `entity_id`; nạp lại +0/+0 |
| F3 | Index/constraint | M | ✅ | |
| F4 | Bằng chứng trên mỗi cạnh | M | ✅ | 0 cạnh thiếu; `validate_graph.py` 13/13 PASS |
| F5 | Xuất/nhập đồ thị | S | ⬜ | Artifact `graph.jsonl` thay thế |

**Quy mô thực tế:** 19.548 node / 13.379 cạnh (nhỏ hơn dự kiến 50k–200k cạnh).

## Module G — Hỏi đáp (đã đổi hướng)

| Mã | Yêu cầu gốc (Text-to-Cypher) | Trạng thái | Thực tế |
|---|---|---|---|
| G1 | Luồng hỏi đáp end-to-end | ✅ | `POST /api/ask` (phụ) + **`/api/ask/rag` (A)** + **`/api/ask/hybrid` (B/B−)** |
| G2 | Prompt sinh Cypher | 🔄 | Giữ cho `/api/ask`; kênh KG của Hybrid dùng **template Cypher tất định** (D-101) |
| G3 | Chuẩn hoá entity trong câu hỏi | ✅ | Entity linking **exact-case** (Phase 13), chặn 42 bề mặt đại từ |
| G4 | Cypher chỉ đọc | ✅ | Validator tĩnh (49/49 test) + session `READ_ACCESS` + LIMIT ≤ 100 + timeout 10 s |
| G5 | Tự sửa lỗi Cypher | ⚠️ | Retry khi lỗi/parse; không còn là trục chính |
| G6 | Các dạng câu hỏi | 🔄 | Thay bằng 6 ý định Hybrid + 5 dạng đánh giá (narrative, multi_turn, relational, multi_hop, no_data) |
| G7 | Câu trả lời tự nhiên | ✅ | Bắt buộc trích dẫn `[n]`, kiểm faithfulness, retry |
| G8 | Không có dữ liệu thì nói rõ | ✅ | `no_data_accuracy` 0,9655; guard cho câu không xác định đối tượng |
| G9 | Hỏi tiếp theo ngữ cảnh | ✅ (nâng từ C) | `SessionStore` + query rewriting; multi_turn B correctness 2,000 (Phase 25) |

**Mô-đun mới (không có trong đặc tả gốc):** truy xuất văn bản (BM25 + dense MiniLM + RRF, 65.608 chunk), phân loại ý định, fusion `text_first`/`kg_first`, lọc KG theo ngữ cảnh (F1–F5, anchor), chèn bài neo, đảo chiều quan hệ ở tầng đọc.

## Module H — Giao diện

| Mã | Yêu cầu | Ưu tiên | Trạng thái | Thực tế |
|---|---|---|---|---|
| H1 | Chat | M | ✅ | `ChatPanel`, hiện Cypher (`CypherBlock`) |
| H2 | Đồ thị Cytoscape, màu theo loại, legend | M | ✅ | `GraphView`, `Legend` |
| H3 | Thẻ entity, mở rộng láng giềng | M | ✅ | `EntityCard`, `EntityPage` |
| H4 | Bấm cạnh xem bằng chứng | M | ✅ | `EvidencePanel` + `CitationPanel` (click-to-source, `KG` vs `Văn bản`) |
| **mới** | Toggle A / B / B− | — | ✅ | Có |
| H5–H10 | Lọc, cây gia phả, timeline, bản đồ, autocomplete, câu gợi ý | S/C | ⬜ | Không làm (có `/api/search` ở backend) |

## Module I — Đánh giá và quản trị

| Mã | Yêu cầu | Ưu tiên | Trạng thái | Thực tế |
|---|---|---|---|---|
| I1 | Trang thống kê | S | ⚠️ | Có `GET /api/stats`; chưa có trang biểu đồ riêng |
| I2 | Admin duyệt triple | C | ⬜ | Không làm |
| I3 | Bộ gold (auto-gold + gán tay) | M | 🔄 | **Bộ 247 câu từ Wikidata** + gold tay 100 câu NER + 100 câu coref; không có RE/linking gold, không có kappa |
| I4 | Script đánh giá tự động | M | 🔄 | `src/evaluation/evaluate_rag.py` + `scripts/*` (không có `evaluate.py` gộp) |
| I5 | So sánh cấu hình | S | ✅ | Đổi thành so sánh **A vs B vs B−** |

## Tóm tắt

- **Đã làm đủ:** toàn bộ pipeline dữ liệu → KG → Neo4j; RAG + Hybrid + đánh giá; giao diện lõi.
- **Làm nhưng không đạt mục tiêu số:** NER (0,683), RE (0,157 nghiêm), entity linking (0,805).
- **Đổi hướng:** Text-to-Cypher → so sánh RAG/GraphRAG.
- **Không làm:** B4, C3, D6, E6, F5, H5–H10, I2, gold RE/linking, kappa.
