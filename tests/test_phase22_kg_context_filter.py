"""Phase 22 — test cho bộ lọc KG theo ngữ cảnh + lọc chunk ngoài bài neo.

Bối cảnh
---------
Phase 21 đạt 8/9 Gate; Gate duy nhất chưa đạt là **G21-9: faithfulness
arm B ≥ 1,90** (thực tế **1,828**).

Chẩn đoán (đo offline trên `data/eval/eval_phase21b_checkpoint.jsonl`):

| Sự kiện | Số liệu |
|---|---|
| Câu narrative có KG trong context | 50/60 |
| Tổng cạnh KG | 157 |
| **Câu trích dẫn ≥ 1 khối KG** | **45/50 (90%)** |
| Cạnh KG có ≥ 1 đầu **không có trong văn bản** | **90/157 (57,3%)** |
| Cạnh KG là **tên file/ảnh** | 4/157 |
| Chunk văn bản thuộc **bài khác** bài bằng chứng | 121/652 (18,6%) |

⇒ Cần: (1) lọc cạnh KG theo ngữ cảnh, (2) lọc chunk ngoài bài neo.

Phát hiện quan trọng (đo được, không phải giả định)
---------------------------------------------------
Giả thuyết ban đầu của Phase 22: *"chỉ tên **sự kiện** phải có trong văn
bản"*. **Sai.** Đo thực nghiệm trên 60 câu narrative:

| Nhóm câu | faith=0 | faith=1 | faith=2 |
|---|---|---|---|
| Mọi cạnh KG đều có **cả 2 đầu** trong văn bản | 0 | 0 | **7/7** |
| Có **≥ 1 cạnh KG lạc đề** | 1 | 3 | 9 |

⇒ 4/4 câu bị trừ điểm đều là nhóm "có cạnh lạc đề" ⇒ F3 áp dụng cho **cả hai
đầu** (khớp định nghĩa Gate G22-1: "≥ 1 đầu không có trong văn bản").

Nguyên tắc kiểm thử
--------------------
- Bộ lọc **thuần**, không I/O ⇒ test được **không cần Neo4j**.
- Bộ lọc chỉ bật cho intent `narrative` ⇒ `relational`/`multi_hop` **không
  đổi hành vi** (bảo hiểm Gate G22-10).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _edge(
    source: str,
    target: str,
    relation: str,
    **extra: Any,
) -> dict[str, Any]:
    """Dựng cạnh KG giả (đúng shape của `GraphContextBuilder`).

    Args:
        source: Tên node nguồn.
        target: Tên node đích.
        relation: Key quan hệ.
        **extra: Trường bổ sung.

    Returns:
        Dict cạnh.
    """
    edge: dict[str, Any] = {
        "source_name": source,
        "target_name": target,
        "relation": relation,
        "source_labels": [],
        "target_labels": [],
    }
    edge.update(extra)
    return edge


@dataclass
class _Chunk:
    """Chunk giả (chỉ cần các trường `fuse()` dùng)."""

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


@dataclass
class _Intent:
    """Ý định giả."""

    intent: str = "narrative"
    strategy: str = "text_first"


def _narrative_intent() -> _Intent:
    """Ý định narrative.

    Returns:
        Đối tượng ý định.
    """
    return _Intent(intent="narrative", strategy="text_first")


# ---------------------------------------------------------------------------
# F1 — tên file/ảnh
# ---------------------------------------------------------------------------


class TestFileNameRule:
    """F1 — loại tên không phải thực thể lịch sử."""

    @pytest.mark.parametrize(
        "name",
        [
            "Hình:flag of South Vietnam.svg",
            "File:Logo.png",
            "Image:abc.jpg",
            "Danh sách nhà Hồ.jpg",
            "Thư mục tư liệu.gif",
        ],
    )
    def test_detects_file_names(self, name: str) -> None:
        """Tên file/ảnh phải bị nhận diện."""
        from src.qa.context_filter import is_file_name

        assert is_file_name(name) is True

    @pytest.mark.parametrize(
        "name",
        [
            "Khởi nghĩa Thái Nguyên",
            "Lương Ngọc Quyến",
            "Payroux",
            "Mai Hắc Đế",
            "Triều Nguyễn",
        ],
    )
    def test_keeps_real_entity_names(self, name: str) -> None:
        """Tên thực thể thật phải được giữ."""
        from src.qa.context_filter import is_file_name

        assert is_file_name(name) is False

    def test_f1_drops_file_edge(self) -> None:
        """Cạnh có tên file phải bị loại (đếm đúng lý do F1)."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("Hình:flag of South Vietnam.svg", "Chiến dịch Attleboro", "tham_gia_tran"),
            _edge("Lương Ngọc Quyến", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Khởi nghĩa Thái Nguyên do Lương Ngọc Quyến chỉ huy.",
        )
        assert len(kept) == 1
        assert stats["dropped_file_name"] == 1


