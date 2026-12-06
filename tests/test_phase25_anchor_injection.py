"""Phase 25 - test cho co chon bai neo theo entity vao context.

Boi canh
---------
Phase 24 do duoc (offline, 246 cau): voi cau hoi dang "X la ai?", BM25 ke ve
bai **trung ten** ("Nguyen Huu Thi" -> bai "Nguyen Huu Chinh") du entity
linking dung 100% va bai neo co trong corpus => `gold_doc_hit` cua
`multi_turn` chi 24/58.

=> Giai phap: inject chunk dau cua bai neo (theo `para_idx`) vao context.

Nguyen tac kiem thu
--------------------
- `anchor_chunks()` thuan, khong I/O.
- Chi lay chunk dau moi bai neo, xep theo `para_idx` tang dan.
- `inject_anchor_chunks()` KHONG lam mat chunk da co.
"""

from __future__ import annotations

from src.qa.retriever import Chunk, Retriever, RetrievedChunk


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _make_chunk(
    index: int,
    title: str,
    text: str,
    doc_id: str | None = None,
    para_idx: int = 0,
) -> Chunk:
    """Tao chunk test.

    Args:
        index: Chi so.
        title: Ten bai.
        text: Noi dung.
        doc_id: Id bai (None => `doc_{index}`).
        para_idx: Chi so doan.

    Returns:
        Chunk.
    """
    return Chunk(
        chunk_id=f"chunk_{index}",
        doc_id=doc_id or f"doc_{index}",
        page_id=index,
        title=title,
        section="",
        section_path="",
        text=text,
        source_url=f"https://vi.wikipedia.org/wiki/{index}",
        para_idx=para_idx,
    )


class _FakeBM25:
    """BM25 gia - tra ve thu tu chunk da cho."""

    def __init__(self, indices: list[int]) -> None:
        """Khoi tao.

        Args:
            indices: Cac chi so chunk, theo thu tu hang.
        """
        self._indices = indices

    def search(self, tokens: list[str], top_k: int = 50) -> list[tuple[int, float]]:
        """Tra ve hit gia.

        Args:
            tokens: Token truy van (bo qua).
            top_k: So ket qua toi da.

        Returns:
            Danh sach `(index, score)`.
        """
        total = len(self._indices)
        return [
            (index, float(total - rank))
            for rank, index in enumerate(self._indices[:top_k])
        ]


def _make_retriever(chunks: list[Chunk], indices: list[int]) -> Retriever:
    """Dung retriever gia (khong dense, khong parent expansion).

    Args:
        chunks: Danh sach chunk.
        indices: Thu tu BM25 hit.

    Returns:
        `Retriever`.
    """
    config = {
        "retrieval": {
            "top_k": 8,
            "candidate_k": 50,
            "fusion": {"k": 60, "min_rrf_score": 0.0, "relative_score_floor": 0.0},
            "dense": {"enabled": False},
            "parent_expansion": {"enabled": False},
            "diversity": {
                "max_chunks_per_section": 2,
                "max_chunks_per_doc": 5,
                "title_boost": 0.0,
                "section_boost": 0.0,
                "noise_penalty": 0.0,
            },
        }
    }
    return Retriever(chunks, _FakeBM25(indices), embeddings=None, config=config)


# ---------------------------------------------------------------------------
# G1 - anchor_chunks()
# ---------------------------------------------------------------------------


