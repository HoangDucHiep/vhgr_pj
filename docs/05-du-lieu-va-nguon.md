# 05 — Dữ liệu: nguồn, thu thập, xử lý (hiện hành)

> Cập nhật Phase 25. Mô tả **đúng những gì đã làm**, kèm số liệu đo trên `data/`. Chi tiết lỗi từng bước: `docs/10-nhat-ky/phase-01…05.md`.

## 1. Nguồn dữ liệu

| Nguồn | Vai trò | Giấy phép | Ghi chú thực tế |
|---|---|---|---|
| **Wikipedia tiếng Việt dump `viwiki-20261101`** | Văn bản gốc, category, infobox, hyperlink | CC BY-SA 4.0 | 2.255.249 trang; ~2,9 GB trong `data/raw/` (pages-articles, pages-meta-current + SQL: page, category, categorylinks, linktarget, page_props) |
| **Wikidata** (SPARQL: QLever → WDQS dự phòng) | QID, loại thực thể (P31), nhãn quan hệ distant supervision, **đáp án bộ câu hỏi** | CC0 | Có cache đĩa dùng chung; query **từng property một**, lô 200 QID |
| Hyperlink nội bộ Wikipedia | Nhãn bạc NER + alias | CC BY-SA | Trích từ wikitext |
| Gold gán tay | Đối chiếu | nội bộ | Chỉ có `ner_gold_100.jsonl` (100 câu) và `coref_gold_100.jsonl` (100 câu, 137 mention) |

**Vì sao dùng dump chính thức, không dùng bản HuggingFace `wikimedia/wikipedia`:** thiếu category/infobox đầy đủ và `page_props` (QID).
**Khác kế hoạch:** viwiki **không có** `redirects.xml.bz2` riêng (redirect nằm trong `pages-articles` dưới thẻ `<redirect>`).

## 2. Thu thập & lọc (Phase 1) — từ 2,25 triệu trang xuống 2.441 bài

Lọc **nhiều tầng**, chạy streaming 3 lượt (RAM đỉnh **1,16 GB**, 31 phút):

| Tầng | Tín hiệu |
|---|---|
| T1 | Category seed (16 category khớp **chính xác**), mở rộng cây category đến 81 category |
| T2 | Infobox (`person`/`battle`/`dynasty`/`place`/`event`) + mốc năm 850–1945 |
| T3 | BFS theo hyperlink, độ sâu ≤ 2 |
| T4 | Loại trang `Danh sách`, `Wikipedia:`, `Thể loại:`… |
| **T5** | **Chốt phạm vi lịch sử Việt Nam** (category chứa "Việt" hoặc nhóm "nhà vua") — tầng này **không có trong kế hoạch gốc** |

Hiệu quả T5: 3.113 → **2.441 bài**; bài đúng phạm vi 73,3% → **96,7%**. Chạy 2 lần cho checksum **giống hệt**.

Phân bố `infobox_type`: person 1.061 · battle 202 · place 150 · dynasty 16 · event 11 · không có infobox 1.001. QID phủ **97,3%**.

## 3. Xử lý văn bản (Phase 2–3)

| Bước | Việc làm | Kết quả |
|---|---|---|
| Làm sạch wikitext | Bỏ `<ref>`, bảng, template, File/Thể loại; **giữ hyperlink nội bộ** (cân bằng ngoặc, không dùng regex phẳng) | 0 ký tự wiki sót, link giữ 99,8% |
| Tách đoạn/câu | `pysbd` (cấu hình `language="en"` vì không có tiếng Việt) + nối dòng bị ngắt cứng + tách mục danh sách | **101.628 đoạn / 186.960 câu** (143.100 văn xuôi + 43.860 mục danh sách), 0 lỗi offset |
| Parse infobox | `wikitextparser`; mapping trường → quan hệ trong `configs/infobox_mapping.yaml` | **10.078 triple** (conf ≥ 0,95), 1.764 entity, parse rate person 100% |
| Đoạn dẫn (lead) | Rule trích ngày sinh/mất từ câu đầu | 736 triple (conf 0,85) |
| Chuẩn hoá ngày | "ngày 15 tháng 3 năm 1028" → ISO; khoảng ngày chỉ lấy năm; năm âm lịch chỉ nhận diện | 30/30 mẫu đúng |

## 4. Nhãn và tập huấn luyện

### 4.1 NER (Phase 4–5)
- **Nhãn bạc** từ hyperlink → QID → P31/category → 6 loại (PERSON, DYNASTY, EVENT, LOCATION, TIME, TITLE); scheme **BIO 13 lớp**.
- **186.960 câu / 138.860 mention**; mention không đủ tin cậy bị **bỏ** (không gán bừa).
- **Chia tập theo bài** 80/10/10, seed 42 (`data/splits/splits.json`).
- Fine-tune `vinai/phobert-base` trên Kaggle GPU → **F1 dev 0,6832** (gold tay 0,6329). `phobert-large` kém hơn (0,6391).