# ---------------------------------------------------------------------------
# F2 — quan hệ được phép
# ---------------------------------------------------------------------------


class TestRelationRule:
    """F2 — chỉ giữ quan hệ trong `NARRATIVE_RELATIONS`."""

    def test_narrative_relations_exclude_dien_ra_tai(self) -> None:
        """`dien_ra_tai` (54/157 cạnh) phải bị loại khỏi tập narrative."""
        from src.qa.graph_context import NARRATIVE_RELATIONS

        assert "dien_ra_tai" not in NARRATIVE_RELATIONS
        assert "chi_huy_tran" in NARRATIVE_RELATIONS
        assert "tham_gia_tran" in NARRATIVE_RELATIONS

    def test_f2_drops_dien_ra_tai(self) -> None:
        """Cạnh `dien_ra_tai` phải bị loại."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("Khởi nghĩa Thái Nguyên", "Thái Nguyên", "dien_ra_tai"),
            _edge(
                "Lương Ngọc Quyến",
                "Khởi nghĩa Thái Nguyên",
                "chi_huy_tran",
            ),
        ]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Khởi nghĩa Thái Nguyên do Lương Ngọc Quyến chỉ huy.",
        )
        assert len(kept) == 1
        assert kept[0]["relation"] == "chi_huy_tran"
        assert stats["dropped_relation"] == 1

    def test_keeps_chi_huy_and_tham_gia(self) -> None:
        """`chi_huy_tran` + `tham_gia_tran` phải được giữ."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("Lương Ngọc Quyến", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
            _edge("Pháp", "Trận Cửa Thuận An", "tham_gia_tran"),
        ]
        kept, _stats = filter_edges_for_question(
            edges,
            text_context=(
                "Lương Ngọc Quyến chỉ huy Khởi nghĩa Thái Nguyên, "
                "Pháp tham gia Trận Cửa Thuận An."
            ),
        )
        assert len(kept) == 2


# ---------------------------------------------------------------------------
# F3 — cả hai đầu phải có trong văn bản
# ---------------------------------------------------------------------------


class TestCorroborationRule:
    """F3 — mọi đầu cạnh phải có trong văn bản context."""

    def test_keeps_edge_whose_both_endpoints_in_text(self) -> None:
        """Cạnh có cả 2 đầu trong văn bản ⇒ giữ."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("Lương Ngọc Quyến", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Lương Ngọc Quyến chỉ huy Khởi nghĩa Thái Nguyên.",
        )
        assert len(kept) == 1
        assert stats["dropped_uncorroborated"] == 0

    def test_drops_edge_with_missing_person(self) -> None:
        """Tên người **không có** trong văn bản ⇒ loại (case `q0085`)."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("Payroux", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Khởi nghĩa Thái Nguyên do Lương Ngọc Quyến chỉ huy.",
        )
        assert kept == []
        assert stats["dropped_uncorroborated"] == 1

    def test_drops_edge_with_missing_event(self) -> None:
        """Tên sự kiện **không có** trong văn bản ⇒ loại (case `q0084`)."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge(
                "Hoàng Ngũ Phúc",
                "Trịnh – Nguyễn phân tranh",
                "chi_huy_tran",
            ),
        ]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Hoàng Ngũ Phúc tham gia cuộc phân tranh.",
        )
        assert kept == []
        assert stats["dropped_uncorroborated"] == 1

    def test_ignores_accents_and_case(self) -> None:
        """So khớp phải bỏ dấu, không phân biệt hoa thường."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("LƯƠNG NGỌC QUYẾN", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        kept, _stats = filter_edges_for_question(
            edges,
            text_context="luong ngoc quyen chỉ huy khởi nghĩa thái nguyên.",
        )
        assert len(kept) == 1

    def test_empty_text_context_keeps_edges(self) -> None:
        """Không có văn bản ⇒ **giữ** (tránh loại oan khi pipeline rỗng)."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [_edge("Payroux", "Khởi nghĩa Thái Nguyên", "chi_huy_tran")]
        kept, _stats = filter_edges_for_question(edges, text_context="")
        assert len(kept) == 1

    def test_non_event_relation_also_requires_both_endpoints(self) -> None:
        """Quan hệ phi-sự kiện (`ke_vi`) cũng cần **cả 2** đầu (case `q0094`)."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [_edge("Mai Hắc Đế", "Phùng Hưng", "ke_vi")]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Mai Hắc Đế lãnh đạo Khởi nghĩa.",
        )
        assert kept == []


