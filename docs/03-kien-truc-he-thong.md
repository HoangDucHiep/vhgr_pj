# 03 — Kiến trúc hệ thống (hiện hành)

> Cập nhật Phase 25. Bản gốc mô tả luồng Text-to-Cypher; hiện hệ thống có **3 luồng hỏi đáp** (A, B/B−, và Text-to-Cypher phụ).

## 1. Tổng quan: hai tầng, hai môi trường

```mermaid
flowchart TB
    subgraph Offline["Offline — Kaggle GPU / chạy một lần"]
        DUMP["Wikipedia vi dump + Wikidata"] --> PRE["Phase 1-3: lọc, làm sạch, infobox"]
        PRE --> NER["Phase 4-5: NER PhoBERT"]
        NER --> COREF["Phase 6: coreference"]
        COREF --> RE["Phase 7-8: RE + LLM + hợp nhất triple"]
        RE --> LINK["Phase 9: entity linking"]
        LINK --> KB["Phase 10: graph.jsonl"]
        PRE --> CHUNK["Phase 14: chunk + embedding"]
    end
    subgraph Online["Online — máy local, không GPU"]
        NEO["Neo4j 5 Community"]
        RET["Retriever: BM25 + dense + RRF"]
        HYB["Hybrid: intent + KG template + fusion"]
        API["FastAPI :8000"]
        FE["React + Vite + Cytoscape"]
        LLM["Gemini / Groq API"]
        KB --> NEO
        CHUNK --> RET
        RET --> API
        NEO --> HYB --> API
        API --> LLM
        FE --> API
    end
```

**Nguyên tắc:** việc nặng (fine-tune, embedding, LLM bulk) chạy offline → ghi artifact JSONL; tầng online chỉ đọc artifact + Neo4j + LLM API.

## 2. Luồng offline (đã chạy, số liệu thật)

| Phase | Mô-đun (`src/`) | Output | Kết quả |
|---|---|---|---|
| 1 | `preprocess/filter_articles.py` | `documents.jsonl` | 2.441 bài (từ 2,25 triệu trang) |
| 2 | `preprocess/clean_text.py`, `split_sentences.py` | đoạn/câu/link | 186.960 câu |
| 3 | `preprocess/parse_infobox.py`, `extract_lead_dates.py` | `infobox_triples`, `lead_triples`, `infobox_entities` | 10.078 + 736 triple, 1.764 entity |
| 4 | `ner/build_silver.py` | `ner_silver.jsonl`, `splits.json` | 138.860 mention |
| 5 | `ner/train_ner.py`, `infer_ner.py` (Kaggle) | `models/ner/`, `ner_predictions.jsonl` | F1 0,6832; 143.108 entity |
| 6 | `coref/resolve_coref.py` | `coref_resolved.jsonl` | 197.610 mention |
| 7 | `re/build_distant_supervision.py`, `build_re_dataset.py` | `re_train.jsonl` | 15.580 POS |
| 8 | `re/train_re.py`, `infer_re.py`, `infer_re_llm.py`, `merge_triples.py` | `triples_merged.jsonl` | 13.379 triple |
| 9 | `link/build_aliases.py`, `link_mentions.py` | `entities.jsonl` | 15.931 entity / 50.820 alias |
| 10 | `graph/build_graph.py`, `scripts/load_neo4j.py` | `graph.jsonl` → Neo4j | 19.548 node / 13.379 cạnh |
| 14 | `qa/chunking.py`, `embed_chunks.py` | `chunks.jsonl`, `chunk_embeddings.npy` | 65.608 chunk, MiniLM 384-dim |

## 3. Luồng online

### 3.1 Arm A — Vanilla RAG (`POST /api/ask/rag`)
Câu hỏi → `Retriever` (BM25 trường title×3/section×2/body×1 + dense MiniLM, trộn **RRF k=60**) → top-8 chunk → LLM sinh trả lời có `[n]` → kiểm faithfulness (không có `[n]` → retry 1 lần). RRF < 0,005 → "Không có trong dữ liệu".

### 3.2 Arm B / B− — Hybrid GraphRAG (`POST /api/ask/hybrid`, `use_graph=true|false`)

```mermaid
flowchart LR
    Q["Câu hỏi + session_id"] --> RW["Viết lại câu (đại từ, lượt trước)"]
    RW --> EL["Entity linking exact-case"]
    EL --> INT["Phân loại ý định (6 loại)"]
    INT --> RT["Retriever (dùng chung với A)"]
    INT --> KG["Kênh KG: template Cypher + 1-hop"]
    RT --> INJ["Chèn chunk đầu bài neo (D-174)"]
    KG --> FIL["Lọc KG: F1-F5 (narrative) / anchor (kg_first)"]
    INJ --> FU["Fusion text_first / kg_first, đánh số [n] liên tục"]
    FIL --> FU
    FU --> GEN["LLM sinh + faithfulness check"]
```