### 4.2 Coreference (Phase 6)
Rule R0–R6 + "chủ thể bài": 54.502 mention danh xưng/đại từ mà NER bỏ sót; tổng **197.610 mention**, resolve **90,46%** đại từ; đại từ số nhiều ("các ông") → `null` (không bịa).

### 4.3 Quan hệ (Phase 7–8)
**Distant supervision** từ Wikidata (13 property lõi) + infobox + lead → **15.580 mẫu POSITIVE / 17 quan hệ**, **14.377 NEGATIVE** (chỉ cặp có cả hai QID và không mang quan hệ nào ⇒ tránh false negative). Tập `re_train.jsonl`: 12.877 câu / 29.957 cặp.
**Mô hình RE**: PhoBERT + entity marker có kiểu và vai trò, **đa nhãn sigmoid 19 đầu**, masked BCE.
**Triple cuối** hợp nhất từ 5 nguồn (infobox, rule, distant_supervision, phobert_re, llm): 538.227 thô → **13.379**.

### 4.4 Entity linking (Phase 9)
Từ điển alias (tên bài, hyperlink, infobox, Wikidata) + BGE-M3: **15.931 entity / 50.820 alias**, alias hit 72,82%, recall@20 = 1,000, accuracy **0,8049**, 1,5 ms/mention.

## 5. Dữ liệu cho RAG (Phase 14)

- Chunk = **1 đoạn văn** (giữ ranh giới `section`): **65.608 chunk** (`chunks.jsonl`). Con số 101.628 là số *đoạn* ở Phase 2, không phải số chunk (D-105).
- Embedding `paraphrase-multilingual-MiniLM-L12-v2` **384 chiều**, float16 (không dùng BGE-M3 cho chunk).
- Chỉ mục BM25 dạng CSR sparse, 3 trường (title×3, section×2, body×1).

## 6. Bộ dữ liệu đánh giá

| Tập | Nguồn đáp án | Quy mô |
|---|---|---|
| `qa_rag_250.jsonl` (v1) | **Wikidata** (`wikidata_pairs.jsonl`), độc lập với KG | **247 câu** |
| `qa_rag_250_v3.jsonl` | v1 sửa: 30 câu `no_data` thật sự ngoài corpus | **246 câu** |
| `ner_gold_100.jsonl` | Gán tay | 100 câu |
| `coref_gold_100.jsonl` | Gán tay | 100 câu / 137 mention |

Phân dạng (247 câu): **60** narrative · **60** multi_turn · **58** relational · **40** multi_hop · **29** no_data.
Ví dụ record: `{"qid":"q0001","question":"Ai là con của Mai Ngọc Đỉnh?","type":"relational","expected_answer":"Lê Tuân (An vương)","evidence_doc_id":["doc_3195961"],...}`.
**Kiểm chứng live** (`scripts/verify_answers_online.py`): 0/246 câu hỏi không hợp lệ.

## 7. Artifact chính (đã đếm)

| File | Số dòng / quy mô |
|---|---|
| `data/interim/documents.jsonl` | 2.441 |
| `data/interim/chunks.jsonl` | 65.608 |
| `data/interim/triples_merged.jsonl` | 13.379 |
| `data/knowledge_base/graph.jsonl` | 2 dòng: nodes (19.548) + edges (13.379) |
| `data/knowledge_base/entities.jsonl` | 15.931 entity |

Mọi artifact: JSONL UTF-8, mỗi record kèm `dump_version` + `model_name` (ràng buộc có test).

## 8. Các lỗi dữ liệu đáng nhớ (chi tiết ở nhật ký)

| Lỗi | Hậu quả | Cách xử lý |
|---|---|---|
| Cây category trả 0 nhánh (nhầm `page_id` với `lt_id`) | T1 giữ ~0 bài | Khóa cây theo **title** ⇒ 11 → 81 category |
| 35% bài ngoài Việt Nam | Nhiễu NER/RE | Tầng T5 |
| Offset link lệch 502 bài | Sai mọi span phía sau | Gỡ ngoặc lạc **trước** khi ghi offset |
| Nhãn bạc sai loại ("Cộng hoà XHCN VN" → PERSON; "650.000 m³" → TIME) | Nhiễu NER | Từ khoá dài thắng ngắn; TIME cần ngữ cảnh "năm" liền kề |
| Off-by-one `end_token` ở bộ gold | F1 gold 0,0759 (thật 0,63) | Thống nhất quy ước `end` exclusive |
| 43.841/59.459 offset RE sai | Cặp không trỏ đúng mặt chữ | Tách `mention` (mặt chữ) khỏi `name` (tên chuẩn) |
| `alt_evidence` mất âm thầm (13.294 câu) | Mất bằng chứng thay thế | Thêm vào `REQUIRED_FIELDS` + test |
| Wikipedia chứa chữ Hán (1.030/2.441 bài) | Vi phạm quy tắc không dùng tiếng Trung trong báo cáo | `sanitize_han()` khi render báo cáo |
