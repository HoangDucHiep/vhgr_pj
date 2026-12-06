"""Phase 24 — test cho bộ lọc KG theo **anchor** (nhóm `kg_first`).

Bối cảnh
---------
Phase 23 đo được (offline) nhóm `kg_first` (`relational`, `multi_hop`,
`multi_turn`) có KG chiếm **57–59%** context và **52–78%** cạnh KG không
có căn cứ trong văn bản — cùng bệnh với `narrative` đã sửa ở Phase 22.

Đo được (mô phỏng offline trên 156 câu):

| Biến thể | `relational`+`multi_hop` | `multi_turn` |
|---|---|---|
| hiện trạng | 21,2 cạnh/câu · share 57,5% | 21,5 cạnh/câu · share 57,1% |
| lọc anchor + chain | 9,8 cạnh/câu · share 33,0% | 6,6 cạnh/câu · share 23,3% |

Nguyên tắc kiểm thử
--------------------
- Bộ lọc **thuần**, không I/O ⇒ test được **không cần Neo4j**.
- Cạnh **chuỗi** (chain) luôn được giữ (mang đáp án của `multi_hop`).
- Cạnh **không chạm anchor** bị loại.
- Lọc ra rỗng ⇒ **fallback** giữ nguyên (tránh mất KG của câu hỏi).
"""

from __future__ import annotations

from typing import Any