class TestCoOccurrenceRule:
    """F5 — 2 đầu cạnh phải nằm trong **cùng 1 khối** văn bản."""

    def test_drops_edge_when_endpoints_in_different_blocks(self) -> None:
        """2 đầu ở 2 khối khác nhau ⇒ loại (case `q0083` — Hồ Chí Minh)."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [_edge("Hồ Chí Minh", "Hoa quân nhập Việt", "chi_huy_tran")]
        kept, stats = filter_edges_for_question(
            edges,
            text_context=(
                "Lư Hán gặp Hồ Chí Minh tại Đông Quan.\n"
                "Hoa quân nhập Việt đóng Hà Nội và các thành phố."
            ),
            text_blocks=[
                "Lư Hán gặp Hồ Chí Minh tại Đông Quan.",
                "Hoa quân nhập Việt đóng Hà Nội và các thành phố.",
            ],
        )
        assert kept == []
        assert stats["dropped_uncorroborated"] == 1

    def test_keeps_edge_when_endpoints_in_same_block(self) -> None:
        """2 đầu trong **cùng khối** ⇒ giữ."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [_edge("Raoul Salan", "Chiến dịch Thượng Lào", "chi_huy_tran")]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Tướng Raoul Salan chỉ huy Chiến dịch Thượng Lào.",
            text_blocks=["Tướng Raoul Salan chỉ huy Chiến dịch Thượng Lào."],
        )
        assert len(kept) == 1
        assert stats["dropped_uncorroborated"] == 0

    def test_no_text_blocks_falls_back_to_f3(self) -> None:
        """Không có dữ liệu khối ⇒ chỉ áp dụng F3 (không loại oan)."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [_edge("Hồ Chí Minh", "Hoa quân nhập Việt", "chi_huy_tran")]
        kept, _stats = filter_edges_for_question(
            edges,
            text_context=(
                "Lư Hán gặp Hồ Chí Minh. Hoa quân nhập Việt đóng Hà Nội."
            ),
        )
        assert len(kept) == 1


# ---------------------------------------------------------------------------
# F4 — node rác do liên kết Wikipedia
# ---------------------------------------------------------------------------


class TestLinkageArtifactRule:
    """F4 — chặn node rác ("Chuẩn đề đốc Page")."""

    def test_drops_linkage_artifact(self) -> None:
        """Cạnh có node rác phải bị loại."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge(
                "Chuẩn đề đốc Page",
                "Khởi nghĩa Thái Nguyên",
                "chi_huy_tran",
            ),
        ]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Khởi nghĩa Thái Nguyên.",
        )
        assert kept == []
        assert stats["dropped_linkage_artifact"] == 1

    def test_keeps_normal_edge(self) -> None:
        """Cạnh bình thường không bị loại nhầm."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("Lương Ngọc Quyến", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Lương Ngọc Quyến chỉ huy Khởi nghĩa Thái Nguyên.",
        )
        assert len(kept) == 1
        assert stats["dropped_linkage_artifact"] == 0


# ---------------------------------------------------------------------------
# Bộ lọc thuần + thống kê
# ---------------------------------------------------------------------------


class TestFilterIsPure:
    """Bộ lọc phải **thuần**, không I/O."""

    def test_does_not_mutate_input(self) -> None:
        """Danh sách cạnh đầu vào không bị sửa."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("Payroux", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
            _edge("Lương Ngọc Quyến", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        before = [dict(edge) for edge in edges]
        filter_edges_for_question(
            edges,
            text_context="Khởi nghĩa Thái Nguyên do Lương Ngọc Quyến chỉ huy.",
        )
        assert edges == before

    def test_stats_are_consistent(self) -> None:
        """Tổng số cạnh loại phải khớp số cạnh bị loại."""
        from src.qa.context_filter import filter_edges_for_question

        edges = [
            _edge("Hình:a.svg", "X", "chi_huy_tran"),
            _edge("X", "Y", "dien_ra_tai"),
            _edge("Payroux", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
            _edge("Lương Ngọc Quyến", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        kept, stats = filter_edges_for_question(
            edges,
            text_context="Lương Ngọc Quyến chỉ huy Khởi nghĩa Thái Nguyên.",
        )
        assert stats["kept"] == len(kept)
        assert stats["dropped_total"] == len(edges) - len(kept)


# ---------------------------------------------------------------------------
# Tích hợp vào `fuse()`
# ---------------------------------------------------------------------------


class TestFuseIntegration:
    """Bộ lọc phải được wire vào `fuse()`."""

    def test_narrative_filters_kg_edges(self) -> None:
        """Intent `narrative` ⇒ cạnh lạc đề không được đưa vào context."""
        from src.qa.fusion import fuse

        text = [
            _Retrieved(
                _Chunk(
                    chunk_id="c1",
                    text="Khởi nghĩa Thái Nguyên do Lương Ngọc Quyến chỉ huy.",
                )
            )
        ]
        graph_edges = [
            _edge("Payroux", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
            _edge("Lương Ngọc Quyến", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        fused = fuse(
            intent=_narrative_intent(),
            text_results=text,
            graph=_FakeGraph(graph_edges),
            char_budget=12000,
        )
        kg_text = " ".join(block["text"] for block in fused.kg_blocks)
        assert "Payroux" not in kg_text
        assert "Lương Ngọc Quyến" in kg_text

    def test_relational_keeps_all_edges(self) -> None:
        """Intent `relational` ⇒ **không** lọc (bảo hiểm Gate G22-10)."""
        from src.qa.fusion import fuse

        text = [
            _Retrieved(
                _Chunk(
                    chunk_id="c1",
                    text="Khởi nghĩa Thái Nguyên do Lương Ngọc Quyến chỉ huy.",
                )
            )
        ]
        graph_edges = [
            _edge("Payroux", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
            _edge("Khởi nghĩa Thái Nguyên", "Thái Nguyên", "dien_ra_tai"),
        ]
        fused = fuse(
            intent=_Intent(intent="relational", strategy="kg_first"),
            text_results=text,
            graph=_FakeGraph(graph_edges),
            char_budget=12000,
        )
        kg_text = " ".join(block["text"] for block in fused.kg_blocks)
        assert "Payroux" in kg_text

    def test_citation_numbers_are_consecutive(self) -> None:
        """Số `[n]` phải liên tục sau khi lọc."""
        from src.qa.fusion import fuse

        text = [
            _Retrieved(_Chunk(chunk_id="c1", text="Khởi nghĩa Thái Nguyên.")),
            _Retrieved(_Chunk(chunk_id="c2", text="Lương Ngọc Quyến chỉ huy.")),
        ]
        graph_edges = [
            _edge("Payroux", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
            _edge("Lương Ngọc Quyến", "Khởi nghĩa Thái Nguyên", "chi_huy_tran"),
        ]
        fused = fuse(
            intent=_narrative_intent(),
            text_results=text,
            graph=_FakeGraph(graph_edges),
            char_budget=12000,
        )
        numbers = [block["n"] for block in fused.text_blocks + fused.kg_blocks]
        assert numbers == list(range(1, len(numbers) + 1))

    def test_narrative_kg_share_within_budget(self) -> None:
        """KG share của context narrative phải ≤ 20% (Gate G22-4)."""
        from src.qa.fusion import fuse

        text = [
            _Retrieved(
                _Chunk(
                    chunk_id=f"c{i}",
                    text=("Văn bản Wikipedia dài. " * 40),
                )
            )
            for i in range(6)
        ]
        graph_edges = [
            _edge(
                f"Người {i}",
                "Khởi nghĩa Thái Nguyên",
                "chi_huy_tran",
            )
            for i in range(20)
        ]
        fused = fuse(
            intent=_narrative_intent(),
            text_results=text,
            graph=_FakeGraph(graph_edges),
            char_budget=12000,
        )
        context = fused.to_text()
        kg_len = sum(len(block["text"]) for block in fused.kg_blocks)
        assert kg_len / max(len(context), 1) <= 0.20


# ---------------------------------------------------------------------------
# Lọc chunk ngoài bài neo
# ---------------------------------------------------------------------------


class TestAnchorFilter:
    """Phase 22 — lọc chunk thuộc bài ngoài bài neo."""

    def test_keeps_anchor_doc_chunks(self) -> None:
        """Chunk của bài neo phải được giữ đầy đủ."""
        from src.qa.retriever import Retriever

        items = [
            _Retrieved(_Chunk(chunk_id=f"a{i}", doc_id="docA")) for i in range(5)
        ]
        items += [_Retrieved(_Chunk(chunk_id="b1", doc_id="docB"))]
        out = Retriever.filter_anchor_docs(
            items, {"docA"}, max_off_anchor=0, drop_same_topic=False
        )
        assert len(out) == 5
        assert all(item.chunk.doc_id == "docA" for item in out)

    def test_caps_off_anchor_chunks(self) -> None:
        """Chunk ngoài bài neo bị giới hạn còn `max_off_anchor` khối."""
        from src.qa.retriever import Retriever

        items = [
            _Retrieved(_Chunk(chunk_id="a1", doc_id="docA", title="Bài A")),
        ]
        items += [
            _Retrieved(
                _Chunk(chunk_id=f"x{i}", doc_id="docX", title=f"Bài khác {i}")
            )
            for i in range(6)
        ]
        out = Retriever.filter_anchor_docs(
            items, {"docA"}, max_off_anchor=2, drop_same_topic=False
        )
        off = [item for item in out if item.chunk.doc_id == "docX"]
        assert len(off) == 2

    def test_drops_same_topic_documents(self) -> None:
        """Bài **trùng chủ đề** với bài neo phải bị bỏ."""
        from src.qa.retriever import Retriever

        items = [
            _Retrieved(
                _Chunk(
                    chunk_id="a1",
                    doc_id="docA",
                    title="Chiến tranh Việt – Chiêm (1069)",
                )
            ),
            _Retrieved(
                _Chunk(
                    chunk_id="b1",
                    doc_id="docB",
                    title="Chiến tranh Việt – Chiêm (1446)",
                )
            ),
        ]
        out = Retriever.filter_anchor_docs(
            items, {"docA"}, max_off_anchor=2, drop_same_topic=True
        )
        assert [item.chunk.chunk_id for item in out] == ["a1"]

    def test_keeps_different_topic_document(self) -> None:
        """Bài khác chủ đề vẫn được giữ (đa dạng nguồn)."""
        from src.qa.retriever import Retriever

        items = [
            _Retrieved(
                _Chunk(chunk_id="a1", doc_id="docA", title="Khởi nghĩa Thái Nguyên")
            ),
            _Retrieved(
                _Chunk(chunk_id="b1", doc_id="docB", title="Trưng Trắc")
            ),
        ]
        out = Retriever.filter_anchor_docs(
            items, {"docA"}, max_off_anchor=2, drop_same_topic=True
        )
        assert len(out) == 2

    def test_empty_anchor_set_is_noop(self) -> None:
        """Tập neo rỗng ⇒ không lọc gì."""
        from src.qa.retriever import Retriever

        items = [_Retrieved(_Chunk(chunk_id="a1"))]
        out = Retriever.filter_anchor_docs(items, set(), max_off_anchor=0)
        assert out == items

    def test_anchor_absent_from_results_is_noop(self) -> None:
        """Bài neo **không có mặt** trong kết quả ⇒ không lọc (guard `q0113`).

        Vì sao cần?
        ----------
        `q0113` ("Kể lại diễn biến Trận Bô Cô"): bài neo `doc_3235800` được
        suy ra từ tên trong câu hỏi nhưng **truy xuất không trả về** bài đó
        ⇒ nếu lọc, **mọi** chunk đều bị loại (không chunk nào thuộc bài neo)
        ⇒ mất sạch dữ kiện ⇒ LLM trả "Không có trong dữ liệu".
        """
        from src.qa.retriever import Retriever

        items = [
            _Retrieved(_Chunk(chunk_id="x1", doc_id="docX", title="Bài X")),
            _Retrieved(_Chunk(chunk_id="x2", doc_id="docY", title="Bài Y")),
        ]
        out = Retriever.filter_anchor_docs(
            items, {"doc_3235800"}, max_off_anchor=0, drop_same_topic=True
        )
        assert len(out) == 2

    def test_partially_present_anchor_still_filters(self) -> None:
        """Bài neo **có mặt** (dù chỉ 1 chunk) ⇒ vẫn lọc bài ngoài neo."""
        from src.qa.retriever import Retriever

        items = [
            _Retrieved(_Chunk(chunk_id="a1", doc_id="docA", title="Bài A")),
            _Retrieved(_Chunk(chunk_id="x1", doc_id="docX", title="Bài X")),
        ]
        out = Retriever.filter_anchor_docs(
            items, {"docA"}, max_off_anchor=0, drop_same_topic=False
        )
        assert [item.chunk.chunk_id for item in out] == ["a1"]


class TestAnchorInference:
    """Suy ra bài neo từ tên thực thể."""

    def test_infers_doc_from_canonical_name(self) -> None:
        """Tên bài trùng canonical name ⇒ trả về `doc_id`."""
        from src.qa.retriever import Retriever

        retriever = Retriever.__new__(Retriever)
        retriever.chunks = [
            _Chunk(chunk_id="c1", doc_id="doc_1", title="Khởi nghĩa Thái Nguyên"),
            _Chunk(chunk_id="c2", doc_id="doc_2", title="Trưng Trắc"),
        ]
        retriever._title_index = None
        out = retriever.infer_anchor_docs(["Khởi nghĩa Thái Nguyên"])
        assert out == {"doc_1"}

    def test_returns_empty_for_unknown_name(self) -> None:
        """Tên không có trong corpus ⇒ tập rỗng."""
        from src.qa.retriever import Retriever

        retriever = Retriever.__new__(Retriever)
        retriever.chunks = [
            _Chunk(chunk_id="c1", doc_id="doc_1", title="Khởi nghĩa Thái Nguyên"),
        ]
        retriever._title_index = None
        assert retriever.infer_anchor_docs(["Không Tồn Tại"]) == set()


# ---------------------------------------------------------------------------
# Parse context (dùng cho script đo offline)
# ---------------------------------------------------------------------------


class TestContextParsing:
    """Parse cạnh KG từ context đã format (dùng cho script đo)."""

    def test_parses_arrow_edge(self) -> None:
        """Dạng mũi tên ⇒ quan hệ + 2 đầu."""
        from src.qa.context_filter import parse_context_edge_line

        parsed = parse_context_edge_line("Mai Hắc Đế — kế vị của → Phùng Hưng")
        assert parsed is not None
        assert parsed["relation"] == "ke_vi"
        assert parsed["source"] == "Mai Hắc Đế"
        assert parsed["target"] == "Phùng Hưng"

    def test_parses_sentence_edge(self) -> None:
        """Dạng mệnh đề tự nhiên (D-139) ⇒ quan hệ suy ra từ vai trò."""
        from src.qa.context_filter import parse_context_edge_line

        parsed = parse_context_edge_line(
            "Payroux là người chỉ huy Khởi nghĩa Thái Nguyên"
        )
        assert parsed is not None
        assert parsed["relation"] == "chi_huy_tran"
        assert parsed["source"] == "Khởi nghĩa Thái Nguyên"
        assert parsed["target"] == "Payroux"

    def test_parses_dien_ra_tai_direction(self) -> None:
        """`dien_ra_tai` có thứ tự **ngược** ⇒ nguồn = sự kiện."""
        from src.qa.context_filter import parse_context_edge_line

        parsed = parse_context_edge_line(
            "Khởi nghĩa Thái Nguyên diễn ra tại Thái Nguyên"
        )
        assert parsed is not None
        assert parsed["relation"] == "dien_ra_tai"
        assert parsed["event"] == "Khởi nghĩa Thái Nguyên"
        assert parsed["other"] == "Thái Nguyên"


# ---------------------------------------------------------------------------
# Fake graph
# ---------------------------------------------------------------------------


@dataclass
class _FakeGraph:
    """GraphContext giả (chỉ cần `.edges`)."""

    edges: list[dict[str, Any]] = field(default_factory=list)