| Thành phần | Mô-đun | Ghi chú |
|---|---|---|
| Ý định | `qa/intent.py` | narrative · relational · multi_hop · count · comparison · no_data |
| Kênh KG | `qa/graph_context.py` | **template Cypher tất định**, không để LLM sinh (D-101); đảo chiều quan hệ ở tầng đọc (D-118) |
| Lọc KG theo ngữ cảnh | `qa/context_filter.py` (F1–F5, P22), `qa/kg_anchor_filter.py` (P24) | KG đúng nhưng "lạc đề" → lọc, không xoá |
| Chèn bài neo | `qa/anchor_injection.py` | áp dụng cho **cả 3 arm** (D-169, D-174) |
| Fusion | `qa/fusion.py` | không gian trích dẫn `[n]` dùng chung văn bản + KG (D-102) |
| Hội thoại | `qa/conversation.py` | `SessionStore` + query rewriting |

### 3.3 Text-to-Cypher (`POST /api/ask`) — tính năng phụ
Entity linking → LLM sinh Cypher → validator tĩnh → thực thi (session `READ_ACCESS`, timeout 10 s, LIMIT ≤ 100) → LLM diễn đạt. Không còn là arm so sánh.

## 4. API thực tế

| Endpoint | Chức năng |
|---|---|
| `GET /api/health` | `{"status":"ok","neo4j":"up"}` |
| `POST /api/ask` | Text-to-Cypher (phụ) |
| `POST /api/ask/rag` | Arm A |
| `POST /api/ask/hybrid` | Arm B / B− (có `session_id`) |
| `GET /api/session/{id}` | Lịch sử hội thoại |
| `GET /api/search` | Tìm entity theo tên/alias |
| `GET /api/graph/{entity_id}` | Đồ thị con |
| `GET /api/entity/{entity_id}` | Thẻ thông tin |
| `GET /api/stats` | Thống kê KG |

> Không có router `admin` (duyệt/sửa triple, gộp entity) — mục I2/E6 của đặc tả gốc **chưa làm**.

## 5. Frontend (`frontend/src`)

React 18 + TypeScript + Vite + Cytoscape.js. 2 trang (`Home`, `EntityPage`) + các component: `ChatPanel`, `MessageBubble`, `CitationPanel` (click-to-source, phân biệt `KG`/`Văn bản`), `GraphView`, `Legend`, `EvidencePanel`, `EntityCard`, `CypherBlock`.
Có **toggle A / B / B−**. Chưa có timeline, cây gia phả, bản đồ, bộ lọc nâng cao.

## 6. Hạ tầng

- `docker-compose.yml`: 3 service (neo4j, backend, frontend), healthy; mount tương đối `./data`, `./configs`.
- Backend image phải khai báo đủ import runtime (torch CPU, `google-generativeai`, `groq`) — đã từng thiếu (lỗi Phase 16).
- Cấu hình: `configs/*.yaml` (`retrieval.yaml`, `llm.yaml`, `neo4j.yaml`, …); secret trong `.env`.

## 7. LLM adapter (`src/common/llm_client.py`)

- Interface chung `complete(...)`; Gemini `gemini-3.5-flash-lite` + Groq `gpt-oss-20b/120b`, `qwen3.8-27b`.
- **Pool đa provider**, cooldown theo RPM/RPD, **ghim model theo câu** (tránh confound model), xoay tài khoản khi hết quota (D-156).
- Cache SQLite idempotent (key = sha256(model+prompt+params)).
- Quota free tier ≈ 3.500 req/ngày ⇒ LLM bulk chạy trên Kaggle GPU (Qwen3-8B 4-bit), API chỉ dùng cho baseline, demo, judge.

## 8. An toàn

| Lớp | Cơ chế |
|---|---|
| Validator tĩnh | Chặn `CREATE/MERGE/DELETE/SET/REMOVE/DROP/CALL`, chặn `;`, bắt buộc `LIMIT ≤ 100` (49/49 test) |
| Session DB | `default_access_mode=READ` — server từ chối ghi dù là superuser |
| Timeout | 10 s |
| Không bịa | `not_in_data` khi thiếu dữ liệu; guard "câu hỏi không xác định đối tượng" |
