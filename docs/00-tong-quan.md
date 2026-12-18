# Tổng quan Đề tài — Vanilla RAG vs Hybrid GraphRAG trên Knowledge Graph lịch sử Việt Nam

> **Cập nhật theo hiện trạng: Phase 25 (07/12/2026).** Bản gốc (Text-to-Cypher) đã được thay bằng
> hướng so sánh RAG/GraphRAG từ 16/11/2026 (D-104). Số liệu lấy từ `docs/PROGRESS.md` và artifact thật trong `data/`.

## 1. Thông tin đề tài

| Hạng mục | Nội dung |
|---|---|
| Tên đề tài | Xây dựng Knowledge Graph lịch sử Việt Nam từ Wikipedia tiếng Việt và so sánh hỏi đáp **Vanilla RAG** với **Hybrid GraphRAG** |
| Môn học | Xử lý ngôn ngữ tự nhiên (NLP) — đồ án nhóm |
| Nguồn dữ liệu | Wikipedia tiếng Việt (dump `viwiki-20261101`, CC BY-SA 4.0) + Wikidata (CC0) |
| Đồ thị | Neo4j 5 Community (Docker) |
| Ngôn ngữ | Python 3.12 (pipeline + backend FastAPI), TypeScript/React (frontend) |
| Câu hỏi nghiên cứu | **KG có thật sự cải thiện chất lượng hỏi đáp so với RAG thuần không, và cải thiện ở dạng câu hỏi nào?** |

## 2. Vì sao đổi hướng (16/11/2026)

Bản đầu là Text-to-Cypher (LLM sinh Cypher từ câu hỏi). Demo cho thấy ba hạn chế:

| Triệu chứng | Nguyên nhân gốc |
|---|---|
| "Diễn biến trận Bạch Đằng" không trả lời được | Bài có sẵn 9 đoạn nhưng hệ thống **không có tầng truy xuất văn bản** |
| "Ai là **con** của Trần Nhân Tông?" không được | KG lưu quan hệ một chiều (`cha_cua`) → phải đảo chiều khi hỏi |
| "Đổi mới đất nước" → entity "Đổi Mới"; "ông ấy" → George H. W. Bush | Entity linking không phân biệt hoa/thường, gom cả đại từ |

⇒ KG **không thay thế** RAG cho câu tự sự mà **bổ sung** cho nó. Đó là câu hỏi nghiên cứu của đồ án.

## 3. Ba cấu hình so sánh

| Arm | Cấu hình | Vai trò |
|---|---|---|
| **A** | Vanilla RAG: chunk + BM25 + dense + RRF | Baseline |
| **B** | Hybrid GraphRAG: A + kênh KG (template Cypher + 1-hop) + fusion + hội thoại nhiều lượt | Hệ thống đề xuất |
| **B−** | Hybrid **không** kênh KG (cùng prompt, cùng retriever) | Ablation: chứng minh lợi ích đến từ *đồ thị*, không từ *prompt* |

Cả ba dùng **cùng một `Retriever`** (D-100) để chênh lệch đo được chỉ do kênh KG.
Nhánh Text-to-Cypher (`POST /api/ask`) được giữ làm tính năng phụ.

## 4. Mục tiêu

1. Xây KG lịch sử Việt Nam tự động từ ~2.400 bài: NER → coreference → RE → entity linking → Neo4j, mọi cạnh có bằng chứng.
2. Xây hệ thống hỏi đáp có trích dẫn nguồn `[n]`, ba arm A/B/B−.
3. Đánh giá công bằng bằng bộ câu hỏi sinh từ **Wikidata** (độc lập KG) + LLM-judge + kiểm chứng live.
4. Giao diện web: chuyển đổi A/B/B−, xem trích dẫn, xem đồ thị con.

## 5. Phạm vi

**Trong phạm vi:** 9 triều đại (Ngô, Đinh, Tiền Lê, Lý, Trần, Hồ, Lê sơ, Tây Sơn, Nguyễn), năm 850–1945; **2.441 bài** (nhân vật, trận đánh, triều đại, địa danh…).
**Ngoài phạm vi:** lịch sử sau 1945; ngoài Việt Nam; Hán Nôm; ảnh/PDF; đánh giá/cảm xúc lịch sử.