from src.qa.fusion import _sort_edges_by_priority
from src.qa.kg_anchor_filter import (
    MIN_ANCHOR_NAME_LEN,
    filter_edges_by_anchor,
    is_chain_edge,
    question_asked_relations,
    question_asks_place,
)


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
        source: Tên nguồn.
        target: Tên đích.
        relation: Nhãn quan hệ.
        **extra: Khoá bổ sung.

    Returns:
        Dict cạnh.
    """
    edge: dict[str, Any] = {
        "source_id": f"id_{source}",
        "source_name": source,
        "relation": relation,
        "target_id": f"id_{target}",
        "target_name": target,
        "confidence": 1.0,
        "evidence_sentence": "",
        "source_url": "https://vi.wikipedia.org/wiki/X",
        "method": "infobox",
    }
    edge.update(extra)
    return edge


# ---------------------------------------------------------------------------
# G1 — cạnh chuỗi
# ---------------------------------------------------------------------------


def test_chain_result_edge_is_chain() -> None:
    """Cạnh kết quả chuỗi phải được nhận là cạnh chuỗi."""
    assert is_chain_edge(_edge("A", "B", "chain_result"))


def test_chain_step_edge_is_chain() -> None:
    """Cạnh bước trong chuỗi (nhãn `*_hop`) phải được nhận là cạnh chuỗi."""
    assert is_chain_edge(_edge("A", "B", "cha_cua_hop"))
    assert is_chain_edge(_edge("A", "B", "vo_cua_hop"))


def test_chain_method_edge_is_chain() -> None:
    """Cạnh sinh từ `chain_2hop` phải được nhận là cạnh chuỗi."""
    assert is_chain_edge(_edge("A", "B", "cha_cua", method="chain_2hop"))


def test_regular_edge_is_not_chain() -> None:
    """Cạnh thường không phải cạnh chuỗi."""
    assert not is_chain_edge(_edge("A", "B", "sinh_tai"))


def test_chain_edges_kept_even_without_anchor() -> None:
    """Cạnh chuỗi phải được giữ **kể cả khi** không có anchor."""
    edges = [
        _edge("Minh Mạng", "Hồ Thị Hoa", "vo_cua_hop"),
        _edge("Bùi Bình Thi", "Hà Nội", "sinh_tai"),
    ]
    kept, stats = filter_edges_by_anchor(edges, anchor_id="", anchor_name="")
    assert stats["kept_chain"] == 1
    assert len(kept) == 1
    assert kept[0]["relation"] == "vo_cua_hop"


# ---------------------------------------------------------------------------
# G2 — cạnh chạm anchor
# ---------------------------------------------------------------------------


def test_edge_touching_anchor_id_is_kept() -> None:
    """Cạnh có `source_id`/`target_id` bằng `anchor_id` phải được giữ."""
    edges = [
        _edge("Mai Ngọc Đỉnh", "Lê Tuân", "me_cua"),
        _edge("Ngô Quyền", "898", "sinh_nam"),
    ]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="id_Mai Ngọc Đỉnh", anchor_name="Mai Ngọc Đỉnh"
    )
    assert stats["kept_anchor"] == 1
    assert stats["dropped_off_anchor"] == 1
    assert len(kept) == 1
    assert kept[0]["target_name"] == "Lê Tuân"


def test_edge_touching_anchor_name_is_kept() -> None:
    """Cạnh khớp **tên** chủ thề (theo cụm từ) phải được giữ."""
    edges = [
        _edge("Nguyễn Nghi (tiến sĩ)", "Hà Nội", "mat_tai"),
        _edge("Lê Kính Tông", "Hà Nội", "sinh_tai"),
    ]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Nguyễn Nghi (tiến sĩ)"
    )
    assert stats["kept_anchor"] == 1
    assert len(kept) == 1
    assert kept[0]["source_name"] == "Nguyễn Nghi (tiến sĩ)"


def test_anchor_name_matches_inside_longer_node_name() -> None:
    """Tên node chứa **toàn bộ** tên chủ thề (bỏ dấu) phải khớp."""
    edges = [_edge("Nguyễn Nghi tiến sĩ Hà Nội", "Hà Nội", "mat_tai")]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Nguyễn Nghi"
    )
    assert stats["kept_anchor"] == 1
    assert len(kept) == 1


def test_anchor_name_too_short_is_ignored() -> None:
    """Tên chủ thề quá ngắn không được dùng để so khớp (tránh trùng tên)."""
    short = "Trần"[: MIN_ANCHOR_NAME_LEN - 1]
    edges = [_edge("Trần Cảnh", "Hà Nội", "sinh_tai")]
    kept, stats = filter_edges_by_anchor(edges, anchor_id="", anchor_name=short)
    # Không có anchor hợp lệ ⇒ lọc ra rỗng ⇒ fallback giữ nguyên.
    assert stats["fallback_all"] is True
    assert len(kept) == 1


def test_off_anchor_edges_dropped() -> None:
    """Cạnh không liên quan tới chủ thề phải bị loại."""
    edges = [
        _edge("Mai Ngọc Đỉnh", "Lê Tuân", "me_cua"),
        _edge("Mai Văn Ngọc", "1882", "sinh_nam"),
        _edge("Ngô Quyền", "898", "sinh_nam"),
    ]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh"
    )
    assert stats["dropped_off_anchor"] == 2
    assert stats["kept"] == 1
    assert len(kept) == 1


# ---------------------------------------------------------------------------
# G3 — fallback an toàn
# ---------------------------------------------------------------------------


def test_empty_result_falls_back_to_all_edges() -> None:
    """Lọc ra rỗng ⇒ phải giữ nguyên toàn bộ cạnh (G3)."""
    edges = [
        _edge("Mai Văn Ngọc", "1882", "sinh_nam"),
        _edge("Ngô Quyền", "898", "sinh_nam"),
    ]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh"
    )
    assert stats["fallback_all"] is True
    assert stats["dropped_total"] == 0
    assert len(kept) == 2


def test_empty_input_returns_empty() -> None:
    """Danh sách rỗng ⇒ trả về rỗng, không lỗi."""
    kept, stats = filter_edges_by_anchor([], anchor_id="x", anchor_name="y")
    assert kept == []
    assert stats["kept"] == 0


# ---------------------------------------------------------------------------
# Robustness
# ---------------------------------------------------------------------------


def test_edge_missing_name_keys_does_not_crash() -> None:
    """Cạnh thiếu khoá tên/id không được gây lỗi."""
    edges = [
        {"relation": "sinh_tai"},
        {"source_name": "Mai Ngọc Đỉnh", "target_name": "Đại Việt", "relation": "sinh_tai"},
    ]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh"
    )
    assert stats["kept_anchor"] == 1
    assert len(kept) == 1


def test_keep_chain_false_drops_chain_edges() -> None:
    """Tắt `keep_chain` ⇒ cạnh chuỗi cũng bị loại nếu không chạm anchor."""
    edges = [_edge("Minh Mạng", "Hồ Thị Hoa", "vo_cua_hop")]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Khác Hoàn toàn", keep_chain=False
    )
    assert stats["kept_chain"] == 0
    assert stats["fallback_all"] is True
    assert len(kept) == 1


def test_statistics_are_consistent() -> None:
    """Thống kê phải cộng đúng: kept + dropped_total = tổng cạnh vào."""
    edges = [
        _edge("Mai Ngọc Đỉnh", "Lê Tuân", "me_cua"),
        _edge("Ngô Quyền", "898", "sinh_nam"),
        _edge("Minh Mạng", "Hồ Thị Hoa", "vo_cua_hop"),
    ]
    _kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh"
    )
    assert stats["kept"] + stats["dropped_total"] == len(edges)
    assert stats["kept_chain"] + stats["kept_anchor"] == stats["kept"]


# ---------------------------------------------------------------------------
# G4 — loại cạnh nơi sinh / nơi mất
# ---------------------------------------------------------------------------


def test_question_asks_place_detects_place_questions() -> None:
    """Câu hỏi về nơi sinh/mất phải được nhận diện."""
    assert question_asks_place("Nguyễn Nghi (tiến sĩ) sinh tại đâu?")
    assert question_asks_place("Ai mất tại Huế?")
    assert question_asks_place("Sinh ở đâu?")


def test_question_asks_place_rejects_other_questions() -> None:
    """Câu hỏi **không** về nơi sinh/mất không được nhận diện."""
    assert not question_asks_place("Ai là cha của Mai Ngọc Đỉnh?")
    assert not question_asks_place("Ông ấy sinh năm nào?")
    assert not question_asks_place("Nguyễn Văn Ngọc (học giả) là ai?")


def test_drop_place_removes_place_edges() -> None:
    """Cạnh nơi sinh/mất phải bị loại khi `drop_place=True`."""
    edges = [
        _edge("Mai Ngọc Đỉnh", "Đại Việt", "sinh_tai"),
        _edge("Mai Ngọc Đỉnh", "Lê Tuân", "me_cua"),
    ]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh", drop_place=True
    )
    assert stats["dropped_place"] == 1
    assert len(kept) == 1
    assert kept[0]["relation"] == "me_cua"


def test_drop_place_matches_vietnamese_label() -> None:
    """Nhãn **tiếng Việt** trong context cũng phải bị loại."""
    edges = [
        _edge("Mai Ngọc Đỉnh", "Đại Việt", "sinh tại"),
        _edge("Mai Ngọc Đỉnh", "Lê Tuân", "mẹ của"),
    ]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh", drop_place=True
    )
    assert stats["dropped_place"] == 1
    assert len(kept) == 1


def test_drop_place_keeps_year_edges() -> None:
    """Cạnh **sinh/mất năm** phải được giữ (khác nơi sinh/mất)."""
    edges = [_edge("Mai Ngọc Đỉnh", "1463", "sinh_nam")]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh", drop_place=True
    )
    assert stats["dropped_place"] == 0
    assert len(kept) == 1


def test_drop_place_false_keeps_place_edges() -> None:
    """`drop_place=False` ⇒ giữ nguyên cạnh nơi sinh/mất."""
    edges = [_edge("Mai Ngọc Đỉnh", "Đại Việt", "sinh_tai")]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh", drop_place=False
    )
    assert stats["dropped_place"] == 0
    assert len(kept) == 1


def test_drop_place_does_not_break_fallback() -> None:
    """Lọc ra rỗng sau khi loại nơi sinh/mất ⇒ fallback giữ nguyên."""
    edges = [_edge("Mai Ngọc Đỉnh", "Đại Việt", "sinh_tai")]
    kept, stats = filter_edges_by_anchor(
        edges, anchor_id="", anchor_name="Mai Ngọc Đỉnh", drop_place=True
    )
    assert stats["fallback_all"] is True
    assert len(kept) == 1


# ---------------------------------------------------------------------------
# Ưu tiên cạnh theo câu hỏi (Phase 24 — sửa lỗi cắt oan cạnh đáp án)
# ---------------------------------------------------------------------------


def test_question_asked_relations_detects_year_questions() -> None:
    """Câu hỏi "sinh/mất năm nào" phải nhận diện đúng quan hệ."""
    assert question_asked_relations("Trịnh Doanh mất năm nào?") == {"mat_nam"}
    assert question_asked_relations("Maria Walpole sinh năm nào?") == {"sinh_nam"}
    assert question_asked_relations("Ông ấy sinh năm nào?") == {"sinh_nam"}


def test_question_asked_relations_detects_place_questions() -> None:
    """Câu hỏi "sinh tại đâu / mất tại đâu" phải nhận diện quan hệ nơi."""
    assert question_asked_relations("Ngô Thì Đạo sinh tại đâu?") == {"sinh_tai"}
    assert question_asked_relations("Hoàng Tá Thốn mất tại đâu?") == {"mat_tai"}


def test_question_asked_relations_empty_for_family_questions() -> None:
    """Câu hỏi quan hệ gia đình không nhận diện quan hệ năm/nơi."""
    assert question_asked_relations("Ai là cha của Mai Ngọc Đỉnh?") == set()


def test_priority_sort_puts_asked_relation_first() -> None:
    """Cạnh mà câu hỏi hỏi phải nằm **trước** cạnh gia đình.

    Vì sao?
    -------
    `fuse()` giữ cạnh theo thứ tự cho tới khi hết ngân sách ⇒ cạnh đáp án
    phải lên đầu, nếu không nó bị cắt oan (đo được ở `q0039`).
    """
    edges = [
        _edge("Trịnh Cương", "Trịnh Doanh", "cha_cua"),
        _edge("Trịnh Doanh", "1767", "mat_nam"),
    ]
    ordered = _sort_edges_by_priority(edges, question="Trịnh Doanh mất năm nào?")
    assert ordered[0]["relation"] == "mat_nam"


def test_priority_sort_keeps_chain_first() -> None:
    """Cạnh chuỗi luôn ưu tiên cao nhất."""
    edges = [
        _edge("Trịnh Doanh", "1767", "mat_nam"),
        _edge("Trịnh Cương", "Trịnh Doanh", "cha_cua_hop"),
    ]
    ordered = _sort_edges_by_priority(edges, question="Trịnh Doanh mất năm nào?")
    assert ordered[0]["relation"] == "cha_cua_hop"


def test_priority_sort_without_question_keeps_family_before_others() -> None:
    """Không có câu hỏi ⇒ thứ tự cũ (gia đình trước cạnh khác)."""
    edges = [
        _edge("A", "B", "sinh_nam"),
        _edge("C", "D", "cha_cua"),
    ]
    ordered = _sort_edges_by_priority(edges)
    assert ordered[0]["relation"] == "cha_cua"
