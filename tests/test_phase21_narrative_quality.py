"""Phase 21 — test cho các sửa đổi ở tầng truy xuất / fusion / sinh.

Bối cảnh
---------
Phase 21 sửa 3 tầng:

1. `src/qa/retriever.py` — khử chunk trùng lặp + sắp chunk cùng tài liệu +
   section theo **thứ tự thời gian** (`para_idx`).
2. `src/qa/fusion.py` — câu hỏi tự sự (`narrative`) dùng ngân sách KG riêng
   (15%) và giữ tối thiểu 70% cho văn bản.
3. `src/qa/rag_answer.py` + `src/qa/hybrid.py` — retry "không có" bằng lời
   nhắc riêng cho câu hỏi tự sự + cờ `abstain_with_evidence`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest


@dataclass
class _Chunk:
    """Chunk giả (chỉ cần các trường `build_context` dùng)."""

    chunk_id: str = "chunk_1"
    doc_id: str = "doc_1"
    title: str = "Bài"
    section: str = "Diễn biến"
    section_path: str = "Diễn biến"
    text: str = "Nội dung đoạn."
    para_idx: int = 0
    source_url: str = ""

    def cite_label(self) -> str:
        """Nhãn hiển thị.

        Returns:
            Nhãn dạng ``<title> > <section>``.
        """
        if self.section:
            return f"{self.title} > {self.section}"
        return self.title


@dataclass
class _Retrieved:
    """Wrapper chunk + điểm (tương đương `RetrievedChunk`)."""

    chunk: _Chunk
    index: int = 0
    rrf_score: float = 1.0

    @property
    def score(self) -> float:
        """Điểm.

        Returns:
            Điểm RRF.
        """
        return self.rrf_score


class TestSortByDocumentOrder:
    """Sắp chunk theo thứ tự thời gian (Phase 21)."""

    def test_sorts_chunks_within_same_doc_and_section(self) -> None:
        """Chunk cùng (doc, section) phải tăng dần theo `para_idx`."""
        from src.qa.retriever import sort_by_document_order

        items = [
            _Retrieved(_Chunk(chunk_id="c3", para_idx=3)),
            _Retrieved(_Chunk(chunk_id="c1", para_idx=1)),
            _Retrieved(_Chunk(chunk_id="c2", para_idx=2)),
        ]
        out = sort_by_document_order(items)
        assert [item.chunk.chunk_id for item in out] == ["c1", "c2", "c3"]

    def test_keeps_order_between_documents(self) -> None:
        """Thứ tự **giữa các bài** phải giữ nguyên (chỉ sắp trong nhóm)."""
        from src.qa.retriever import sort_by_document_order

        items = [
            _Retrieved(_Chunk(chunk_id="b2", doc_id="docB", para_idx=2)),
            _Retrieved(_Chunk(chunk_id="a2", doc_id="docA", para_idx=2)),
            _Retrieved(_Chunk(chunk_id="b1", doc_id="docB", para_idx=1)),
            _Retrieved(_Chunk(chunk_id="a1", doc_id="docA", para_idx=1)),
        ]
        out = sort_by_document_order(items)
        assert [item.chunk.chunk_id for item in out] == ["b1", "b2", "a1", "a2"]


class TestBuildContext:
    """Dựng context (Phase 21)."""

    def test_removes_duplicate_chunks(self) -> None:
        """Chunk lặp chỉ xuất hiện 1 lần trong context."""
        from src.qa.retriever import build_context

        items = [
            _Retrieved(_Chunk(chunk_id="c1")),
            _Retrieved(_Chunk(chunk_id="c1")),
            _Retrieved(_Chunk(chunk_id="c2")),
        ]
        context, citations = build_context(items)
        assert len(citations) == 2
        assert context.count("[1]") == 1
        assert context.count("[2]") == 1

    def test_citation_numbers_are_consecutive(self) -> None:
        """Số `[n]` phải liên tục (không lỗ hổng sau khi lọc trùng lặp)."""
        from src.qa.retriever import build_context

        items = [
            _Retrieved(_Chunk(chunk_id="c1")),
            _Retrieved(_Chunk(chunk_id="c1")),
            _Retrieved(_Chunk(chunk_id="c2")),
        ]
        _context, citations = build_context(items)
        assert [c["n"] for c in citations] == [1, 2]

    def test_document_order_flag_sorts_context(self) -> None:
        """`document_order=True` ⇒ context theo thứ tự thời gian."""
        from src.qa.retriever import build_context

        items = [
            _Retrieved(_Chunk(chunk_id="c3", para_idx=3, text="ba")),
            _Retrieved(_Chunk(chunk_id="c1", para_idx=1, text="mot")),
        ]
        context, _citations = build_context(items, document_order=True)
        assert context.index("mot") < context.index("ba")


class TestNarrativeIntentRule:
    """Rule phân loại câu hỏi tự sự (tất định, không gọi LLM)."""

    def test_detects_narrative(self) -> None:
        """Câu hỏi "kể lại diễn biến" là câu hỏi tự sự."""
        from src.qa.intent import is_narrative_question

        assert is_narrative_question("Kể lại diễn biến Chiến tranh Việt – Chiêm (1446).")
        assert is_narrative_question("Mô tả cuộc khởi nghĩa Lam Sơn")

    def test_relational_is_not_narrative(self) -> None:
        """Câu hỏi quan hệ **không** phải câu hỏi tự sự."""
        from src.qa.intent import is_narrative_question

        assert not is_narrative_question("Ai là cha của Nguyễn Phúc Ưng Dự?")
        assert not is_narrative_question("Trần Hưng Đạo mất năm nào?")


class TestFusionBudget:
    """Ngân sách context cho câu hỏi tự sự (Phase 21)."""

    def _intent(self, name: str) -> Any:
        """Dựng `IntentResult` giả.

        Args:
            name: Tên ý định.

        Returns:
            `IntentResult`.
        """
        from src.qa.intent import IntentResult

        return IntentResult(
            intent=name,
            confidence=0.9,
            source="rule",
            signals=[],
        )

    def test_narrative_uses_smaller_kg_budget(self) -> None:
        """Câu hỏi tự sự ⇒ KG chiếm ít ngân sách hơn câu hỏi quan hệ."""
        from src.qa.fusion import (
            KG_BUDGET_RATIO,
            KG_BUDGET_RATIO_NARRATIVE,
        )

        assert KG_BUDGET_RATIO_NARRATIVE < KG_BUDGET_RATIO

    def test_narrative_min_text_ratio_is_high(self) -> None:
        """Câu hỏi tự sự ⇒ giữ tối thiểu 70% ngân sách cho văn bản."""
        from src.qa.fusion import MIN_TEXT_RATIO, MIN_TEXT_RATIO_NARRATIVE

        assert MIN_TEXT_RATIO_NARRATIVE > MIN_TEXT_RATIO
        assert MIN_TEXT_RATIO_NARRATIVE >= 0.70


class TestCitedContextAvailable:
    """Cờ `abstain_with_evidence` (Phase 21)."""

    def test_context_with_evidence_is_detected(self) -> None:
        """Context có 2 khối văn bản có nội dung ⇒ coi là có bằng chứng."""
        from src.qa.rag_answer import cited_context_available

        context = (
            "[1] Bài > Diễn biến\n" + "Tháng 5 năm 1444 cuộc chiến bắt đầu. " * 3
            + "\n\n[2] Bài > Kết quả\n" + "Quân Đại Việt bắt được vua Bí Cai. " * 3
        )
        assert cited_context_available(context) is True

    def test_empty_context_has_no_evidence(self) -> None:
        """Context rỗng ⇒ không có bằng chứng."""
        from src.qa.rag_answer import cited_context_available

        assert cited_context_available("") is False

    def test_noise_only_context_has_no_evidence(self) -> None:
        """Context chỉ có mục nhiễu ⇒ không có bằng chứng dùng được."""
        from src.qa.rag_answer import cited_context_available

        context = (
            "[1] Bài > Tham khảo\n" + "Trần Trọng Kim, Việt Nam sử lược. " * 3
            + "\n\n[2] Bài > Xem thêm\n" + "Xem thêm bài khác. " * 3
        )
        assert cited_context_available(context) is False


class TestNarrativeKgShare:
    """Tỷ lệ KG trong context câu hỏi tự sự (D-166)."""

    def _fused(self) -> object:
        """Dựng context đã fusion cho câu hỏi tự sự.

        Returns:
            `FusedContext`.
        """
        from src.qa.fusion import fuse
        from src.qa.graph_context import GraphContext
        from src.qa.intent import classify_by_rule
        from src.qa.retriever import Chunk, RetrievedChunk

        edges = [
            {
                "relation": "chi_huy_tran",
                "source_name": "A" * 40,
                "target_name": "B" * 40,
                "evidence_sentence": "E" * 120,
                "source_url": "https://vi.wikipedia.org/wiki/" + "x" * 60,
            }
            for _ in range(10)
        ]
        # Phase 22 — quy tắc F3: mọi đầu cạnh phải có trong **văn bản** ⇒
        # text của chunk phải chứa tên cạnh, nếu không cạnh bị loại (đúng
        # hành vi production).
        names = " ".join(
            {edges[0]["source_name"], edges[0]["target_name"]}
        )
        chunks = [
            Chunk(
                chunk_id=f"c{index}",
                doc_id="d1",
                page_id=1,
                title="T",
                section="Diễn biến",
                section_path="Diễn biến",
                text=names + " " + "x" * 300,
                para_idx=index,
            )
            for index in range(8)
        ]
        results = [
            RetrievedChunk(chunk=chunk, index=index, rrf_score=1.0)
            for index, chunk in enumerate(chunks)
        ]
        intent = classify_by_rule("Kể lại diễn biến Trận Bạch Đằng.")
        return fuse(
            intent=intent,
            text_results=results,
            graph=GraphContext(edges=edges),
            char_budget=12000,
        )

    def test_kg_share_within_budget(self) -> None:
        """KG phải chiếm ≤ 20% ngữ cảnh thực tế của câu hỏi tự sự."""
        from src.qa.fusion import KG_BUDGET_RATIO_NARRATIVE

        fused = self._fused()
        text = fused.to_text()
        heading = "### DỮ LIỆU ĐỒ THỊ (Knowledge Graph)"
        index = text.find(heading)
        assert index > 0, "Phải có phần KG trong context"
        share = (len(text) - index) / len(text)
        assert share <= 0.20, f"KG chiếm {share:.2%} > 20%"
        assert share <= KG_BUDGET_RATIO_NARRATIVE / (1 - KG_BUDGET_RATIO_NARRATIVE) + 0.05

    def test_text_blocks_are_preserved(self) -> None:
        """Cap KG **không** được loại bớt khối văn bản."""
        fused = self._fused()
        assert len(fused.text_blocks) == 8


class TestNarrativeRetrySuffix:
    """Lời nhắc riêng cho câu hỏi tự sự (Phase 21)."""

    def test_suffix_exists_and_mentions_order(self) -> None:
        """Lời nhắc narrative phải nhắc **thứ tự** và cấu trúc câu trả lời."""
        from src.qa.rag_answer import NARRATIVE_RETRY_SUFFIX

        assert "thứ tự" in NARRATIVE_RETRY_SUFFIX
        assert "Bối cảnh" in NARRATIVE_RETRY_SUFFIX
        assert "Diễn biến" in NARRATIVE_RETRY_SUFFIX
        assert "{no_data}" in NARRATIVE_RETRY_SUFFIX


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("A", True),
        ("B", True),
        ("B-", True),
    ],
)
def test_no_data_retry_budget_is_two(name: str, expected: bool) -> None:
    """Ngân sách retry "không có" = 2 (Phase 21) cho mọi arm."""
    from src.common.config import load_config, resolve_path

    config = load_config(resolve_path("configs/retrieval.yaml"))
    value = int((config.get("generation") or {}).get("max_no_data_retry", 0))
    assert (value == 2) is expected
