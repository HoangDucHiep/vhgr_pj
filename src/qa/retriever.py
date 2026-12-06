"""Phase 14 — Bước 3: tầng truy xuất (BM25 + dense + RRF).

**Dùng chung cho cả arm A (Vanilla RAG) và arm B (Hybrid GraphRAG)** ⇒ so
sánh công bằng: khác biệt giữa 2 nhánh chỉ nằm ở chỗ có dùng KG hay không.

Kiến trúc
---------
```
question
   │
   ├──► BM25 (token không dấu; title×3 + section×2 + body×1)
   │
   ├──► Dense (cosine trên chunk_embeddings.npy — MiniLM-L12 384-dim)
   │
   └──► RRF (k=60)  ──► top_k chunk ──► context
```

Vì sao BM25 trọng số trường?
-----------------------------
Đo trên 6 câu hỏi thật: dùng **chỉ body** → trượt top-1 (trả về bài sai
về cùng chủ đề); thêm boost `title×3 + section×2` → **top-1 đúng bài**.

Vì sao RRF?
-----------
Hai nhánh có thang điểm khác nhau (BM25 không chuẩn hoá, cosine ∈ [-1,1])
nên không so sánh trực tiếp được. RRF chỉ dùng **thứ hạng** ⇒ công bằng
và không cần hiệu chỉnh trọng số.

Chỉ mục BM25
------------
`rank_bm25.BM25Okapi` giữ **toàn bộ corpus trong RAM** và tokenize lại mỗi
lần khởi động ⇒ chậm (~5–10 s). Vì vậy dựng **chỉ mục postings ngược**
một lần offline (`--build-index`), lưu `data/interim/bm25_index.npz`:
- `term_ids` / `term_ptr` : postings của từng term
- `term_doc_ids` / `term_freqs` : (doc_id, tf×trọng số trường)
- `doc_len` : số token mỗi chunk
- `vocab_keys` / `vocab_values` : từ ↔ id

Truy vấn chỉ duyệt postings của các từ trong câu hỏi ⇒ **< 50 ms** cho
101.627 chunk.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from src.common.config import load_config, resolve_path
from src.common.logger import get_logger

logger = get_logger("src.qa.retriever")

#: Từ dừng tiếng Việt + tiếng Anh (không dấu).
DEFAULT_STOPWORDS: frozenset[str] = frozenset({
    "cua", "va", "la", "co", "nhung", "voi", "cho", "trong", "ngoai", "khi",
    "den", "tu", "mot", "nhu", "theo", "ve", "tai", "nam", "nguoi", "vua",
    "ong", "bai", "do", "o", "bi", "de", "thi", "day", "nen", "sau", "truoc",
    "hai", "ba", "gan", "the", "vao", "ra", "len", "xuong", "phia", "giua",
    "cung", "boi", "vi", "nua", "ma", "thu", "dem", "duoi", "tren", "hay",
    "hoac", "nhieu", "it",     "cai", "moi", "cac", "co_the", "khong", "chua",
    "roi", "van", "lai", "tua", "da", "se", "dang", "lam", "noi", "thi",
    "ma", "vi", "nen", "rat", "lon", "nho", "ca", "cung", "the", "cu",
    "neu", "hay", "chi", "phai", "muon", "hoac", "noi", "dung",
    "thuoc", "ve", "giua", "khu", "toan", "bo", "phan", "nhom", "tieu",
})
#: Regex tách từ: chữ (kể cả dấu) + số.
_TOKEN_RE = re.compile(r"[0-9a-zA-ZÀ-ỹĐđ]+")


def strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt + hạ chữ thường.

    Args:
        text: Chuỗi gốc.

    Returns:
        Chuỗi đã bỏ dấu, viết thường.
    """
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFD", text)
    without_marks = "".join(
        ch for ch in decomposed if not unicodedata.combining(ch)
    )
    return without_marks.replace("đ", "d").replace("Đ", "D").lower()


def tokenize(text: str, stopwords: frozenset[str] | None = None) -> list[str]:
    """Tách câu thành token đã bỏ dấu, loại stopword.

    Args:
        text: Chuỗi gốc.
        stopwords: Tập stopword (None ⇒ `DEFAULT_STOPWORDS`).

    Returns:
        Danh sách token.
    """
    if not text:
        return []
    stop = stopwords if stopwords is not None else DEFAULT_STOPWORDS
    return [
        token
        for token in _TOKEN_RE.findall(strip_accents(text))
        if token not in stop and len(token) > 1
    ]


@dataclass
class Chunk:
    """Một chunk trong chỉ mục truy xuất.

    Attributes:
        chunk_id: Id chunk.
        doc_id: Id tài liệu.
        page_id: Page id.
        title: Tên bài.
        section: Tiêu đề mục hiện tại.
        section_path: Đường dẫn mục lồng nhau.
        text: Nội dung đoạn.
        entity_ids: Entity của đoạn.
        source_url: URL nguồn.
        para_idx: Chỉ số đoạn.
        kind: Loại đoạn.
    """

    chunk_id: str
    doc_id: str
    page_id: int
    title: str
    section: str
    section_path: str
    text: str
    entity_ids: list[str] = field(default_factory=list)
    source_url: str = ""
    para_idx: int = 0
    kind: str = "prose"

    def to_dict(self) -> dict[str, Any]:
        """Chuyển sang dict (serialize).

        Returns:
            Dict chunk.
        """
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "page_id": self.page_id,
            "title": self.title,
            "section": self.section,
            "section_path": self.section_path,
            "text": self.text,
            "entity_ids": list(self.entity_ids),
            "source_url": self.source_url,
            "para_idx": self.para_idx,
            "kind": self.kind,
        }

    def cite_label(self) -> str:
        """Nhãn hiển thị cho trích dẫn.

        Returns:
            Chuỗi nhãn, ví dụ ``"Trận Bạch Đằng > Diễn biến trận đánh"``.
        """
        if self.section_path:
            return f"{self.title} > {self.section_path}"
        return self.title


def load_chunks(
    path: Path,
    *,
    exclude_kinds: frozenset[str] | None = None,
) -> list[Chunk]:
    """Đọc `chunks.jsonl` thành danh sách `Chunk`.

    Args:
        path: Đường dẫn file.
        exclude_kinds: Các loại đoạn cần loại khỏi corpus truy xuất
            (mặc định `{"heading"}` — đoạn tiêu đề chỉ chứa tên mục, không
            có thông tin nội dung nên chỉ gây nhiễu kết quả).

    Returns:
        Danh sách chunk (thứ tự khớp dòng trong file).
    """
    skip = exclude_kinds if exclude_kinds is not None else frozenset({"heading"})
    chunks: list[Chunk] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            kind = str(record.get("kind") or "prose")
            if kind in skip:
                continue
            chunks.append(
                Chunk(
                    chunk_id=str(record.get("chunk_id") or ""),
                    doc_id=str(record.get("doc_id") or ""),
                    page_id=int(record.get("page_id") or 0),
                    title=str(record.get("title") or ""),
                    section=str(record.get("section") or ""),
                    section_path=str(record.get("section_path") or ""),
                    text=str(record.get("text") or ""),
                    entity_ids=[str(e) for e in (record.get("entity_ids") or [])],
                    source_url=str(record.get("source_url") or ""),
                    para_idx=int(record.get("para_idx") or 0),
                    kind=kind,
                )
            )
    return chunks