def test_anchor_chunks_returns_first_chunk_of_each_anchor_doc() -> None:
    """Phai lay chunk DAU cua moi bai neo (khong phai chunk diem BM25 cao nhat)."""
    chunks = [
        _make_chunk(0, "A", "A lead", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "A", "A body", doc_id="doc_a", para_idx=1),
        _make_chunk(2, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [1])
    out = retriever.anchor_chunks({"doc_a", "doc_b"}, limit=1)
    assert len(out) == 2
    texts = sorted(c.text for c in out)
    assert texts == ["A lead", "B lead"]


def test_anchor_chunks_orders_by_para_idx() -> None:
    """Chunk trong cung bai neo phai xep theo `para_idx` tang dan."""
    chunks = [
        _make_chunk(0, "A", "p2", doc_id="doc_a", para_idx=2),
        _make_chunk(1, "A", "p0", doc_id="doc_a", para_idx=0),
        _make_chunk(2, "A", "p1", doc_id="doc_a", para_idx=1),
    ]
    retriever = _make_retriever(chunks, [0])
    out = retriever.anchor_chunks({"doc_a"}, limit=3)
    assert [c.text for c in out] == ["p0", "p1", "p2"]


def test_anchor_chunks_respects_limit_per_doc() -> None:
    """`limit` la gioi han chunk MOI bai neo."""
    chunks = [
        _make_chunk(i, "A", f"p{i}", doc_id="doc_a", para_idx=i) for i in range(5)
    ]
    retriever = _make_retriever(chunks, [0])
    out = retriever.anchor_chunks({"doc_a"}, limit=2)
    assert len(out) == 2


def test_anchor_chunks_empty_input_returns_empty() -> None:
    """Khong co bai neo => tra ve rong, khong loi."""
    chunks = [_make_chunk(0, "A", "x", doc_id="doc_a")]
    retriever = _make_retriever(chunks, [0])
    assert retriever.anchor_chunks(set(), limit=3) == []
    assert retriever.anchor_chunks({"doc_a"}, limit=0) == []


def test_anchor_chunks_ignores_unknown_doc_ids() -> None:
    """Bai neo khong ton tai trong corpus => bo qua."""
    chunks = [_make_chunk(0, "A", "x", doc_id="doc_a")]
    retriever = _make_retriever(chunks, [0])
    assert retriever.anchor_chunks({"doc_zzz"}, limit=3) == []


def test_anchor_chunks_total_limit_caps_overall() -> None:
    """`total_limit` gioi han TONG so chunk."""
    chunks = [
        _make_chunk(0, "A", "a0", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "A", "a1", doc_id="doc_a", para_idx=1),
        _make_chunk(2, "B", "b0", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    out = retriever.anchor_chunks({"doc_a", "doc_b"}, limit=2, total_limit=2)
    assert len(out) == 2


# ---------------------------------------------------------------------------
# G2 - inject_anchor_chunks()
# ---------------------------------------------------------------------------


def _retrieved(chunk: Chunk, index: int) -> RetrievedChunk:
    """Dung RetrievedChunk gia.

    Args:
        chunk: Chunk.
        index: Chi so.

    Returns:
        RetrievedChunk.
    """
    return RetrievedChunk(chunk=chunk, index=index)


def test_inject_adds_anchor_chunk_without_dropping_existing() -> None:
    """Chen bai neo KHONG duoc lam mat chunk da co (G25-1)."""
    chunks = [
        _make_chunk(0, "A", "A lead", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "A", "A body", doc_id="doc_a", para_idx=1),
        _make_chunk(2, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [1])
    base = [_retrieved(chunks[1], 1)]
    out = retriever.inject_anchor_chunks(base, {"doc_b"}, limit=1, position="head")
    assert len(out) == 2
    assert out[0].chunk.text == "B lead"
    assert out[1].chunk.text == "A body"


def test_inject_head_puts_anchor_first() -> None:
    """`position='head'` => chunk bai neo len dau danh sach."""
    chunks = [
        _make_chunk(0, "A", "A lead", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[0], 0)]
    out = retriever.inject_anchor_chunks(base, {"doc_b"}, limit=1, position="head")
    assert out[0].chunk.doc_id == "doc_b"


def test_inject_tail_puts_anchor_last() -> None:
    """`position='tail'` => chunk bai neo xep cuoi."""
    chunks = [
        _make_chunk(0, "A", "A lead", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[0], 0)]
    out = retriever.inject_anchor_chunks(base, {"doc_b"}, limit=1, position="tail")
    assert out[-1].chunk.doc_id == "doc_b"


def test_inject_does_not_duplicate_existing_chunk() -> None:
    """Chunk bai neo da co trong ket qua => khong chen lai."""
    chunks = [
        _make_chunk(0, "A", "A lead", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[1], 1)]
    out = retriever.inject_anchor_chunks(base, {"doc_b"}, limit=1, position="head")
    assert len(out) == 1


def test_inject_without_anchor_returns_same_list() -> None:
    """Khong co bai neo => tra ve nguyen danh sach cu."""
    chunks = [_make_chunk(0, "A", "A lead", doc_id="doc_a", para_idx=0)]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[0], 0)]
    out = retriever.inject_anchor_chunks(base, set(), limit=3)
    assert len(out) == 1
    assert out[0].chunk.doc_id == "doc_a"


def test_inject_does_not_mutate_input() -> None:
    """Danh sach input phai duoc giu nguyen."""
    chunks = [
        _make_chunk(0, "A", "A lead", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[0], 0)]
    retriever.inject_anchor_chunks(base, {"doc_b"}, limit=1, position="head")
    assert len(base) == 1


# ---------------------------------------------------------------------------
# G3 - suy ra bai neo qua entity linking (offline, dung corpus that)
# ---------------------------------------------------------------------------


def test_infer_anchor_docs_then_anchor_chunks_end_to_end() -> None:
    """`infer_anchor_docs` + `anchor_chunks` phai lay dung bai theo ten."""
    chunks = [
        _make_chunk(0, "Nguyen Huu Thi", "lead", doc_id="doc_thi", para_idx=0),
        _make_chunk(1, "Nguyen Huu Chinh", "lead", doc_id="doc_chinh", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [1])
    docs = retriever.infer_anchor_docs(["Nguyen Huu Thi"])
    assert docs == {"doc_thi"}
    out = retriever.anchor_chunks(docs, limit=1)
    assert len(out) == 1
    assert out[0].title == "Nguyen Huu Thi"


# ---------------------------------------------------------------------------
# G4 - module dung chung `apply_anchor_injection` (cong bang A vs B vs B-)
# ---------------------------------------------------------------------------


def _anchor_cfg(**overrides: object) -> dict[str, object]:
    """Dung config `anchor_filter` mac dinh cua Phase 25.

    Args:
        **overrides: Gia de ghi de.

    Returns:
        Dict config.
    """
    cfg: dict[str, object] = {
        "enabled": True,
        "max_off_anchor": 2,
        "drop_same_topic": True,
        "inject_anchor_chunks": True,
        "inject_anchor_chunks_limit": 3,
        "inject_anchor_chunks_all_intents": True,
        "inject_anchor_chunks_position": "head",
    }
    cfg.update(overrides)
    return cfg


def test_apply_anchor_injection_injects_anchor_chunk() -> None:
    """Phai chen chunk bai neo vao context."""
    from src.qa.anchor_injection import apply_anchor_injection

    chunks = [
        _make_chunk(0, "A", "A body", doc_id="doc_a", para_idx=1),
        _make_chunk(1, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[0], 0)]
    results, stats = apply_anchor_injection(
        retriever,
        base,
        ["B"],
        {"anchor_filter": _anchor_cfg()},
        is_narrative=False,
    )
    assert stats["injected"] == 1
    assert stats["anchor_docs"] == 1
    assert results[0].chunk.doc_id == "doc_b"


def test_apply_anchor_injection_without_linked_names_keeps_context() -> None:
    """Khong link duoc entity => KHONG chen (bao ve hanh abstain - G25-3)."""
    from src.qa.anchor_injection import apply_anchor_injection

    chunks = [
        _make_chunk(0, "A", "A body", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[0], 0)]
    results, stats = apply_anchor_injection(
        retriever,
        base,
        [],
        {"anchor_filter": _anchor_cfg()},
        is_narrative=False,
    )
    assert stats["injected"] == 0
    assert stats["anchor_docs"] == 0
    assert len(results) == 1


def test_apply_anchor_injection_disabled_does_nothing() -> None:
    """`enabled=False` => khong chen gi."""
    from src.qa.anchor_injection import apply_anchor_injection

    chunks = [
        _make_chunk(0, "A", "A body", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[0], 0)]
    results, stats = apply_anchor_injection(
        retriever,
        base,
        ["B"],
        {"anchor_filter": _anchor_cfg(enabled=False)},
        is_narrative=False,
    )
    assert stats["injected"] == 0
    assert len(results) == 1


def test_apply_anchor_injection_can_skip_non_narrative_intents() -> None:
    """`inject_anchor_chunks_all_intents=False` => chi narrative duoc chen."""
    from src.qa.anchor_injection import apply_anchor_injection

    chunks = [
        _make_chunk(0, "A", "A body", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "B", "B lead", doc_id="doc_b", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0])
    base = [_retrieved(chunks[0], 0)]
    results, stats = apply_anchor_injection(
        retriever,
        base,
        ["B"],
        {"anchor_filter": _anchor_cfg(inject_anchor_chunks_all_intents=False)},
        is_narrative=False,
    )
    assert stats["injected"] == 0
    assert len(results) == 1


def test_apply_anchor_injection_filters_off_anchor_for_narrative() -> None:
    """Nhom narrative van loc chunk ngoai bai neo nhu Phase 22."""
    from src.qa.anchor_injection import apply_anchor_injection

    chunks = [
        _make_chunk(0, "A", "A body", doc_id="doc_a", para_idx=0),
        _make_chunk(1, "C", "C body", doc_id="doc_c", para_idx=0),
    ]
    retriever = _make_retriever(chunks, [0, 1])
    base = [_retrieved(chunks[0], 0), _retrieved(chunks[1], 1)]
    _results, stats = apply_anchor_injection(
        retriever,
        base,
        ["A"],
        {"anchor_filter": _anchor_cfg()},
        is_narrative=True,
    )
    assert stats["filtered"] is True
    assert stats["anchor_docs"] == 1