## 6. Nguyên tắc thiết kế (giữ nguyên, đã tuân thủ)

1. **Bằng chứng bắt buộc** — mọi cạnh có `evidence_sentence` + `source_url` + `confidence` + `method` (100%, `validate_graph.py` 13/13 PASS).
2. **Không bịa** — không có dữ liệu → "Không có trong dữ liệu" (`no_data_accuracy` 0,9655).
3. **Idempotent** — nạp bằng `MERGE`, chạy lại +0/+0.
4. **Tách offline/online** — việc nặng chạy trên Kaggle GPU, máy local (không GPU) chỉ đọc artifact.
5. **Schema đóng** — 18 quan hệ cố định.
6. **Tái lập** — seed 42, chia tập theo bài.
7. **Cypher chỉ đọc** — validator tĩnh + session `READ_ACCESS` (Neo4j Community không có RBAC).

## 7. Kết quả chính (247 câu × 3 arm, LLM-judge, Phase 16)

| Chỉ số | A | B | B− |
|---|---|---|---|
| correctness (0–2) | 1,1619 | **1,5506** | 1,1700 |
| faithfulness_rate | 0,9109 | 0,9150 | 0,9231 |
| citation_precision | 0,6154 | **0,8275** | 0,6275 |
| no_data_accuracy | 0,9655 | 0,9655 | 0,9655 |
| latency p95 | 11,8 s | 16,7 s | 13,2 s |

Δ B−A = **+0,3887**; Δ B−B− = **+0,3806** ⇒ lợi ích đến từ đồ thị. Các phase 18–25 tinh chỉnh tiếp từng nhóm câu hỏi (xem `docs/PROGRESS.md`).

## 8. Chỉ số pipeline NLP: mục tiêu vs thực tế

| Chỉ số | Mục tiêu | Thực tế | Ghi chú |
|---|---|---|---|
| NER F1 (dev) | ≥ 0,85 | **0,6832** | Trần do nhãn bạc nhiễu; gold tay 0,6329 |
| Coreference (đại từ/danh xưng) | ≥ 0,80 | **0,8729** | ✅ |
| Số mẫu POSITIVE RE | ≥ 10.000 | **15.580** | ✅ |
| RE F1 | ≥ 0,70 | 0,9375 (lỏng) / **0,1569 (đo nghiêm)** | Phải lọc hậu xử lý 4 lớp (D-080→D-086) |
| Entity linking accuracy | ≥ 0,85 | **0,8049** | Chấp nhận, ghi công khai |
| % cạnh có bằng chứng | 100% | **100%** | ✅ |

## 9. Cấu trúc tài liệu

| Tài liệu | Nội dung |
|---|---|
| `00-tong-quan.md` | File này |
| `01-requirements-chuc-nang.md` | Yêu cầu chức năng + **trạng thái thực hiện** từng mục |
| `02-requirements-phi-chuc-nang.md` | Yêu cầu phi chức năng (chưa cập nhật lại) |
| `03-kien-truc-he-thong.md` | Kiến trúc hiện hành (offline + online RAG/Hybrid) |
| `04-schema-knowledge-graph.md` | Schema KG + số liệu thực |
| `05-du-lieu-va-nguon.md` | Dữ liệu: nguồn, thu thập, xử lý, số liệu |
| `06-ke-hoach-trien-khai.md` | Kế hoạch gốc vs **thực tế 25 phase** |
| `07-danh-gia-va-kiem-thu.md` | Phương pháp đánh giá thực tế |
| `CONTEXT.md`, `PROGRESS.md`, `DECISIONS.md` | Nguồn sự thật: quyết định, tiến độ, ADR |
| `10-nhat-ky/phase-XX.md` | Nhật ký chi tiết từng phase (lỗi & bài học) |

## 10. Giấy phép

Wikipedia CC BY-SA 4.0 (ghi nguồn qua `wiki_url`/`source_url`) · Wikidata CC0 · PhoBERT, BGE-M3, MiniLM: trích dẫn trong báo cáo · bộ gold tự gán: nội bộ.