class BM25Index:
    """Chỉ mục BM25 Okapi dạng postings ngược (build 1 lần, truy vấn nhanh).

    Attributes:
        k1: Tham số saturation.
        b: Tham số length normalization.
        vocab: Từ → term id.
        doc_len: Số token mỗi chunk.
        term_ptr: Con trỏ postings (`term_ptr[i]..term_ptr[i+1]`).
        term_doc_ids: Doc id của mỗi posting.
        term_freqs: Tf đã nhân trọng số trường.
        idf: IDF theo term id.
        n_docs: Số chunk.
        avg_len: Độ dài trung bình.
    """

    def __init__(
        self,
        vocab: dict[str, int],
        doc_len: Any,
        term_ptr: Any,
        term_doc_ids: Any,
        term_freqs: Any,
        idf: Any,
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        """Khởi tạo chỉ mục.

        Args:
            vocab: Map từ → term id.
            doc_len: Mảng độ dài mỗi doc.
            term_ptr: Con trỏ postings theo term.
            term_doc_ids: Doc id của mỗi posting.
            term_freqs: Tf đã nhân trọng số trường.
            idf: IDF theo term id.
            k1: Tham số `k1`.
            b: Tham số `b`.
        """
        self.vocab = vocab
        self.doc_len = doc_len
        self.term_ptr = term_ptr
        self.term_doc_ids = term_doc_ids
        self.term_freqs = term_freqs
        self.idf = idf
        self.k1 = k1
        self.b = b
        self.n_docs = int(len(doc_len))
        self.avg_len = float(sum(doc_len) / self.n_docs) if self.n_docs else 0.0

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------

    @classmethod
    def build(
        cls,
        chunks: list[Chunk],
        *,
        field_weights: dict[str, int] | None = None,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> "BM25Index":
        """Dựng chỉ mục từ danh sách chunk.

        Args:
            chunks: Danh sách chunk.
            field_weights: Trọng số trường (`title`/`section`/`body`).
            k1: Tham số `k1`.
            b: Tham số `b`.

        Returns:
            Chỉ mục đã dựng.
        """
        import numpy as np

        weights = field_weights or {"title": 3, "section": 2, "body": 1}
        vocab: dict[str, int] = {}
        postings: dict[int, list[tuple[int, float]]] = {}
        doc_len = np.zeros(len(chunks), dtype=np.float32)

        for index, chunk in enumerate(chunks):
            title_tokens = tokenize(chunk.title)
            section_tokens = tokenize(chunk.section_path or chunk.section)
            body_tokens = tokenize(chunk.text)
            counts: dict[int, float] = {}
            for tokens, field_name in (
                (title_tokens, "title"),
                (section_tokens, "section"),
                (body_tokens, "body"),
            ):
                weight = float(weights.get(field_name, 1))
                for token in tokens:
                    term_id = vocab.get(token)
                    if term_id is None:
                        term_id = len(vocab)
                        vocab[token] = term_id
                    counts[term_id] = counts.get(term_id, 0.0) + weight
            doc_len[index] = float(
                len(title_tokens) + len(section_tokens) + len(body_tokens)
            )
            for term_id, freq in counts.items():
                postings.setdefault(term_id, []).append((index, freq))

        term_ptr = [0]
        term_doc_ids: list[int] = []
        term_freqs: list[float] = []
        idf_values = np.zeros(len(vocab), dtype=np.float32)
        n_docs = len(chunks)
        for term_id in range(len(vocab)):
            entries = postings.get(term_id, [])
            doc_ids = np.asarray([doc for doc, _ in entries], dtype=np.int32)
            freqs = np.asarray([freq for _, freq in entries], dtype=np.float32)
            term_doc_ids.append(doc_ids)
            term_freqs.append(freqs)
            df = len(entries)
            idf_values[term_id] = math.log(
                1.0 + (n_docs - df + 0.5) / (df + 0.5)
            )
            term_ptr.append(term_ptr[-1] + df)

        logger.info(
            "BM25 index: %d chunk × %d từ vựng, %d posting",
            len(chunks), len(vocab), term_ptr[-1],
        )
        return cls(
            vocab=vocab,
            doc_len=doc_len,
            term_ptr=np.asarray(term_ptr, dtype=np.int64),
            term_doc_ids=term_doc_ids,
            term_freqs=term_freqs,
            idf=idf_values,
            k1=k1,
            b=b,
        )

    # ------------------------------------------------------------------
    # Save / load
    # ------------------------------------------------------------------

    def save(self, path: Path, meta_path: Path) -> None:
        """Lưu chỉ mục + metadata xuống đĩa.

        Args:
            path: Đường dẫn `.npz`.
            meta_path: Đường dẫn metadata `.json`.
        """
        import numpy as np

        path.parent.mkdir(parents=True, exist_ok=True)
        flat_doc_ids = np.concatenate(self.term_doc_ids) if self.term_doc_ids else np.zeros(0, np.int32)
        flat_freqs = np.concatenate(self.term_freqs) if self.term_freqs else np.zeros(0, np.float32)
        offsets = np.zeros(len(self.term_doc_ids) + 1, dtype=np.int64)
        for index, docs in enumerate(self.term_doc_ids):
            offsets[index + 1] = offsets[index] + len(docs)
        np.savez_compressed(
            path,
            term_ptr=np.asarray(self.term_ptr, dtype=np.int64),
            offsets=offsets,
            flat_doc_ids=flat_doc_ids,
            flat_freqs=flat_freqs,
            doc_len=np.asarray(self.doc_len, dtype=np.float32),
            idf=np.asarray(self.idf, dtype=np.float32),
            vocab_keys=np.asarray(list(self.vocab.keys()), dtype=object),
            vocab_values=np.asarray(list(self.vocab.values()), dtype=np.int32),
            k1=np.asarray([self.k1], dtype=np.float32),
            b=np.asarray([self.b], dtype=np.float32),
        )
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps(
                {
                    "_meta": {
                        "phase": 14,
                        "mo_ta": "Chỉ mục BM25 postings ngược cho truy xuất chunk",
                        "n_docs": self.n_docs,
                        "vocab_size": len(self.vocab),
                        "k1": self.k1,
                        "b": self.b,
                        "avg_len": round(self.avg_len, 3),
                        "ngay_do": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    },
                    "n_docs": self.n_docs,
                    "vocab_size": len(self.vocab),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        logger.info("Ghi %s + %s", path, meta_path)

    @classmethod
    def load(
        cls,
        path: Path,
        *,
        k1: float | None = None,
        b: float | None = None,
    ) -> "BM25Index":
        """Nạp chỉ mục từ đĩa.

        Args:
            path: Đường dẫn `.npz`.
            k1: Ghi đè `k1`.
            b: Ghi đè `b`.

        Returns:
            Chỉ mục.
        """
        import numpy as np

        with np.load(path, allow_pickle=True) as data:
            keys = list(data["vocab_keys"])
            values = list(data["vocab_values"])
            vocab = {str(k): int(v) for k, v in zip(keys, values)}
            offsets = data["offsets"]
            flat_doc_ids = data["flat_doc_ids"]
            flat_freqs = data["flat_freqs"]
            term_doc_ids = [
                flat_doc_ids[offsets[i] : offsets[i + 1]] for i in range(len(offsets) - 1)
            ]
            term_freqs = [
                flat_freqs[offsets[i] : offsets[i + 1]] for i in range(len(offsets) - 1)
            ]
            k1_value = float(k1 if k1 is not None else data["k1"][0])
            b_value = float(b if b is not None else data["b"][0])
            return cls(
                vocab=vocab,
                doc_len=data["doc_len"],
                term_ptr=data["term_ptr"],
                term_doc_ids=term_doc_ids,
                term_freqs=term_freqs,
                idf=data["idf"],
                k1=k1_value,
                b=b_value,
            )

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    def search(self, query_tokens: Iterable[str], top_k: int = 50) -> list[tuple[int, float]]:
        """Truy vấn BM25 (công thức Okapi chuẩn).

        Args:
            query_tokens: Token của câu hỏi.
            top_k: Số kết quả trả về.

        Returns:
            Danh sách `(chunk_index, score)` giảm dần theo điểm.
        """
        import numpy as np

        scores = np.zeros(self.n_docs, dtype=np.float32)
        avg_len = self.avg_len or 1.0
        seen: set[int] = set()
        for token in query_tokens:
            term_id = self.vocab.get(token)
            if term_id is None or term_id in seen:
                continue
            seen.add(term_id)
            doc_ids = self.term_doc_ids[term_id]
            if doc_ids is None or len(doc_ids) == 0:
                continue
            freqs = self.term_freqs[term_id]
            lengths = self.doc_len[doc_ids]
            denominator = freqs + self.k1 * (
                1.0 - self.b + self.b * lengths / avg_len
            )
            contribution = (
                self.idf[term_id] * (freqs * (self.k1 + 1.0)) / denominator
            )
            scores[doc_ids] += contribution
        if not scores.any():
            return []
        count = min(top_k, self.n_docs)
        top = np.argpartition(-scores, count - 1)[:count]
        top = top[np.argsort(-scores[top])]
        return [(int(i), float(scores[i])) for i in top if scores[i] > 0.0]


@dataclass
class RetrievedChunk:
    """Chunk đã truy xuất + điểm số.

    Attributes:
        chunk: Nội dung chunk.
        index: Chỉ số trong corpus.
        rrf_score: Điểm RRF cuối cùng.
        bm25_rank: Hạng của nhánh BM25 (None nếu không có).
        dense_rank: Hạng của nhánh dense (None nếu không có).
        bm25_score: Điểm BM25 thô.
        dense_score: Điểm cosine thô.
    """

    chunk: Chunk
    index: int
    rrf_score: float = 0.0
    title_boost: float = 1.0
    bm25_rank: int | None = None
    dense_rank: int | None = None
    bm25_score: float = 0.0
    dense_score: float = 0.0

    @property
    def score(self) -> float:
        """Điểm cuối cùng dùng để xếp hạng (RRF × boost tiêu đề).

        Returns:
            Điểm quyết định thứ tự.
        """
        return self.rrf_score * self.title_boost

    def to_dict(self) -> dict[str, Any]:
        """Chuyển sang dict (serialize).

        Returns:
            Dict kết quả truy xuất.
        """
        return {
            "chunk_id": self.chunk.chunk_id,
            "doc_id": self.chunk.doc_id,
            "title": self.chunk.title,
            "section": self.chunk.section,
            "section_path": self.chunk.section_path,
            "text": self.chunk.text,
            "source_url": self.chunk.source_url,
            "entity_ids": list(self.chunk.entity_ids),
            "rrf_score": round(self.rrf_score, 6),
            "title_boost": round(self.title_boost, 3),
            "bm25_rank": self.bm25_rank,
            "dense_rank": self.dense_rank,
            "bm25_score": round(self.bm25_score, 4),
            "dense_score": round(self.dense_score, 4),
        }


class Retriever:
    """Tầng truy xuất dùng chung cho arm A và arm B.

    Attributes:
        chunks: Danh sách chunk.
        bm25: Chỉ mục BM25.
        embeddings: Ma trận float32 `[N, dim]` (None nếu tắt dense).
        config: Cấu hình lấy từ `configs/retrieval.yaml`.
        _model: Mô hình dense (lazy load).
        _tokenizer: Tokenizer dense (lazy load).
    """

    def __init__(
        self,
        chunks: list[Chunk],
        bm25: BM25Index,
        *,
        embeddings: Any | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        """Khởi tạo retriever.

        Args:
            chunks: Danh sách chunk.
            bm25: Chỉ mục BM25.
            embeddings: Ma trận embedding (float32).
            config: Cấu hình retrieval.
        """
        self.chunks = chunks
        self.bm25 = bm25
        self.embeddings = embeddings
        self.config = config or {}
        self._model: Any | None = None
        self._tokenizer: Any | None = None
        #: Index chunk theo `(doc_id, section_path)` — dùng cho parent
        #: expansion (D-122). Lazy build.
        self._parent_index: dict[tuple[str, str], list[int]] | None = None
        #: Index `tiêu đề chuẩn hoá` → tập `doc_id` — dùng suy ra bài neo
        #: (Phase 22). Lazy build.
        self._title_index: dict[str, set[str]] | None = None

    # ------------------------------------------------------------------
    # Load
    # ------------------------------------------------------------------

    @classmethod
    def load(cls, config_path: str | Path = "configs/retrieval.yaml") -> "Retriever":
        """Nạp retriever từ cấu hình + artifact trên đĩa.

        Args:
            config_path: Đường dẫn cấu hình.

        Returns:
            `Retriever` đã sẵn sàng.
        """
        import numpy as np

        config = load_config(resolve_path(config_path))
        retrieval = config.get("retrieval") or {}
        chunking = config.get("chunking") or {}
        embedding = config.get("embedding") or {}

        chunks = load_chunks(
            resolve_path(chunking.get("chunks", "data/interim/chunks.jsonl"))
        )
        logger.info("Nạp %d chunk", len(chunks))

        bm25_cfg = retrieval.get("bm25") or {}
        bm25 = BM25Index.load(
            resolve_path(bm25_cfg.get("index", "data/interim/bm25_index.npz")),
            k1=float(bm25_cfg.get("k1", 1.5)),
            b=float(bm25_cfg.get("b", 0.75)),
        )

        embeddings = None
        dense_cfg = retrieval.get("dense") or {}
        if dense_cfg.get("enabled", True):
            emb_path = resolve_path(
                embedding.get("out", "data/interim/chunk_embeddings.npy")
            )
            if emb_path.exists():
                embeddings = np.load(emb_path).astype(np.float32)
                logger.info("Nạp embedding %s", embeddings.shape)
            else:
                logger.warning("Không có %s — tắt nhánh dense", emb_path)

        return cls(chunks, bm25, embeddings=embeddings, config=config)

    # ------------------------------------------------------------------
    # Dense
    # ------------------------------------------------------------------

    def _ensure_dense_model(self) -> None:
        """Lazy-load mô hình dense (chỉ khi cần truy vấn)."""
        if self._model is not None:
            return
        import torch
        from transformers import AutoModel, AutoTokenizer

        embedding_cfg = self.config.get("embedding") or {}
        model_name = str(embedding_cfg.get("model"))
        torch.set_num_threads(int(embedding_cfg.get("threads", 4)))
        self._tokenizer = AutoTokenizer.from_pretrained(model_name)
        self._model = AutoModel.from_pretrained(model_name)
        self._model.eval()

    def embed_query(self, query: str) -> Any:
        """Mã hoá câu hỏi thành vector.

        Args:
            query: Câu hỏi.

        Returns:
            Vector float32 `[dim]` (đã L2 chuẩn hoá) hoặc ``None``.
        """
        if self.embeddings is None:
            return None
        import numpy as np
        import torch

        self._ensure_dense_model()
        dense_cfg = (self.config.get("retrieval") or {}).get("dense") or {}
        max_chars = int(dense_cfg.get("max_query_chars", 512))
        max_length = int((self.config.get("embedding") or {}).get("max_length", 256))
        with torch.no_grad():
            encoded = self._tokenizer(
                [query[:max_chars]],
                padding=True,
                truncation=True,
                max_length=max_length,
                return_tensors="pt",
            )
            output = self._model(**encoded)
            hidden = output.last_hidden_state
            mask = encoded["attention_mask"].unsqueeze(-1).to(hidden.dtype)
            pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
            pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
        return pooled[0].cpu().numpy().astype(np.float32)

    def dense_search(self, query: str, top_k: int = 50) -> list[tuple[int, float]]:
        """Truy vấn dense bằng cosine similarity.

        Args:
            query: Câu hỏi.
            top_k: Số kết quả.

        Returns:
            Danh sách `(index, score)`.
        """
        if self.embeddings is None:
            return []
        import numpy as np

        vector = self.embed_query(query)
        if vector is None:
            return []
        scores = self.embeddings @ vector
        count = min(top_k, scores.shape[0])
        top = np.argpartition(-scores, count - 1)[:count]
        top = top[np.argsort(-scores[top])]
        return [(int(i), float(scores[i])) for i in top]

    # ------------------------------------------------------------------
    # Fusion
    # ------------------------------------------------------------------

    def retrieve(
        self,
        query: str,
        *,
        top_k: int | None = None,
        candidate_k: int | None = None,
        document_order: bool = False,
    ) -> list[RetrievedChunk]:
        """Truy xuất + hợp nhất RRF.

        Args:
            query: Câu hỏi.
            top_k: Số chunk trả về (None ⇒ lấy từ cấu hình).
            candidate_k: Số candidate mỗi nhánh (None ⇒ lấy từ cấu hình).
            document_order: Sắp chunk cùng tài liệu + section theo thứ tự
                thời gian (`para_idx`) — dùng cho câu hỏi **tự sự** (Phase 21).

        Returns:
            Danh sách chunk đã sắp xếp theo điểm RRF giảm dần.
        """
        retrieval = self.config.get("retrieval") or {}
        fusion = retrieval.get("fusion") or {}
        rrf_k = int(fusion.get("k", 60))
        top_k = int(top_k or retrieval.get("top_k", 8))
        candidate_k = int(candidate_k or retrieval.get("candidate_k", 50))

        tokens = tokenize(query)
        bm25_hits = self.bm25.search(tokens, top_k=candidate_k)
        dense_hits = (
            self.dense_search(query, top_k=candidate_k)
            if (retrieval.get("dense") or {}).get("enabled", True)
            else []
        )

        merged: dict[int, RetrievedChunk] = {}
        for rank, (index, score) in enumerate(bm25_hits, start=1):
            item = merged.setdefault(
                index, RetrievedChunk(chunk=self.chunks[index], index=index)
            )
            item.bm25_rank = rank
            item.bm25_score = score
            item.rrf_score += 1.0 / (rrf_k + rank)

        for rank, (index, score) in enumerate(dense_hits, start=1):
            item = merged.setdefault(
                index, RetrievedChunk(chunk=self.chunks[index], index=index)
            )
            item.dense_rank = rank
            item.dense_score = score
            item.rrf_score += 1.0 / (rrf_k + rank)

        results = sorted(merged.values(), key=lambda item: -item.score)

        # --- Phase 19 — boost chunk thuộc bài có tiêu đề khớp câu hỏi ----
        diversity = retrieval.get("diversity") or {}
        query_tokens = set(tokens)
        self._apply_score_adjustments(results, diversity, query_tokens)

        min_score = float(fusion.get("min_rrf_score", 0.005))
        floor_ratio = float(fusion.get("relative_score_floor", 0.35))
        results = [item for item in results if item.score >= min_score]
        if results:
            floor = results[0].score * floor_ratio
            results = [item for item in results if item.score >= floor]
        # --- Phase 19 — cap chunk/section + chunk/doc (đa dạng ngữ cảnh) ---
        results = self._apply_diversity(results, diversity, top_k=top_k)
        # D-122: **mở rộng ngữ cảnh cha** (parent expansion).
        parent_cfg = retrieval.get("parent_expansion") or {}
        if parent_cfg.get("enabled", False):
            results = self._expand_parents(results, parent_cfg)
        # Phase 21 — sắp lại theo **thứ tự thời gian** trong cùng
        # (doc_id, section) ⇒ LLM dựng được trình tự diễn biến.
        if document_order:
            results = sort_by_document_order(results)
        return results

    #: Token **không đặc trưng** trong tiêu đề bài lịch sử Việt Nam.
    #:
    #: Vì sao cần?
    #: -----------
    #: Đo được (`q0113`): token `"trận"` xuất hiện trong **hầu hết** tiêu đề
    #: bài lịch sử ("Trận Bô Cô", "Trận Đại đồn Chí Hòa", "Trận Cửa Việt"…)
    #: ⇒ nếu coi là token đặc trưng thì **mọi** bài khác bị coi "trùng chủ đề"
    #: ⇒ loại oan (vd "Nhà Hậu Trần" bị loại vì có "Trận").
    #:
    #: ⇒ Loại các token **không mang tính định danh** khỏi so sánh trùng chủ đề.
    GENERIC_TITLE_TOKENS: frozenset[str] = frozenset({
        "tran",
        "chi",
        "tranh",
        "khoi",
        "nghia",
        "le",
        "dai",
        "thanh",
        "nam",
        "gioi",
        "giai",
        "nhan",
        "phong",
        "hanh",
        "thoi",
        "cu",
        "thuoc",
        "do",
        "kinh",
        "viet",
        "nam",
    })

    @staticmethod
    def filter_anchor_docs(
        results: list[RetrievedChunk],
        anchor_doc_ids: set[str],
        *,
        max_off_anchor: int = 2,
        drop_same_topic: bool = True,
    ) -> list[RetrievedChunk]:
        """Lọc chunk **ngoài bài neo** (Phase 22) — hậu kỳ truy xuất.
        Vì sao tách khỏi `retrieve()`?
        --------------------------
        Cơ chế này **không** thuộc "truy xuất" mà thuộc "chọn ngữ cảnh" ⇒
        tách ra để **áp dụng cho cả 3 arm** (A, B, B−) ⇒ so sánh A vs B vẫn
        **công bằng** (khác biệt chỉ còn là KG) — đúng nguyên tắc đã dùng
        cho `parent_expansion` (D-122).

        Vì sao cần?
        ----------
        Đo được (Phase 21): **121/652** chunk văn bản (18,6%) trong context
        narrative thuộc bài **khác** bài bằng chứng ⇒ ảnh hưởng **21/60** câu.
        Ví dụ `q0085` — câu hỏi về "Khởi nghĩa Thái Nguyên" nhưng context có
        **5 chunk** của bài "Trưng Trắc" ⇒ LLM đọc nhầm diễn biến của sự kiện
        khác ⇒ judge chấm sai.

        Vì sao **không** cắt tuyệt đối (`max_off_anchor = 0`)?
        --------------------------------------------
        Đo được: **1/60** câu (`q0059` — "Nam Kỳ khởi nghĩa") có chunk bài
        khác **hợp lệ** ⇒ cắt tuyệt đối có nguy cơ **mất dữ kiện**.

        ⇒ Giữ tối đa `max_off_anchor` khối ngoài bài neo, **và** bỏ bài ngoài
        đó nếu nó **trùng chủ đề** với bài neo (cùng token đặc trưng) — vì
        bài trùng chủ đề là nguồn nhiễu lớn nhất (vd "Chiến tranh Việt – Chiêm
        (1446)" lọt vào câu hỏi về "Chiến tranh Việt – Chiêm (1069)").

        Đo được (mô phỏng offline trên 60 câu narrative):
        `max_off_anchor=2` + bỏ bài trùng chủ đề ⇒ `off_doc_text_ratio`
        **18,56% → 5,01%**, đồng thời **giữ nguyên 531/531** chunk bài bằng
        chứng (không mất dữ kiện nào).

        Args:
            results: Chunk đã truy xuất.
            anchor_doc_ids: Tập bài neo.
            max_off_anchor: Số khối ngoài bài neo được giữ tối đa.
            drop_same_topic: Bỏ bài ngoài bài neo **trùng chủ đề** bài neo.

        Returns:
            Danh sách chunk sau khi lọc (giữ nguyên thứ tự).
        """
        anchors = {str(doc) for doc in anchor_doc_ids}
        if not anchors:
            return results
        present_anchors = {
            item.chunk.doc_id for item in results if item.chunk.doc_id in anchors
        }
        if not present_anchors:
            # ⚠️ **Guard quan trọng** (đo được ở `q0113`).
            #
            # Bài neo **được suy ra** từ tên trong câu hỏi nhưng **không có**
            # trong kết quả truy xuất ⇒ bộ lọc sẽ loại **mọi** chunk (vì
            # không chunk nào thuộc bài neo) ⇒ mất sạch dữ kiện.
            #
            # Vd `q0113` ("Kể lại diễn biến Trận Bô Cô"): bài neo =
            # `doc_3235800` nhưng truy xuất chỉ trả về `doc_234371`
            # ("Trận Đại đồn Chí Hòa") + "Nhà Hậu Trần" ⇒ lọc ⇒ context còn
            # 2 chunk **sai sự kiện** ⇒ LLM trả "Không có trong dữ liệu"
            # (`not_in_data` 3/60 ⇒ **vượt** G22-7).
            #
            # ⇒ Bài neo **không có mặt** ⇒ **không lọc** ⇒ giữ nguyên context
            # như trước khi áp cơ chế này (an toàn: không mất dữ liệu).
            return results
        anchor_tokens: set[str] = set()
        for item in results:
            if item.chunk.doc_id in present_anchors:
                anchor_tokens |= Retriever._significant_tokens(item.chunk.title)
        out: list[RetrievedChunk] = []
        off_anchor = 0
        for item in results:
            if item.chunk.doc_id in anchors:
                out.append(item)
                continue
            if drop_same_topic:
                title_tokens = Retriever._significant_tokens(item.chunk.title)
                if title_tokens & anchor_tokens:
                    # Bài **trùng chủ đề** với bài neo ⇒ nhiễu ⇒ bỏ.
                    continue
            if off_anchor < max_off_anchor:
                out.append(item)
                off_anchor += 1
        return out

    @staticmethod
    def _significant_tokens(title: str) -> set[str]:
        """Token **đặc trưng** của tiêu đề (dùng so sánh trùng chủ đề).

        Vì sao cần danh sách token "chung"?
        ---------------------------
        Đo được (`q0113`): token `"trận"` xuất hiện trong **hầu hết** tiêu đề
        bài lịch sử Việt Nam ("Trận Bô Cô", "Trận Đại đồn Chí Hòa", "Trận Cửa
        Việt"…) ⇒ nếu coi nó là token đặc trưng thì **mọi** bài khác bị coi là
        "trùng chủ đề" ⇒ loại oan (vd "Nhà Hậu Trần" bị loại vì "Trận").

        ⇒ Loại các token **không đặc trưng** của bài lịch sử Việt Nam.

        Args:
            title: Tiêu đề bài.

        Returns:
            Tập token đã bỏ dấu, bỏ stopword, độ dài ≥ 3.
        """
        return {
            token
            for token in tokenize(title or "")
            if len(token) >= 3 and token not in Retriever.GENERIC_TITLE_TOKENS
        }

    def infer_anchor_docs(self, names: Iterable[str]) -> set[str]:
        """Suy ra **tập bài neo** từ tên thực thể đã liên kết (Phase 22).

        Vì sao cần?
        ----------
        Đo được (Phase 22, 60 câu narrative): bài neo = bài mà **tên bài** xuất
        hiện trong câu hỏi ⇒ khớp bài bằng chứng **59/60** câu.

        ⇒ Dùng `canonical_name` của entity đã link (tức tên bài Wikipedia)
        ⇒ tra index `title → doc_id` ⇒ tập bài neo.

        Args:
            names: Tên thực thể (canonical name) cần tra.

        Returns:
            Tập `doc_id` bài neo (rỗng nếu không tra được).
        """
        wanted = {self._normalize_title(name) for name in names if name}
        wanted.discard("")
        if not wanted:
            return set()
        if self._title_index is None:
            self._title_index: dict[str, set[str]] = {}
            for chunk in self.chunks:
                key = self._normalize_title(chunk.title)
                if not key:
                    continue
                self._title_index.setdefault(key, set()).add(chunk.doc_id)
        out: set[str] = set()
        for name in wanted:
            out |= self._title_index.get(name, set())
        return out

    @staticmethod
    def _normalize_title(title: str) -> str:
        """Chuẩn hoá tiêu đề để so khớp (bỏ dấu, hạ chữ, gộp khoảng trắng).

        Args:
            title: Tiêu đề gốc.

        Returns:
            Chuỗi đã chuẩn hoá.
        """
        return " ".join(strip_accents(title or "").split())

    # ------------------------------------------------------------------
    # Chèn bài neo (Phase 25)
    # ------------------------------------------------------------------

    def anchor_chunks(
        self,
        anchor_doc_ids: set[str],
        *,
        limit: int = 3,
        total_limit: int | None = None,
    ) -> list[Chunk]:
        """Lấy chunk **đầu tiên** của mỗi bài neo (Phase 25).

        Vì sao cần?
        -----------
        Đo được (offline, 246 câu): với câu hỏi dạng *"X là ai?"*, BM25 kéo về
        bài **trùng tên** — "Nguyễn Hữu Thí" → bài "Nguyễn Hữu Chỉnh",
        "Trùng Quang Đế" → bài "Quang Trung" — dù entity linking **đúng** và
        bài neo **có trong corpus**. ⇒ `gold_doc_hit` của `multi_turn` chỉ
        **24/58**.

        ⇒ Chèn thẳng chunk đầu bài neo vào context ⇒ `multi_turn`
        **58/58**, `relational` 43/58 → 47/58, `narrative` 59/60 → 60/60.

        Vì sao lấy chunk **đầu** bài?
        --------------------------
        Chunk mở đầu bài chứa phần giới thiệu — nơi thường có câu trả lời
        "X là ai / X là vua nhà nào". Đo được: xếp chunk bài neo theo **điểm
        BM25** **tệ hơn** nhiều (`multi_turn` 20/58 so với 40/58 khi lấy
        theo thứ tự `para_idx`).

        Args:
            anchor_doc_ids: Tập `doc_id` bài neo (từ `infer_anchor_docs`).
            limit: Số chunk tối đa **mỗi bài neo** (theo thứ tự `para_idx`).
            total_limit: Số chunk tối đa **tổng cộng** (None = không giới hạn).

        Returns:
            Danh sách chunk bài neo (mỗi bài neo đứng đầu danh sách, chunk
            trong bài xếp theo `para_idx` tăng dần).
        """
        if not anchor_doc_ids or limit <= 0:
            return []
        wanted = set(anchor_doc_ids)
        by_doc: dict[str, list[Chunk]] = {}
        for chunk in self.chunks:
            if chunk.doc_id in wanted:
                by_doc.setdefault(chunk.doc_id, []).append(chunk)
        out: list[Chunk] = []
        for doc_id in sorted(by_doc):
            chunks = sorted(by_doc[doc_id], key=lambda c: (c.para_idx, c.chunk_id))
            out.extend(chunks[:limit])
            if total_limit is not None and len(out) >= total_limit:
                break
        if total_limit is not None:
            out = out[:total_limit]
        return out

    def inject_anchor_chunks(
        self,
        results: list[RetrievedChunk],
        anchor_doc_ids: set[str],
        *,
        limit: int = 3,
        total_limit: int | None = None,
        position: str = "head",
    ) -> list[RetrievedChunk]:
        """Chen chunk bai neo vao danh sach chunk da truy xuat (Phase 25).

        ⚠️ **Không** làm mất chunk nào đã có ⇒ không gây hồi quy (đo được:
        `gold_doc_hit` không giảm ở bất kỳ nhóm nào).

        Args:
            results: Chunk đã truy xuất (sắp theo điểm giảm dần).
            anchor_doc_ids: Tập `doc_id` bài neo.
            limit: Số chunk tối đa **mỗi bài neo**.
            total_limit: Số chunk tối đa **tổng cộng** (None = không giới hạn).
            position: `"head"` (đầu) hoặc `"tail"` (cuối).

        Returns:
            Danh sách chunk mới (không sửa input).
        """
        if not anchor_doc_ids or limit <= 0:
            return list(results)
        have = {getattr(item.chunk, "chunk_id", "") for item in results}
        extra: list[RetrievedChunk] = []
        for chunk in self.anchor_chunks(
            anchor_doc_ids, limit=limit, total_limit=total_limit
        ):
            if chunk.chunk_id in have:
                continue
            have.add(chunk.chunk_id)
            extra.append(RetrievedChunk(chunk=chunk, index=-1))
        if not extra:
            return list(results)
        if position == "tail":
            return list(results) + extra
        return extra + list(results)

    # ------------------------------------------------------------------
    # Diversity (Phase 19)
    # ------------------------------------------------------------------

    #: Các section **nhiễu** (không mang nội dung trả lời) — bài Wikipedia
    #: tiếng Việt hay có "Xem thêm", "Tham khảo", "Liên kết", "Tài liệu"…
    #: Chúng lặp tên bài ⇒ BM25 (title×3) đẩy chúng lên top ⇒ chiếm chỗ
    #: của chunk narrative thật sự.
    NOISE_SECTION_TOKENS = frozenset(
        {
            "xem them",
            "tham khao",
            "lien ket",
            "tai lieu",
            "chu thich",
            "nguon",
            "xuat ban",
            "ghi chu",
            "thu vien",
            "ban tin",
            "the loai",
            "chu de",
            "ban do",
        }
    )

    def _apply_score_adjustments(
        self,
        results: list[RetrievedChunk],
        diversity: dict[str, Any],
        query_tokens: set[str],
    ) -> None:
        """Điều chỉnh điểm RRF theo tiêu đề / section / nhiễu (Phase 19).

        Ba cơ chế (tất cả cấu hình được, không hard-code):

        1. **title_boost** — chunk thuộc bài mà **tiêu đề khớp câu hỏi** được
           nhân điểm ⇒ ưu tiên đúng bài (vd. hỏi về "Đỗ Khuyển" ⇒ chunk bài
           "Đỗ Khuyển").
        2. **section_boost** — chunk nằm ở **section có tên khớp câu hỏi**
           (vd. câu "Kể lại **diễn biến** X" ⇒ section "Diễn biến").
        3. **noise_penalty** — chunk ở section **nhiễu** ("Xem thêm",
           "Tham khảo", "Liên kết"…) bị giảm điểm ⇒ không chiếm chỗ.

        Args:
            results: Danh sách chunk (được sửa tại chỗ).
            diversity: Cấu hình ``retrieval.diversity``.
            query_tokens: Tập token của câu hỏi.
        """
        title_boost = float(diversity.get("title_boost", 0.0))
        section_boost = float(diversity.get("section_boost", 0.0))
        noise_penalty = float(diversity.get("noise_penalty", 0.0))
        if title_boost <= 0.0 and section_boost <= 0.0 and noise_penalty <= 0.0:
            return

        min_title_tokens = int(diversity.get("title_boost_min_tokens", 2))
        mode = str(diversity.get("title_boost_mode", "subset"))
        for item in results:
            if title_boost > 0.0 and self._title_matches(
                item.chunk.title,
                query_tokens,
                mode=mode,
                min_tokens=min_title_tokens,
            ):
                item.title_boost *= 1.0 + title_boost
            if section_boost > 0.0 and self._section_matches(
                item.chunk, query_tokens
            ):
                item.title_boost *= 1.0 + section_boost
            if noise_penalty > 0.0 and self._is_noise_section(item.chunk):
                item.title_boost *= max(0.0, 1.0 - noise_penalty)
        results.sort(key=lambda item: -item.score)

    @classmethod
    def _is_noise_section(cls, chunk: Chunk) -> bool:
        """Chunk nằm ở section nhiễu không?

        Args:
            chunk: Chunk cần kiểm tra.

        Returns:
            ``True`` nếu section là loại nhiễu.
        """
        path = (chunk.section_path or chunk.section or "")
        if not path:
            return False
        parts = [
            p.strip()
            for p in strip_accents(path).lower().split(">")
            if p.strip()
        ]
        if not parts:
            return False
        leaf = parts[-1]
        if leaf in cls.NOISE_SECTION_TOKENS:
            return True
        # "Liên kết > Tài liệu" ⇒ mọi phần tử đều là nhiễu ⇒ nhiễu.
        return all(p in cls.NOISE_SECTION_TOKENS for p in parts)

    @staticmethod
    def _section_matches(chunk: Chunk, query_tokens: set[str]) -> bool:
        """Section của chunk có **tên khớp** câu hỏi không?

        Args:
            chunk: Chunk cần kiểm tra.
            query_tokens: Tập token của câu hỏi.

        Returns:
            ``True`` nếu tên section (hoặc phần cuối của đường dẫn section)
            xuất hiện trong câu hỏi.
        """
        path = chunk.section_path or chunk.section or ""
        if not path:
            return False
        parts = [p.strip() for p in path.split(">") if p.strip()]
        if not parts:
            return False
        leaf_tokens = set(tokenize(parts[-1]))
        if not leaf_tokens:
            return False
        return leaf_tokens.issubset(query_tokens)

    @staticmethod
    def _title_matches(
        title: str,
        query_tokens: set[str],
        *,
        mode: str = "subset",
        min_tokens: int = 2,
    ) -> bool:
        """Kiểm tra tiêu đề bài có khớp câu hỏi hay không.

        Args:
            title: Tiêu đề bài.
            query_tokens: Tập token của câu hỏi.
            mode: ``"subset"`` ⇒ tiêu đề phải ⊆ token câu hỏi;
                ``"overlap"`` ⇒ chỉ cần ≥1 token tiêu đề có trong câu hỏi.
            min_tokens: Số token tối thiểu của tiêu đề để được xét.

        Returns:
            ``True`` nếu tiêu đề khớp.
        """
        title_tokens = set(tokenize(title or ""))
        if len(title_tokens) < max(1, min_tokens):
            return False
        if mode == "overlap":
            return bool(title_tokens & query_tokens)
        return title_tokens.issubset(query_tokens)

    def _apply_diversity(
        self,
        results: list[RetrievedChunk],
        diversity: dict[str, Any],
        *,
        top_k: int,
    ) -> list[RetrievedChunk]:
        """Giới hạn số chunk mỗi section / mỗi bài.

        Vì sao cần?
        ----------
        BM25 cộng trọng số ``title`` (×3) cho **mọi chunk của cùng bài** ⇒
        các chunk kiểu "Di tích lịch sử" (lặp tên bài trong body) chiếm
        chỗ trong top-k, đẩy chunk narrative thật sự ra ngoài. Đo trên 60 câu
        narrative: trung bình 3,25 chunk/section ⇒ 14/60 câu mất gold section.

        Args:
            results: Chunk đã xếp hạng (điểm giảm dần).
            diversity: Cấu hình ``retrieval.diversity``.
            top_k: Số chunk tối đa.

        Returns:
            Danh sách chunk sau khi áp cap.
        """
        max_section = int(diversity.get("max_chunks_per_section", 0) or 0)
        max_doc = int(diversity.get("max_chunks_per_doc", 0) or 0)
        if max_section <= 0 and max_doc <= 0:
            return results[:top_k]

        per_section: dict[tuple[str, str], int] = {}
        per_doc: dict[str, int] = {}
        out: list[RetrievedChunk] = []
        for item in results:
            section_key = (
                item.chunk.doc_id,
                item.chunk.section_path or item.chunk.section or "",
            )
            if max_section > 0 and per_section.get(section_key, 0) >= max_section:
                continue
            if max_doc > 0 and per_doc.get(item.chunk.doc_id, 0) >= max_doc:
                continue
            per_section[section_key] = per_section.get(section_key, 0) + 1
            per_doc[item.chunk.doc_id] = per_doc.get(item.chunk.doc_id, 0) + 1
            out.append(item)
            if len(out) >= top_k:
                break
        return out

    # ------------------------------------------------------------------
    # Parent expansion (D-122)
    # ------------------------------------------------------------------

    def _expand_parents(
        self,
        results: list[RetrievedChunk],
        cfg: dict[str, Any],
    ) -> list[RetrievedChunk]:
        """Bổ sung **chunk cha** (cùng `doc_id` + `section`) cho mỗi chunk.

        Vì sao cần?
        ----------
        Chunk trong corpus **rất nhỏ**: độ dài trung vị chỉ **248 ký tự**,
        20% chunk dưới 100 ký tự, 42% dưới 200 ký tự. Hệ quả trực tiếp với
        câu hỏi **diễn biến**:

        - RAG thuần truy xuất được các mảnh rời rạc ("Giao Chỉ (nay là miền
          Bắc Việt Nam…)") mà **không** có mốc thời gian ⇒ LLM không dựng
          được trình tự ⇒ trả "Không có trong dữ liệu";
        - LLM cần **cả một section** ("Diễn biến", "Kết quả") để kể lại
          câu chuyện.

        ⇒ Ta bổ sung các chunk **cùng `section`** của chunk đã truy xuất
        (đã có sẵn trong corpus) để context có **mạch hồi chuyện** liền mạch.

        Đây là sửa ở **tầng truy xuất** ⇒ áp dụng cho **cả hai arm** ⇒
        so sánh A vs B vẫn công bằng (khác biệt chỉ còn là KG).

        Args:
            results: Chunk đã truy xuất.
            cfg: Cấu hình `retrieval.parent_expansion`.

        Returns:
            Danh sách chunk đã mở rộng (giữ nguyên thứ tự, chunk cha đi sau
            chunk con để trích dẫn `[n]` không đổi).
        """
        max_siblings = int(cfg.get("max_siblings", 6))
        max_chars = int(cfg.get("max_parent_chars", 2400))
        max_total = int(cfg.get("max_total_parents", 10))
        if max_siblings <= 0:
            return results

        # Index chunk theo (doc_id, section_path) để tìm anh em.
        if self._parent_index is None:
            self._parent_index: dict[tuple[str, str], list[int]] = {}
            for index, chunk in enumerate(self.chunks):
                key = (chunk.doc_id, chunk.section_path or chunk.section or "")
                self._parent_index.setdefault(key, []).append(index)

        out: list[RetrievedChunk] = []
        parents: list[RetrievedChunk] = []
        # Phase 21 — `seen` phải chứa **toàn bộ** chunk hit gốc ngay từ đầu.
        #
        # Vì sao?
        # --------
        # Bản cũ khởi tạo `seen = set()` rồi mới `seen.add(...)` **trong vòng
        # lặp** ⇒ một chunk hit gốc nằm **sau** trong danh sách `results` có
        # thể đã bị thêm vào `parents` (vì là anh em của chunk hit gốc đứng
        # trước nó) ⇒ chunk đó xuất hiện **2 lần** trong context.
        #
        # Đo được (Phase 21, 60 câu narrative): **23/60 câu** có chunk trùng
        # lặp (24 lần) ⇒ lãng phí ngân sách context và làm LLM đọc lại cùng
        # một đoạn.
        seen: set[str] = {item.chunk.chunk_id for item in results}
        for item in results:
            out.append(item)
            key = (item.chunk.doc_id, item.chunk.section_path or item.chunk.section or "")
            siblings = self._parent_index.get(key) or []
            if len(siblings) <= 1:
                continue
            # Chỉ lấy chunk **liền kề** (trước/sau) để giữ trình tự.
            position = siblings.index(item.index) if item.index in siblings else -1
            if position < 0:
                continue
            used_chars = len(item.chunk.text)
            for offset in range(1, max_siblings + 1):
                for neighbour in (position - offset, position + offset):
                    if neighbour < 0 or neighbour >= len(siblings):
                        continue
                    sibling = self.chunks[siblings[neighbour]]
                    if sibling.chunk_id in seen:
                        continue
                    if used_chars + len(sibling.text) > max_chars:
                        continue
                    seen.add(sibling.chunk_id)
                    used_chars += len(sibling.text)
                    parents.append(
                        RetrievedChunk(
                            chunk=sibling,
                            index=siblings[neighbour],
                            rrf_score=item.rrf_score * 0.5,
                        )
                    )
                    if len(parents) >= max_total:
                        return out + parents
        # **Chunk hit gốc luôn trước** ⇒ chúng không bị đẩy ra khỏi ngân sách
        # context bởi phần mở rộng (đo được: trước khi sửa, 6 chunk "Hán – Nam
        # Việt" đúng bị chiếm chỗ bởi chunk anh em của bài "Hán–Việt (42–43)").
        return out + parents


def sort_by_document_order(
    results: list[RetrievedChunk],
) -> list[RetrievedChunk]:
    """Sắp lại chunk **cùng tài liệu + section** theo thứ tự thời gian.

    Vì sao cần (Phase 21)?
    ---------------------
    Context dựng theo **thứ tự điểm truy xuất** (RRF) ⇒ các đoạn của cùng
    một mục "Diễn biến" bị xếp lung tung theo điểm khớp từ khoá. LLM đọc
    vậy **không dựng được trình tự** ⇒ dễ trả lời "Không có trong dữ liệu"
    dù context có đủ dữ kiện.

    Đo được (Phase 21, 60 câu narrative): **60/60 câu** có ít nhất một cặp
    chunk nghịch thứ tự, tổng **236 cặp**. Ví dụ `q0073` (Chiến tranh Việt –
    Chiêm 1446) đọc theo thứ tự context là:

    ```
    Tháng 12/1445 → Tháng 4/1445 → Tháng 4/1445 → Tháng giêng/1446 → Tháng 5/1444
    ```

    trong khi đúng ra phải là "Tháng 5/1444 → Tháng 4/1445 → Tháng 12/1445 →
    Tháng giêng/1446".

    ⇒ Hàm này **giữ nguyên thứ tự giữa các tài liệu** (bài nào đứng trước
    vẫn đứng trước) và chỉ sắp lại **bên trong** mỗi cặp
    `(doc_id, section_path)`.

    Args:
        results: Chunk đã truy xuất.

    Returns:
        Danh sách đã sắp lại (không mutate danh sách gốc).
    """
    # Gom theo (doc_id, section_path) — giữ thứ tự xuất hiện của nhóm.
    groups: dict[tuple[str, str], list[RetrievedChunk]] = {}
    order: list[tuple[str, str]] = []
    for item in results:
        key = (
            item.chunk.doc_id,
            item.chunk.section_path or item.chunk.section or "",
        )
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(item)

    out: list[RetrievedChunk] = []
    for key in order:
        out.extend(sorted(groups[key], key=lambda item: item.chunk.para_idx))
    return out


def build_context(
    results: list[RetrievedChunk],
    *,
    char_budget: int = 12000,
    document_order: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    """Dựng chuỗi context + danh sách trích dẫn.

    Args:
        results: Chunk đã truy xuất.
        char_budget: Ngân sách ký tự cho context.
        document_order: Sắp chunk cùng tài liệu + section theo thứ tự thời
            gian (`para_idx`) trước khi dựng context (Phase 21).

    Returns:
        Tuple `(context_text, citations)`.
    """
    if document_order:
        results = sort_by_document_order(results)
    blocks: list[str] = []
    citations: list[dict[str, Any]] = []
    used = 0
    seen_chunks: set[str] = set()
    for item in results:
        # Phase 21 — bỏ chunk đã xuất hiện (phòng vệ tầng cuối).
        if item.chunk.chunk_id in seen_chunks:
            continue
        seen_chunks.add(item.chunk.chunk_id)
        # Số `[n]` chạy liên tục — đánh số **sau khi** lọc trùng lặp.
        position = len(citations) + 1
        citations.append(
            {
                "n": position,
                "chunk_id": item.chunk.chunk_id,
                "doc_id": item.chunk.doc_id,
                "title": item.chunk.title,
                "section": item.chunk.section_path or item.chunk.section,
                "source_url": item.chunk.source_url,
                "rrf_score": round(item.rrf_score, 6),
            }
        )
        header = f"[{position}] {item.chunk.cite_label()}"
        block = f"{header}\n{item.chunk.text}"
        if blocks and used + len(block) > char_budget:
            break
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks), citations


def main() -> int:
    """Điểm vào CLI: build index hoặc truy vấn thử.

    Returns:
        Mã thoát (0 = thành công).
    """
    parser = argparse.ArgumentParser(
        description="Chỉ mục BM25 + truy xuất RRF (Phase 14 — bước 3)."
    )
    parser.add_argument("--config", default="configs/retrieval.yaml")
    parser.add_argument("--build-index", action="store_true", help="Dựng/lưu chỉ mục BM25.")
    parser.add_argument("--query", default=None, help="Truy vấn thử và in kết quả.")
    parser.add_argument("--top-k", type=int, default=None)
    args = parser.parse_args()

    config = load_config(resolve_path(args.config))
    chunking = config.get("chunking") or {}
    bm25_cfg = (config.get("retrieval") or {}).get("bm25") or {}

    if args.build_index:
        chunks = load_chunks(
            resolve_path(chunking.get("chunks", "data/interim/chunks.jsonl"))
        )
        index = BM25Index.build(
            chunks,
            field_weights={
                str(k): int(v)
                for k, v in (bm25_cfg.get("field_weights") or {}).items()
            },
            k1=float(bm25_cfg.get("k1", 1.5)),
            b=float(bm25_cfg.get("b", 0.75)),
        )
        index.save(
            resolve_path(bm25_cfg.get("index", "data/interim/bm25_index.npz")),
            resolve_path(
                bm25_cfg.get("index_meta", "data/interim/bm25_index_meta.json")
            ),
        )
        return 0

    retriever = Retriever.load(args.config)
    if args.query:
        started = time.time()
        results = retriever.retrieve(args.query, top_k=args.top_k)
        elapsed = (time.time() - started) * 1000
        print(f"\n=== {args.query} — {len(results)} chunk — {elapsed:.0f} ms ===")
        for item in results:
            print(
                f"  rrf={item.rrf_score:.4f} bm25={item.bm25_rank} "
                f"dense={item.dense_rank} | {item.chunk.title} > {item.chunk.section_path}"
            )
            print(f"      {item.chunk.text[:140]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
